import threading
import time
import typing
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from peephole.config import Settings
from peephole.core import engine
from peephole.core.engine import Guard
from peephole.core.events import State, Trigger
from peephole.core.store import Store
from peephole.media import audio, speech
from peephole.remote import stream
from peephole.system import winapi


def wait_for(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


class FakeCamera:
    def __init__(self, index=0, ok=True):
        self.index, self.ok, self.is_open = index, ok, False

    def open(self):
        self.is_open = self.ok
        return self.ok

    def close(self):
        self.is_open = False

    def frame(self):
        return np.full((480, 640, 3), 120, np.uint8) if self.is_open else None


class FakeFaces:
    def __init__(self, tag="unknown"):
        self._tag = tag

    def load(self):
        return True

    def tag(self, img):
        return self._tag


class FakeOutbox:
    def __init__(self, calls):
        self.calls = calls
        self.on_photos = None

    def message(self, text):
        self.calls.append(("message", text))

    def photos(self, paths, caption):
        self.calls.append(("photos", list(paths), caption))
        if self.on_photos:
            self.on_photos()

    def file(self, path, caption):
        self.calls.append(("file", str(path), caption))

    def drive(self, path):
        self.calls.append(("drive", str(path)))

    def pending(self):
        return 0

    def live_photo(self, path, caption, message_id):
        self.calls.append(("live_photo", Path(path).exists(), caption, message_id))
        return 1


class FakeUi:
    def __init__(self, calls):
        self.calls = calls

    def show_warning(self, text, sub):
        self.calls.append(("show_warning", text, sub))

    def hide_warning(self):
        self.calls.append(("hide_warning",))


def now():
    from datetime import datetime

    return datetime.now().astimezone()


@pytest.fixture
def env(tmp_path, monkeypatch):
    calls = []

    def record(seconds, path):
        Path(path).write_bytes(b"RIFF")
        calls.append(("record", str(path)))
        return Path(path)

    monkeypatch.setattr(audio, "record", record)
    monkeypatch.setattr(audio, "has_mic", lambda: True)
    monkeypatch.setattr(stream, "find_cloudflared", lambda: None)  # photo view unless a test opts in
    monkeypatch.setattr(speech, "speak", lambda text: calls.append(("speak", text)))
    monkeypatch.setattr(speech, "chime", lambda: calls.append(("chime",)))
    monkeypatch.setattr(winapi, "lock_workstation", lambda: calls.append(("lock",)) or True)
    monkeypatch.setattr(winapi, "keep_awake", lambda on: calls.append(("keep_awake", on)))
    monkeypatch.setattr(winapi, "on_ac_power", lambda: True)
    monkeypatch.setattr(winapi, "battery_percent", lambda: 80)
    monkeypatch.setattr(winapi, "last_input_tick", lambda: 1)
    monkeypatch.setattr(Guard, "TICK_S", 0.02)
    store = Store(tmp_path / "t.db")
    guards = []

    def make(start=True, camera=None, **kw):
        base = {
            "setup_done": True,
            "pin_hash": "scrypt$00$00",
            "arm_delay_s": 0,
            "photos_per_incident": 2,
            "photo_interval_s": 0.01,
            "audio_seconds": 1,
            "camera_watch": False,
            "input_watch": False,
            "power_watch": False,
            "heartbeat_hours": 0,
        }
        s = Settings(**{**base, **kw})
        g = Guard(
            s, store, FakeOutbox(calls), FakeUi(calls), camera=camera or FakeCamera(), faces=FakeFaces()
        )
        g.events = []
        g.subscribe(lambda kind, payload: g.events.append((kind, payload)))
        guards.append(g)
        if start:
            g.start()
        return g

    make.calls, make.store = calls, store
    yield make
    for g in guards:
        g.stop()
    store.close()


def kinds(calls):
    return [c[0] for c in calls]


def incident_done(g):
    return next((p for k, p in g.events if k == "incident"), None)


def fire(g, detail="keyboard or mouse used", kind="input"):
    g.trigger(Trigger(kind, detail, now()))


def test_refuses_to_arm_before_setup(env):
    g = env(setup_done=False)
    assert "setup" in g.arm("ui")
    assert g.status().state == State.DISARMED
    g2 = env(pin_hash="")
    assert "PIN" in g2.arm("ui")


def test_arm_with_delay_goes_arming_then_armed(env):
    g = env(arm_delay_s=1)
    assert g.arm("ui") == "Arming in 1 s (deter)."
    st = g.status()
    assert st.state == State.ARMING and st.arming_left_s == 1
    assert env.store.get("armed") == "1"
    assert "Already arming" in g.arm("ui")
    assert wait_for(lambda: g.status().state == State.ARMED, 3)
    assert wait_for(lambda: ("keep_awake", True) in env.calls)
    assert g.disarm("ui") == "Disarmed."
    assert env.store.get("armed") == "0"
    assert wait_for(lambda: ("keep_awake", False) in env.calls)


def test_triggers_ignored_unless_armed(env):
    g = env(arm_delay_s=60)
    fire(g)
    g.arm("ui")
    fire(g)
    time.sleep(0.1)
    assert env.store.recent_incidents(5) == []
    assert not [c for c in env.calls if c[0] in ("photos", "message")]


@pytest.mark.parametrize(
    "mode,actions",
    [
        ("silent", ["alerted"]),
        ("deter", ["alerted", "warned", "spoke"]),
        ("lockdown", ["alerted", "spoke", "locked"]),
    ],
)
def test_actions_per_mode(env, mode, actions):
    g = env(mode=mode)
    g.arm("telegram", immediate=True)
    fire(g)
    assert wait_for(lambda: incident_done(g))
    inc = incident_done(g)
    assert inc["actions"] == actions
    assert inc["face"] == "unknown" and inc["mode"] == mode
    assert len(inc["photos"]) == 2 and all(Path(p).exists() for p in inc["photos"])
    assert inc["audio"] and Path(inc["audio"]).exists()
    k = kinds(env.calls)
    assert k.count("photos") == 2 and "file" in k
    assert ("lock" in k) == (mode == "lockdown")
    assert ("show_warning" in k) == (mode == "deter")


def test_first_photo_goes_out_before_warning(env):
    g = env(mode="deter")
    g.arm("ui")
    fire(g)
    assert wait_for(lambda: incident_done(g))
    k = kinds(env.calls)
    assert k.index("photos") < k.index("show_warning") < k.index("chime")
    first = next(c for c in env.calls if c[0] == "photos")
    assert first[2].startswith("Someone's at your laptop.\n#1 · ")
    assert first[2].endswith("keyboard or mouse used\nFace: unknown · Deter")
    sub = next(c for c in env.calls if c[0] == "show_warning")[2]
    assert sub.startswith("Photo and audio recorded · ")


def test_owner_in_first_photo_gets_no_warning_screen(env):
    g = env(mode="deter")
    g.faces._tag = "owner"
    g.arm("ui")
    fire(g)
    assert wait_for(lambda: incident_done(g))
    assert "no warning screen (owner seen)" in incident_done(g)["actions"]
    assert "show_warning" not in kinds(env.calls) and "photos" in kinds(env.calls)  # alert still sent


def test_warning_closes_when_owner_face_appears(env):
    g = env(mode="deter")
    g.arm("ui")
    fire(g)
    assert wait_for(lambda: "show_warning" in kinds(env.calls))
    time.sleep(0.1)
    assert "hide_warning" not in kinds(env.calls)  # a stranger keeps it up
    g.faces._tag = "owner"
    assert wait_for(lambda: "hide_warning" in kinds(env.calls), 6)
    assert ("message", "Warning screen closed: your face was recognised at the laptop.") in env.calls
    assert g.status().state == State.ARMED  # still guarding


def test_disarm_mid_incident_skips_responses(env):
    g = env(mode="lockdown")
    g.arm("ui")
    g.outbox.on_photos = lambda: g.disarm("telegram") if g.status().state == State.ARMED else None
    fire(g)
    assert wait_for(lambda: incident_done(g))
    inc = incident_done(g)
    assert inc["actions"] == ["alerted"]
    assert len(inc["photos"]) == 2  # capture still finishes
    assert "lock" not in kinds(env.calls) and "speak" not in kinds(env.calls)


def test_no_camera_sends_text_alert(env):
    g = env(mode="silent", camera=FakeCamera(ok=False))
    g.arm("ui")
    fire(g)
    assert wait_for(lambda: incident_done(g))
    msg = next(c for c in env.calls if c[0] == "message")[1]
    assert msg.startswith("Someone's at your laptop.") and msg.endswith("No photo: camera unavailable.")
    assert incident_done(g)["face"] == "no face"


def test_merge_appends_reasons_and_sends_summary(env):
    g = env(mode="silent", cooldown_s=0.3)
    g.arm("ui")
    fire(g)
    fire(g)  # consecutive duplicate: counted, not repeated
    fire(g, "motion near the laptop", "motion")
    assert wait_for(lambda: any(c[0] == "message" and "ended" in c[1] for c in env.calls))
    msg = next(c[1] for c in env.calls if c[0] == "message")
    assert msg == "Incident #1 ended: 2 more triggers in 1 min."
    inc = env.store.get_incident(1)
    assert inc["reasons"] == ["keyboard or mouse used", "motion near the laptop"]
    assert inc["merged"] == 2 and inc["ended_at"]
    assert len(env.store.recent_incidents(5)) == 1


def test_hourly_cap_suppresses(env):
    g = env(mode="silent", cooldown_s=0.05, max_incidents_per_hour=1)
    g.arm("ui")
    fire(g)
    time.sleep(0.1)
    fire(g)
    assert len(env.store.recent_incidents(5)) == 1
    assert g._tracker.suppressed == 1


def test_test_alert_never_locks(env):
    g = env(mode="lockdown")
    assert g.test_alert().startswith("Test alert started")
    assert wait_for(lambda: incident_done(g))
    inc = incident_done(g)
    assert inc["actions"] == ["alerted", "spoke", "lock skipped (test)"]
    assert "lock" not in kinds(env.calls)
    first = next(c for c in env.calls if c[0] == "photos")
    assert first[2].startswith("Test alert.\n")


def test_restart_rearms_from_kv(env):
    env.store.set("armed", "1")
    g = env()
    assert g.status().state == State.ARMED
    assert ("message", "Peephole restarted and is still armed (deter).") in env.calls


def test_restart_does_not_arm_before_setup(env):
    env.store.set("armed", "1")
    g = env(setup_done=False)
    assert g.status().state == State.DISARMED
    assert not env.calls or "message" not in kinds(env.calls)


def test_apply_settings_restarts_sensors_only_on_sensor_change(env):
    g = env(input_watch=True)
    g.arm("ui")
    assert wait_for(lambda: "input" in g._watchers)
    first = g._watchers["input"]
    assert g.status().sensors["input"] == "ok" and g.status().sensors["power"] == "off"
    g.apply_settings(replace(g.settings, cooldown_s=99, warning_text="Hands off."))
    time.sleep(0.2)
    assert g._watchers["input"] is first
    g.apply_settings(replace(g.settings, power_watch=True))
    assert wait_for(lambda: "power" in g._watchers)
    assert g._watchers["input"] is not first
    g.disarm("ui")
    assert wait_for(lambda: g._watchers == {})


def test_snap_and_listen(env):
    g = env()
    cam = g.camera
    assert g.snap("telegram") == "Taking a photo."
    assert g.listen(99, "telegram") == "Recording 60 s of audio."
    assert wait_for(lambda: "file" in kinds(env.calls))
    snap = next(c for c in env.calls if c[0] == "photos")
    assert Path(snap[1][0]).exists() and snap[2].startswith("Snapshot · ")
    assert not cam.is_open  # released: no CameraWatch running


def test_warn_say_lock(env):
    g = env()
    assert g.warn(None, "telegram") == "Warning shown and spoken."
    assert g.lock("telegram") == "Locked."
    assert wait_for(lambda: ("speak", g.settings.warning_text) in env.calls)
    show = next(c for c in env.calls if c[0] == "show_warning")
    assert show[2].startswith("Message from the owner · ")
    g.ui = None
    assert "isn't available" in g.warn("Put it down", "telegram")
    assert g.say("hello", "telegram") == "Speaking."


def test_capture_job_runs_off_the_caller_thread(env):
    g = env(mode="silent")
    g.arm("ui")
    seen = []
    g.outbox.on_photos = lambda: seen.append(threading.current_thread().name)
    fire(g)
    assert wait_for(lambda: incident_done(g))
    assert seen and all(n == "capture" for n in seen)
    assert engine.MAX_REASONS == 20


def test_live_view_sends_then_replaces_one_photo(env, monkeypatch):
    from peephole import paths

    monkeypatch.setattr(Guard, "LIVE_FRAME_S", 0.05)
    g = env()
    assert g.live(60, "telegram").startswith("Live view starting, until ")
    assert g.live(120, "telegram").startswith("Live view extended")
    assert wait_for(lambda: kinds(env.calls).count("live_photo") >= 3)
    frames = [c for c in env.calls if c[0] == "live_photo"]
    assert frames[0][3] is None and frames[1][3] == 1  # first a new photo, then edits of it
    assert all(f[1] for f in frames) and "/live stop" in frames[0][2]
    assert g.live(0, "telegram") == "Live view stopped."
    assert wait_for(lambda: not g._live_running)
    assert wait_for(lambda: not (paths.snaps_dir() / "live.jpg").exists())
    assert not g.camera.is_open
    assert g.live(0, "telegram") == "Live view isn't running."


def test_live_view_without_camera_stops_with_a_message(env, monkeypatch):
    monkeypatch.setattr(Guard, "LIVE_FRAME_S", 0.05)
    g = env(camera=FakeCamera(ok=False))
    g.live(60, "telegram")
    assert wait_for(lambda: ("message", "Live view stopped: camera unavailable.") in env.calls)
    assert wait_for(lambda: not g._live_running)
    assert "live_photo" not in kinds(env.calls)


class FakeVideo:
    made: typing.ClassVar[list] = []

    def __init__(self, grab, cloudflared, fail=False):
        self.grab, self.cloudflared, self.fail, self.stopped = grab, cloudflared, fail, False
        FakeVideo.made.append(self)

    def start(self):
        if self.fail:
            raise RuntimeError("no tunnel")
        return "https://a-b.trycloudflare.com/secret/"

    def stop(self):
        self.stopped = True


def test_live_video_sends_the_link_and_stops(env, monkeypatch):
    FakeVideo.made = []
    monkeypatch.setattr(stream, "find_cloudflared", lambda: "cloudflared.exe")
    monkeypatch.setattr(stream, "LiveVideo", FakeVideo)
    g = env()
    assert g.live(60, "telegram").startswith("Starting live video until ")
    assert wait_for(lambda: any(c[0] == "message" and "trycloudflare.com/secret/" in c[1] for c in env.calls))
    lv = FakeVideo.made[0]
    assert lv.grab() is not None  # frames come through the capture worker
    assert g.live(0, "telegram") == "Live view stopped."
    assert wait_for(lambda: lv.stopped and not g._live_running and g._video is None)
    assert wait_for(lambda: not g.camera.is_open)
    assert "live_photo" not in kinds(env.calls)


def test_live_video_falls_back_to_photos(env, monkeypatch):
    monkeypatch.setattr(Guard, "LIVE_FRAME_S", 0.05)
    monkeypatch.setattr(stream, "find_cloudflared", lambda: "cloudflared.exe")
    monkeypatch.setattr(stream, "LiveVideo", lambda grab, cf: FakeVideo(grab, cf, fail=True))
    g = env()
    g.live(60, "telegram")
    assert wait_for(lambda: "live_photo" in kinds(env.calls))
    assert ("message", "Live video couldn't start, so here's the photo view instead.") in env.calls
    g.live(0, "telegram")
    assert wait_for(lambda: not g._live_running)
