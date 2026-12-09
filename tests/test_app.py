import logging
import threading
from types import SimpleNamespace

from peephole import app, config

TOKEN = "123456789:" + "A" * 35
CHAT = "424242"


def _record(msg, args=()):
    return logging.LogRecord("t", logging.INFO, __file__, 1, msg, args, None)


def test_redact_token_in_msg_and_args():
    f = app.RedactFilter([CHAT])
    r = _record("url https://api/bot%s/send", (TOKEN,))
    f.filter(r)
    assert TOKEN not in r.getMessage() and "[redacted]" in r.getMessage()
    r = _record(f"chat {CHAT} ok")
    f.filter(r)
    assert CHAT not in r.getMessage()


def test_redact_traceback():
    f = app.RedactFilter()
    try:
        raise ValueError(f"boom {TOKEN}")
    except ValueError:
        import sys

        r = logging.LogRecord("t", logging.ERROR, __file__, 1, "x", (), sys.exc_info())
    f.filter(r)
    assert TOKEN not in r.exc_text


def test_autostart_command(monkeypatch):
    monkeypatch.setattr(app.sys, "executable", r"C:\v\Scripts\python.exe")
    cmd = app.autostart_command()
    assert cmd.startswith(r'"C:\v\Scripts\pythonw.exe" "')
    assert cmd.endswith(r'launch.pyw" --minimized')


class FakeGuard:
    def __init__(self, state="disarmed", settings=None):
        self.settings = settings or config.Settings()
        self._state = state
        self.applied, self.stopped, self.health = [], 0, {}

    def status(self):
        return SimpleNamespace(state=self._state)

    def apply_settings(self, s):
        self.applied.append(s)
        self.settings = s

    def stop(self):
        self.stopped += 1

    def report_health(self, n, v):
        self.health[n] = v


class FakeOutbox:
    def __init__(self):
        self.msgs, self.flushed = [], 0

    def message(self, t):
        self.msgs.append(t)

    def flush(self, t):
        self.flushed += 1


class FakeStore:
    closed = 0

    def close(self):
        self.closed += 1


def _rt(guard):
    return app.Runtime(guard, FakeOutbox(), FakeStore(), threading.Event())


def test_on_settings_autostart_only_on_change(monkeypatch):
    calls = []
    monkeypatch.setattr(app.winapi, "set_autostart", lambda on, cmd: calls.append((on, cmd)))
    rt = _rt(FakeGuard())
    base = rt.guard.settings
    rt.on_settings(config.Settings(**{**base.__dict__, "cooldown_s": 99}))
    assert calls == []
    rt.on_settings(config.Settings(**{**rt.guard.settings.__dict__, "start_with_windows": True}))
    assert calls == [(True, app.autostart_command())]
    assert len(rt.guard.applied) == 2


def test_quit_armed_message_once_and_idempotent(monkeypatch):
    rt = _rt(FakeGuard("armed"))
    done = []
    rt.on_quit_done = lambda: done.append(1)
    rt.quit()
    rt.quit()
    assert rt.outbox.msgs == ["Peephole was closed on the laptop while armed."]
    assert rt.outbox.flushed == 1 and rt.guard.stopped == 1 and rt.store.closed == 1
    assert rt.stop.is_set() and done == [1]


def test_poller_restarts_only_when_bot_changes(monkeypatch):
    secrets = {"telegram_token": "1:a", "telegram_chat_id": "5"}
    monkeypatch.setattr(app.secretstore, "get", secrets.get)
    started = []
    monkeypatch.setattr(app.sup, "supervise", lambda name, fn, stop: started.append(stop))
    kv = {"tg_offset": "42"}
    store = SimpleNamespace(set=kv.__setitem__, close=lambda: None)
    rt = app.Runtime(FakeGuard(), FakeOutbox(), store, threading.Event())
    rt.tg = SimpleNamespace(chat_id="5")
    rt.ensure_poller()
    rt.ensure_poller()  # same bot: nothing restarts, offset kept
    assert len(started) == 1 and kv["tg_offset"] == "42"
    secrets["telegram_token"] = "2:b"
    rt.ensure_poller()
    assert len(started) == 2 and started[0].is_set() and not started[1].is_set()
    assert kv["tg_offset"] == ""
    rt.quit()
    assert started[1].is_set()


