"""Guard: state machine, incident pipeline, responses."""

import contextlib
import logging
import math
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Protocol

import cv2

from peephole import config, paths
from peephole.config import MODES, Settings
from peephole.core.events import State, Status, Trigger
from peephole.core.incidents import IncidentTracker
from peephole.core.supervise import supervise
from peephole.media import audio, speech, stamp
from peephole.media.faces import FaceBook
from peephole.remote import stream
from peephole.sensors.camera import Camera, CameraWatch
from peephole.sensors.input_watch import InputWatch
from peephole.sensors.power_watch import PowerWatch
from peephole.system import winapi

log = logging.getLogger(__name__)

SENSOR_FIELDS = (
    "camera_watch",
    "camera_index",
    "camera_fps",
    "motion_sensitivity",
    "input_watch",
    "power_watch",
)
MAX_REASONS = 20


class UiHooks(Protocol):
    def show_warning(self, text: str, sub: str) -> None: ...
    def hide_warning(self) -> None: ...


@dataclass
class _Open:
    """The incident that merges can still join."""

    reasons: list[str]
    started: float  # monotonic
    last: float
    gen: int  # arm generation; responses are skipped once it changes
    id: int | None = None
    merged: int = 0


def _now() -> datetime:
    return datetime.now().astimezone()


class Guard:
    TICK_S = 1.0
    OWNER_CHECK_S = 2.0  # while the warning is up, look for the owner's face this often
    LIVE_FRAME_S = 3.0  # live view refresh; Telegram rate-limits faster edits

    def __init__(self, settings: Settings, store, outbox, ui: UiHooks | None, camera=None, faces=None):
        self.settings = settings
        self.store = store
        self.outbox = outbox
        self.ui = ui
        self.camera = camera or Camera(settings.camera_index)
        self.faces = faces or FaceBook(paths.refs_dir())
        self._lock = threading.RLock()
        self._sensor_lock = threading.Lock()  # serializes sensor start/stop; taken before _lock, never inside
        self._row_lock = threading.Lock()  # orders merge writes to the incident row; taken before _lock
        self._stop = threading.Event()
        self._jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        self._subs: list[Callable[[str, object], None]] = []
        self._threads: list[threading.Thread] = []
        self._state = State.DISARMED
        self._gen = 0
        self._armed_since: datetime | None = None
        self._arming_until: float | None = None
        self._tracker = IncidentTracker(settings.cooldown_s, settings.max_incidents_per_hour)
        self._open: _Open | None = None
        self._watchers: dict[str, object] = {}
        self._sensor_stop: threading.Event | None = None
        self._sensor_threads: list[threading.Thread] = []
        self._reported: dict[str, str] = {}
        self._mic = False
        self._mic_at = -math.inf
        self._overlay_until: float | None = None
        self._owner_check_at = 0.0
        self._owner_check_queued = False
        self._live_until = 0.0
        self._live_running = False
        self._video: stream.LiveVideo | None = None
        self._last_hb = 0.0
        self._purged_on = None
        self._want_awake = False
        self._last_health = None

    # lifecycle
    def start(self) -> None:
        self.reload_faces()
        self._refresh_mic(force=True)
        self._threads = [
            supervise("engine-tick", self._tick_loop, self._stop),
            supervise("capture", self._capture_loop, self._stop),
        ]
        if self.store.get("armed") == "1" and self.settings.setup_done:
            self.arm("restart", immediate=True)
            if self._state == State.ARMED:
                self.outbox.message(f"Peephole restarted and is still armed ({self.settings.mode}).")

    def stop(self) -> None:
        self._stop.set()
        if video := self._video:
            video.stop()  # don't leave a tunnel up after quitting
        self._jobs.put(lambda: None)  # wake the capture worker
        self._sync_sensors()
        for t in self._threads:
            t.join(5)
        self.camera.close()

    # state
    def arm(self, source: str, immediate: bool = False) -> str:
        with self._lock:
            s = self.settings
            if not s.setup_done or not s.pin_hash:
                return "Can't arm yet: finish setup and set a PIN first."
            if self._state == State.ARMED:
                return f"Already armed ({s.mode})."
            if self._state == State.ARMING:
                return f"Already arming: {self._arming_left()} s left."
            delay = 0 if immediate else s.arm_delay_s
            if delay <= 0:
                self._go_armed()
                reply = f"Armed ({s.mode})."
            else:
                self._state = State.ARMING
                self._arming_until = time.monotonic() + delay
                reply = f"Arming in {delay} s ({s.mode})."
        log.info("arm from %s: %s", source, reply)
        self.store.set("armed", "1")  # set at once, so a reboot during arming re-arms
        self._sync_sensors_async()
        self._emit("state", self.status())
        return reply

    def disarm(self, source: str) -> str:
        with self._lock:
            if self._state == State.DISARMED:
                return "Already disarmed."
            self._state = State.DISARMED
            self._gen += 1
            self._armed_since = self._arming_until = self._overlay_until = None
            self._want_awake = False
            self._tracker.reset()
            inc, self._open = self._open, None
        log.info("disarmed from %s", source)
        self.store.set("armed", "0")
        if self.ui:
            self.ui.hide_warning()
        if inc and inc.id:
            self.store.update_incident(inc.id, ended_at=_now())
        self._sync_sensors_async()
        self._emit("state", self.status())
        return "Disarmed."

    def set_mode(self, mode: str, source: str) -> str:
        if mode not in MODES:
            return "Unknown mode. Use silent, deter or lockdown."
        with self._lock:
            if self.settings.mode == mode:
                return f"Already in {mode} mode."
            self.settings = s = replace(self.settings, mode=mode)
        log.info("mode %s from %s", mode, source)
        try:
            config.save(s)
        except OSError:
            log.exception("could not save settings")
        self._emit("state", self.status())
        return f"Mode: {mode}."

    def apply_settings(self, s: Settings) -> None:
        with self._lock:
            old, self.settings = self.settings, s
            self._tracker.cooldown_s = s.cooldown_s
            self._tracker.max_per_hour = s.max_incidents_per_hour
            restart = self._state == State.ARMED and any(
                getattr(old, f) != getattr(s, f) for f in SENSOR_FIELDS
            )
            mode_changed = old.mode != s.mode
        self._sync_sensors_async(restart)
        if mode_changed:
            self._emit("state", self.status())

    def _go_armed(self) -> None:  # caller holds _lock
        self._state = State.ARMED
        self._armed_since = _now()
        self._arming_until = None
        self._want_awake = True
        self._last_hb = time.monotonic()

    def _arming_left(self) -> int:
        return max(0, math.ceil((self._arming_until or 0) - time.monotonic()))

    # status / events
    def status(self) -> Status:
        self._refresh_mic()
        with self._lock:
            s = self.settings
            state, since, inc = self._state, self._armed_since, self._open
            left = self._arming_left() if state == State.ARMING else None
            sensors = self._sensors_locked()
        midnight = _now().replace(hour=0, minute=0, second=0, microsecond=0)
        recent = self.store.recent_incidents(1)
        return Status(
            state=state,
            mode=s.mode,
            armed_since=since,
            arming_left_s=left,
            active_incident=inc.id if inc else None,
            sensors=sensors,
            last_incident=recent[0] if recent else None,
            incidents_today=self.store.count_since(midnight),
            outbox_pending=self.outbox.pending(),
            on_ac=winapi.on_ac_power(),
            battery=winapi.battery_percent(),
        )

    def _sensors_locked(self) -> dict[str, str]:
        w = self._watchers
        mic = "off" if self.settings.audio_seconds <= 0 else "ok" if self._mic else "error: no microphone"
        return {
            "camera": getattr(w.get("camera"), "health", "off"),
            "input": getattr(w.get("input"), "health", "off"),
            "power": getattr(w.get("power"), "health", "off"),
            "mic": mic,
            **self._reported,
        }

    def _refresh_mic(self, force: bool = False) -> None:
        if force or time.monotonic() - self._mic_at > 60:
            self._mic_at = time.monotonic()
            self._mic = audio.has_mic()

    def report_health(self, name: str, value: str) -> None:
        with self._lock:
            self._reported[name] = value

    def reload_faces(self) -> None:
        try:
            self.faces.load()
        except Exception:
            log.exception("could not load the face model")

    def subscribe(self, cb: Callable[[str, object], None]) -> None:
        with self._lock:
            self._subs.append(cb)

    def _emit(self, kind: str, payload: object) -> None:
        with self._lock:
            subs = list(self._subs)
        for cb in subs:
            try:
                cb(kind, payload)
            except Exception:
                log.exception("subscriber failed on %s", kind)

    def recent_incidents(self, n: int) -> list[dict]:
        return self.store.recent_incidents(n)

    # triggers
    def trigger(self, t: Trigger) -> None:
        now = time.monotonic()
        with self._lock:
            if self._state != State.ARMED:
                return
            closed = self._close_due(now)
            decision = self._tracker.feed(now)
            inc = self._open
            if decision == "new":
                inc = self._open = _Open([t.detail], now, now, self._gen)
                mode = self.settings.mode
            elif decision == "merge" and inc:
                inc.last, inc.merged = now, self._tracker.merged
                if inc.reasons[-1] != t.detail and len(inc.reasons) < MAX_REASONS:
                    inc.reasons.append(t.detail)
        if closed:
            self._send_summary(*closed)
        if decision == "new":
            inc_id = self.store.create_incident(t.at, mode, t.detail)
            with self._lock:
                inc.id = inc_id
            self._write_reasons(inc)  # merges that arrived before the row existed
            self._jobs.put(partial(self._incident_job, inc_id, t, mode, inc.gen))
            self._emit("state", self.status())
        elif decision == "merge":
            if inc:
                self._write_reasons(inc)
        else:
            log.info("trigger suppressed (hourly limit): %s", t.detail)

    def _write_reasons(self, inc: _Open) -> None:
        with self._row_lock:
            with self._lock:
                if inc.id is None:
                    return
                reasons, merged = list(inc.reasons), inc.merged
            self.store.update_incident(inc.id, reasons=reasons, merged=merged)

    def _close_due(self, now: float):  # caller holds _lock
        if not self._tracker.close_due(now) or self._open is None:
            return None
        inc, self._open = self._open, None
        suppressed, self._tracker.suppressed = self._tracker.suppressed, 0
        return inc, self._tracker.merged, suppressed

    def _send_summary(self, inc: _Open, merged: int, suppressed: int) -> None:
        if inc.id is None:
            return
        self.store.update_incident(inc.id, ended_at=_now())
        if merged or suppressed:
            minutes = max(1, round((inc.last - inc.started) / 60))
            text = f"Incident #{inc.id} ended: {merged} more triggers in {minutes} min"
            if suppressed:
                text += f"; {suppressed} more skipped (hourly limit)"
            self.outbox.message(text + ".")
        self._emit("state", self.status())

    # capture pipeline
    def _capture_loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                job = self._jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                job()
            except Exception:
                log.exception("capture job failed")

    def _live(self, gen: int | None) -> bool:
        """Responses run only while still armed in the same arming (test alerts pass gen=None)."""
        if gen is None:
            return True
        with self._lock:
            return self._state == State.ARMED and self._gen == gen

    def _incident_job(self, inc_id: int, t: Trigger, mode: str, gen: int | None) -> None:
        s = self.settings
        test = gen is None
        day_dir = _mkdir(partial(paths.captures_dir, t.at.date()))
        base = day_dir / f"inc{inc_id}-{t.at:%H%M%S}" if day_dir else None
        actions, tags, files = [], [], []

        wav: list[Path | None] = [None]
        rec = None
        if s.audio_seconds > 0 and base and self._mic:
            rec = threading.Thread(
                target=lambda: wav.__setitem__(0, audio.record(s.audio_seconds, base.with_suffix(".wav"))),
                name="audio",
                daemon=True,
            )
            rec.start()

        def shoot(n: int) -> str | None:
            img = self._grab()
            if img is None:
                return None
            tags.append(self._tag(img))
            lines = [f"PEEPHOLE · {_now():%Y-%m-%d %H:%M:%S} · #{inc_id}", f"{t.detail} · {mode.upper()}"]
            return self._save(
                img, base and base.parent / f"{base.name}-{n}.jpg", [*lines, f"face: {tags[-1]}"]
            )

        try:
            p1 = shoot(1)
            head = "Test alert." if test else "Someone's at your laptop."
            caption = f"{head}\n#{inc_id} · {t.at:%H:%M:%S} · {t.detail}\n"
            caption += f"Face: {tags[0]} · {mode.capitalize()}" if tags else mode.capitalize()
            if p1:
                files.append(p1)
                self.outbox.photos([p1], caption)
            else:
                why = "camera unavailable" if not tags else "couldn't save it"
                self.outbox.message(f"{caption}\nNo photo: {why}.")
            actions.append("alerted")

            owner = tags[:1] == ["owner"]
            self._respond(mode, s, gen, actions, audio_on=rec is not None, owner=owner)

            rest = []
            for n in range(2, s.photos_per_incident + 1):
                if self._stop.wait(s.photo_interval_s):
                    break
                if p := shoot(n):
                    rest.append(p)
            if rest:
                files += rest
                self.outbox.photos(rest, f"#{inc_id} · more photos")
        finally:
            self._release_camera()

        if rec:
            rec.join(s.audio_seconds + 15)
        if wav[0]:
            files.append(str(wav[0]))
            self.outbox.file(wav[0], f"#{inc_id} · {s.audio_seconds} s audio")
        if s.drive_enabled:
            for f in files:
                self.outbox.drive(f)

        face = "unknown" if "unknown" in tags else "owner" if "owner" in tags else "no face"
        photos = [f for f in files if f.endswith(".jpg")]
        self.store.update_incident(
            inc_id, photos=photos, audio=str(wav[0]) if wav[0] else None, face=face, actions=actions
        )
        self._emit("incident", self.store.get_incident(inc_id))

    def _respond(
        self, mode: str, s: Settings, gen: int | None, actions: list[str], audio_on: bool, owner: bool = False
    ) -> None:
        if mode == "deter":
            if owner:
                actions.append("no warning screen (owner seen)")
            elif self.ui and self._live(gen):
                what = "Photo and audio" if audio_on else "Photo"
                self.ui.show_warning(s.warning_text, f"{what} recorded · {_now():%H:%M:%S}")
                with self._lock:
                    self._overlay_until = time.monotonic() + s.overlay_seconds
                actions.append("warned")
            if self._live(gen):
                speech.chime()
                if s.speak_warning:
                    self._speak_async(s.warning_text)
                    actions.append("spoke")
        elif mode == "lockdown":
            if s.speak_warning and self._live(gen):
                self._speak_async(s.warning_text)
                actions.append("spoke")
            if gen is None:
                actions.append("lock skipped (test)")
            elif self._live(gen) and winapi.lock_workstation():
                actions.append("locked")

    def _grab(self):
        cam = self.camera
        for _ in range(2):  # a stopping CameraWatch may close the camera under us; reopen once
            if cam.is_open or cam.open():
                img = cam.frame()
                if img is not None:
                    return img
        return None

    def _release_camera(self) -> None:
        with self._lock:
            keep = "camera" in self._watchers or self._live_running
        if not keep:
            self.camera.close()

    def _owner_check_job(self) -> None:
        """While the warning is up, close it once the camera sees the owner's face."""
        owner = closed = False
        try:
            img = self._grab()
            owner = img is not None and self._tag(img) == "owner"
        finally:
            self._release_camera()
            with self._lock:
                self._owner_check_queued = False
                if owner and self._overlay_until is not None:
                    self._overlay_until, closed = None, True
        if closed:
            log.info("owner's face seen; warning closed")
            if self.ui:
                self.ui.hide_warning()
            self.outbox.message("Warning screen closed: your face was recognised at the laptop.")

    def _tag(self, img) -> str:
        try:
            return self.faces.tag(img)
        except Exception:
            log.exception("face tagging failed")
            return "unknown"

    def _save(self, img, path: Path | None, lines: list[str]) -> str | None:
        if path is None:
            return None
        try:
            if cv2.imwrite(str(path), stamp.stamp(img, lines), [cv2.IMWRITE_JPEG_QUALITY, 85]):
                return str(path)
            log.error("could not write %s", path)
        except (OSError, cv2.error):
            log.exception("could not write %s", path)
        return None

    def _speak_async(self, text: str) -> None:
        threading.Thread(target=speech.speak, args=(text,), name="speak", daemon=True).start()

    # owner actions
    def test_alert(self) -> str:
        t = Trigger("test", "test alert", _now())
        mode = self.settings.mode
        inc_id = self.store.create_incident(t.at, mode, t.detail)
        self._jobs.put(partial(self._incident_job, inc_id, t, mode, None))
        return "Test alert started. Check your phone."

    def snap(self, source: str) -> str:
        self._jobs.put(self._snap_job)
        return "Taking a photo."

    def _snap_job(self) -> None:
        at = _now()
        try:
            img = self._grab()
            tag = self._tag(img) if img is not None else None
        finally:
            self._release_camera()
        if img is None:
            self.outbox.message("No photo: camera unavailable.")
            return
        d = _mkdir(paths.snaps_dir)
        lines = [
            f"PEEPHOLE · {at:%Y-%m-%d %H:%M:%S}",
            f"snapshot · {self.settings.mode.upper()}",
            f"face: {tag}",
        ]
        p = self._save(img, d and d / f"snap-{at:%Y%m%d-%H%M%S}.jpg", lines)
        if not p:
            self.outbox.message("No photo: couldn't save it.")
            return
        self.outbox.photos([p], f"Snapshot · {at:%H:%M:%S}\nFace: {tag}")
        if self.settings.drive_enabled:
            self.outbox.drive(p)

    def live(self, seconds: int, source: str) -> str:
        """Refresh one photo in the chat every LIVE_FRAME_S until `seconds` pass; 0 stops."""
        seconds = min(max(int(seconds), 0), 600)
        with self._lock:
            was_on = self._live_until > time.monotonic()
            self._live_until = time.monotonic() + seconds
            start = seconds > 0 and not self._live_running
            if start:
                self._live_running = True
        cf = stream.find_cloudflared() if start else None
        if start:
            target = partial(self._video_loop, cf) if cf else self._live_loop
            threading.Thread(target=target, name="live", daemon=True).start()
        if not seconds:
            return "Live view stopped." if was_on else "Live view isn't running."
        until = _now() + timedelta(seconds=seconds)
        if cf:
            return f"Starting live video until {until:%H:%M}. The link arrives in a few seconds."
        return f"Live view {'extended' if was_on else 'starting'}, until {until:%H:%M}."

    def _video_loop(self, cloudflared: str) -> None:
        """Real video through a Cloudflare quick tunnel; falls back to the photo view."""
        lv = stream.LiveVideo(self._queued_grab, cloudflared)
        with self._lock:
            self._video = lv
        try:
            url = lv.start()
        except Exception as e:  # noqa: BLE001
            log.warning("live video failed to start: %s", e)
            with self._lock:
                self._video = None
            self.outbox.message("Live video couldn't start, so here's the photo view instead.")
            self._live_loop()
            return
        try:
            with self._lock:
                left = max(0.0, self._live_until - time.monotonic())
            ends = _now() + timedelta(seconds=left)
            self.outbox.message(
                f"Live video: {url}\nOpen it in your phone's browser. "
                f"The link stops working at {ends:%H:%M} or when you send /live stop."
            )
            while True:
                with self._lock:
                    if self._stop.is_set() or time.monotonic() >= self._live_until:
                        self._live_running = False
                        break
                self._stop.wait(0.5)
        except Exception:
            log.exception("live video failed")
            with self._lock:
                self._live_running = False
        finally:
            lv.stop()
            with self._lock:
                self._video = None
            self._jobs.put(self._end_live_job)

    def _live_loop(self) -> None:
        msg_id, fails = None, 0
        try:
            while True:
                with self._lock:
                    until = self._live_until
                    if self._stop.is_set() or time.monotonic() >= until:
                        self._live_running = False
                        break
                t0, wait = time.monotonic(), 0.0
                box, done = [], threading.Event()
                self._jobs.put(partial(self._live_frame_job, box, done))
                done.wait(15)
                if not box:
                    self._end_live("Live view stopped: camera unavailable.")
                    continue
                left = max(0, int(until - time.monotonic()))
                caption = f"Live · {_now():%H:%M:%S} · {left // 60}:{left % 60:02d} left · /live stop"
                try:
                    msg_id = self.outbox.live_photo(box[0], caption, msg_id)
                    fails = 0
                except Exception as e:  # noqa: BLE001
                    log.warning("live frame failed: %s", e)
                    wait = getattr(e, "retry_after", None) or 0.0
                    fails += 1
                    if fails >= 5:
                        self._end_live("Live view stopped: Telegram isn't reachable.")
                self._stop.wait(max(wait, self.LIVE_FRAME_S - (time.monotonic() - t0)))
        except Exception:
            log.exception("live view failed")
            with self._lock:
                self._live_running = False
        finally:
            self._jobs.put(self._end_live_job)

    def _queued_grab(self):
        """A frame from the capture worker, so video never fights the guard for the camera."""
        box, done = [], threading.Event()

        def job() -> None:
            try:
                box.append(self._grab())
            finally:
                done.set()

        self._jobs.put(job)
        done.wait(5)
        return box[0] if box else None

    def _end_live(self, why: str) -> None:
        with self._lock:
            self._live_until = 0.0
        self.outbox.message(why)

    def _live_frame_job(self, box: list, done: threading.Event) -> None:
        try:
            img = self._grab()
            d = _mkdir(paths.snaps_dir) if img is not None else None
            p = d and self._save(img, d / "live.jpg", [f"PEEPHOLE · {_now():%Y-%m-%d %H:%M:%S}", "live view"])
            if p:
                box.append(p)
        finally:
            done.set()

    def _end_live_job(self) -> None:
        self._release_camera()
        with contextlib.suppress(OSError):
            (paths.snaps_dir() / "live.jpg").unlink(missing_ok=True)  # live frames aren't kept

    def listen(self, seconds: int, source: str) -> str:
        seconds = min(max(int(seconds), 1), 60)
        self._jobs.put(partial(self._listen_job, seconds))
        return f"Recording {seconds} s of audio."

    def _listen_job(self, seconds: int) -> None:
        at = _now()
        d = _mkdir(paths.snaps_dir)
        p = audio.record(seconds, d / f"listen-{at:%Y%m%d-%H%M%S}.wav") if d else None
        if not p:
            self.outbox.message("Couldn't record audio: no working microphone.")
            return
        self.outbox.file(p, f"{seconds} s audio · {at:%H:%M}")
        if self.settings.drive_enabled:
            self.outbox.drive(p)

    def warn(self, text: str | None, source: str) -> str:
        s = self.settings
        msg = (text or "").strip()[:200] or s.warning_text
        self._speak_async(msg)
        if not self.ui:
            return "Spoken. The screen warning isn't available."
        self.ui.show_warning(msg, f"Message from the owner · {_now():%H:%M}")
        with self._lock:
            self._overlay_until = time.monotonic() + s.overlay_seconds
        return "Warning shown and spoken."

    def say(self, text: str, source: str) -> str:
        if not text.strip():
            return "Nothing to say."
        self._speak_async(text.strip())
        return "Speaking."

    def lock(self, source: str) -> str:
        return "Locked." if winapi.lock_workstation() else "Couldn't lock Windows."

    # sensors
    def _sync_sensors_async(self, restart: bool = False) -> None:
        threading.Thread(target=self._sync_sensors, args=(restart,), name="sensors-sync", daemon=True).start()

    def _sync_sensors(self, restart: bool = False) -> None:
        """Reconcile running sensors with the current state; safe to call in any order."""
        with self._sensor_lock:
            with self._lock:
                want = self._state == State.ARMED and not self._stop.is_set()
                s = self.settings
            if self._sensor_stop and (restart or not want):
                self._sensor_stop.set()
                for t in self._sensor_threads:
                    t.join(5)
                with self._lock:
                    self._watchers = {}
                self._sensor_stop, self._sensor_threads = None, []
            if self.camera.index != s.camera_index:
                self.camera.close()
                self.camera = Camera(s.camera_index)
            if want and not self._sensor_stop:
                watchers: dict[str, object] = {}
                if s.camera_watch:
                    watchers["camera"] = CameraWatch(
                        self.camera, s.camera_fps, s.motion_sensitivity, self._on_sensor("motion")
                    )
                if s.input_watch:
                    watchers["input"] = InputWatch(self._on_sensor("input"))
                if s.power_watch:
                    watchers["power"] = PowerWatch(self._on_sensor("power"))
                self._sensor_stop = stop = threading.Event()
                with self._lock:
                    self._watchers = watchers
                self._sensor_threads = [supervise(f"sensor-{n}", w.run, stop) for n, w in watchers.items()]

    def _on_sensor(self, kind: str) -> Callable[[str], None]:
        return lambda detail: self.trigger(Trigger(kind, detail, _now()))

    # tick
    def _tick_loop(self, stop: threading.Event) -> None:
        awake = False
        try:
            while True:
                try:
                    self._tick()
                except Exception:
                    log.exception("tick failed")
                with self._lock:
                    want = self._want_awake
                if want != awake:
                    winapi.keep_awake(want)
                    awake = want
                if stop.wait(self.TICK_S):
                    return
        finally:
            if awake:
                winapi.keep_awake(False)

    def _tick(self) -> None:
        mono = time.monotonic()
        with self._lock:
            s = self.settings
            armed_now = self._state == State.ARMING and mono >= (self._arming_until or 0)
            if armed_now:
                self._go_armed()
            closed = self._close_due(mono)
            hide = self._overlay_until is not None and mono >= self._overlay_until
            if hide:
                self._overlay_until = None
            check = (
                self._overlay_until is not None
                and not self._owner_check_queued
                and mono >= self._owner_check_at
            )
            if check:
                self._owner_check_queued = True
                self._owner_check_at = mono + self.OWNER_CHECK_S
            hb = (
                self._state == State.ARMED
                and s.heartbeat_hours > 0
                and mono - self._last_hb >= s.heartbeat_hours * 3600
            )
            if hb:
                self._last_hb = mono
        if armed_now:
            self._sync_sensors_async()
            self._emit("state", self.status())
        if closed:
            self._send_summary(*closed)
        if hide and self.ui:
            self.ui.hide_warning()
        if check:
            self._jobs.put(self._owner_check_job)
        if hb:
            self.outbox.message(self._heartbeat_text())
        if self._purged_on != _now().date():
            self._purged_on = _now().date()
            self._purge(s.retention_days)
        self._refresh_mic()
        with self._lock:
            health = self._sensors_locked()
        health["on_ac"] = str(winapi.on_ac_power())
        if health != self._last_health:
            changed = self._last_health is not None
            self._last_health = health
            if changed:
                self._emit("health", self.status())

    def _heartbeat_text(self) -> str:
        b, ac = winapi.battery_percent(), winapi.on_ac_power()
        battery = f"battery {b} %" if b is not None else "battery unknown"
        if ac is not None:
            battery += " on charger" if ac else " on battery"
        n = self.store.count_since(_now() - timedelta(hours=24))
        return (
            f"Still guarding · {self.settings.mode} · {battery} · {n} incidents in the last 24 h"
            f" · {self.outbox.pending()} queued"
        )

    def _purge(self, days: int) -> None:
        cutoff = _now() - timedelta(days=days)
        for f in self.store.purge_before(cutoff):
            try:
                Path(f).unlink(missing_ok=True)
                Path(f).parent.rmdir()  # only succeeds once the day folder is empty
            except OSError:
                pass
        d = _mkdir(paths.snaps_dir)
        for f in d.iterdir() if d else ():
            try:
                if f.stat().st_mtime < cutoff.timestamp():
                    f.unlink()
            except OSError:
                log.exception("could not delete %s", f)


def _mkdir(fn: Callable[[], Path]) -> Path | None:
    try:
        return fn()
    except OSError:
        log.exception("could not create a capture folder")
        return None