def test_poller_pauses_while_setup_reads_updates(monkeypatch):
    secrets = {"telegram_token": "1:a", "telegram_chat_id": "5"}
    monkeypatch.setattr(app.secretstore, "get", secrets.get)
    started = []
    monkeypatch.setattr(app.sup, "supervise", lambda name, fn, stop: started.append(stop))
    kv = {"tg_offset": "42"}
    rt = app.Runtime(FakeGuard(), FakeOutbox(), SimpleNamespace(set=kv.__setitem__), threading.Event())
    rt.tg = SimpleNamespace(chat_id="5")
    rt.ensure_poller()
    rt.pause_poller()
    assert started[0].is_set()
    rt.ensure_poller()  # setup closed, same bot: resume and keep the offset
    assert len(started) == 2 and not started[1].is_set() and kv["tg_offset"] == "42"
    rt.pause_poller()
    secrets["telegram_token"] = "2:b"
    rt.ensure_poller()  # setup swapped the bot while paused
    assert len(started) == 3 and kv["tg_offset"] == ""


def test_quit_disarmed_sends_nothing():
    rt = _rt(FakeGuard("disarmed"))
    rt.quit()
    assert rt.outbox.msgs == []


def _probes(monkeypatch, secrets, me):
    class Cam:
        def __init__(self, i):
            pass

        def open(self):
            return True

        def frame(self):
            return object()

        def close(self):
            pass

    class TG:
        def __init__(self, t, c):
            pass

        def get_me(self):
            if isinstance(me, Exception):
                raise me
            return me

    monkeypatch.setattr(app, "Camera", Cam)
    monkeypatch.setattr(app, "has_mic", lambda: True)
    monkeypatch.setattr(app, "TelegramClient", TG)
    monkeypatch.setattr(app.secretstore, "get", secrets)
    monkeypatch.setattr(app.winapi, "autostart_enabled", lambda: False)
    monkeypatch.setattr(app.winapi, "on_ac_power", lambda: True)
    monkeypatch.setattr(app.winapi, "battery_percent", lambda: 80)


def _run():
    out = []
    return app.selfcheck(out.append), "\n".join(out)


def test_selfcheck_ok_no_secret(monkeypatch):
    vals = {"telegram_token": TOKEN, "telegram_chat_id": CHAT}
    _probes(monkeypatch, vals.get, {"username": "mybot"})
    code, out = _run()
    assert code == 0 and "@mybot" in out
    assert TOKEN not in out and CHAT not in out


def test_selfcheck_not_configured(monkeypatch):
    _probes(monkeypatch, lambda n: None, {})
    assert _run()[0] == 1


def test_selfcheck_get_me_fails_redacted(monkeypatch):
    vals = {"telegram_token": TOKEN, "telegram_chat_id": CHAT}
    _probes(monkeypatch, vals.get, RuntimeError(f"bad {TOKEN} for {CHAT}"))
    code, out = _run()
    assert code == 1 and TOKEN not in out and CHAT not in out


def test_selfcheck_keyring_raises(monkeypatch):
    def boom(n):
        raise RuntimeError("keyring broken")

    _probes(monkeypatch, boom, {})
    assert _run()[0] == 1


def test_autostart_command_frozen(monkeypatch):
    monkeypatch.setattr(app.sys, "frozen", True, raising=False)
    monkeypatch.setattr(app.sys, "executable", r"C:\Apps\Peephole\Peephole.exe")
    assert app.autostart_command() == r'"C:\Apps\Peephole\Peephole.exe" --minimized'


def test_drop_legacy_drive_removes_token_and_client_file(_isolated_keyring, tmp_path):
    _isolated_keyring[("Peephole", "drive_token")] = "t"
    (tmp_path / "drive_client.json").write_text("{}")
    app.drop_legacy_drive()
    app.drop_legacy_drive()  # nothing left: must not raise
    assert _isolated_keyring == {} and not (tmp_path / "drive_client.json").exists()
