"""CLI flags, logging, single instance, wiring, self-check."""

import argparse
import logging
import logging.handlers
import re
import sys
import threading
import time
from pathlib import Path

import keyring

from peephole import config, paths, secretstore
from peephole.core import supervise as sup
from peephole.core.store import Store
from peephole.media.audio import has_mic
from peephole.remote import commands
from peephole.remote.drive import DriveUploader
from peephole.remote.outbox import Outbox
from peephole.remote.telegram import TelegramClient, TelegramPoller
from peephole.sensors.camera import Camera
from peephole.system import winapi

log = logging.getLogger("peephole")

_TOKEN_RE = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")
REPO_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- logging


class RedactFilter(logging.Filter):
    """Replaces Telegram tokens and the loaded secrets with [redacted] in message, args and traceback."""

    def __init__(self, secrets=()):
        super().__init__()
        self.secrets = [s for s in secrets if s]

    def add(self, *secrets: str | None) -> None:
        self.secrets += [s for s in secrets if s and s not in self.secrets]

    def redact(self, text: str) -> str:
        for s in self.secrets:
            text = text.replace(s, "[redacted]")
        return _TOKEN_RE.sub("[redacted]", text)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.redact(record.getMessage())
        record.args = None
        if record.exc_info:
            record.exc_text = self.redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def setup_logging(redactor: RedactFilter) -> None:
    h = logging.handlers.RotatingFileHandler(
        paths.log_dir() / "peephole.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    h.addFilter(redactor)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)


# ---------------------------------------------------------------- helpers


def autostart_command() -> str:
    if getattr(sys, "frozen", False):  # installed build: the exe is the app
        return f'"{sys.executable}" --minimized'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.name.lower() == "python.exe" else exe
    return f'"{pyw}" "{REPO_ROOT / "launch.pyw"}" --minimized'


def _drive_client_ready() -> bool:
    return paths.drive_client_path().exists()


def make_clients(settings, store) -> tuple[TelegramClient | None, DriveUploader | None]:
    token, chat = secretstore.get("telegram_token"), secretstore.get("telegram_chat_id")
    tg = TelegramClient(token, chat) if token and chat else None
    drive_token = secretstore.get("drive_token")
    drive = None
    if settings.drive_enabled and drive_token and _drive_client_ready():
        drive = DriveUploader(paths.drive_client_path(), drive_token, kv=store)
    return tg, drive


# ---------------------------------------------------------------- runtime (Qt-free)


class Runtime:
    def __init__(self, guard, outbox, store, stop: threading.Event, redactor: RedactFilter | None = None):
        self.guard, self.outbox, self.store, self.stop = guard, outbox, store, stop
        self.redactor = redactor or RedactFilter()
        self.tg: TelegramClient | None = None
        self.drive: DriveUploader | None = None
        self._saved_drive_token: str | None = None
        self._poller_stop: threading.Event | None = None
        self._poller_token: str | None = None
        self._quit_lock = threading.Lock()
        self._quit_done = False
        self.on_quit_done = lambda: None  # GUI hook (hide overlay)

    # clients and threads
    def refresh_clients(self) -> None:
        self.tg, self.drive = make_clients(self.guard.settings, self.store)
        self._saved_drive_token = self.drive.token_json if self.drive else None
        self.redactor.add(secretstore.get("telegram_token"), secretstore.get("telegram_chat_id"))
        self.outbox.set_clients(self.tg, self.drive)

    def start_threads(self) -> None:
        sup.supervise("outbox", self.outbox.run, self.stop)
        self.ensure_poller()

    def ensure_poller(self) -> None:
        """Start the poller, or restart it when the wizard swapped the bot or chat."""
        key = f"{secretstore.get('telegram_token')}|{self.tg.chat_id}" if self.tg else None
        running = self._poller_stop is not None
        if self.stop.is_set() or (key == self._poller_token and (running or key is None)):
            return
        if running:
            self._poller_stop.set()  # old poller exits after its current long-poll
        if self._poller_token and key != self._poller_token:
            self.store.set("tg_offset", "")  # update ids belong to the old bot
        self._poller_token, self._poller_stop = key, None
        if self.tg is None:
            return
        self._poller_stop = threading.Event()
        poller = TelegramPoller(
            self.tg,
            self.store,
            lambda text: commands.handle(self.guard, text),
            started_at=time.time(),
            menu=commands.MENU,
        )
        sup.supervise("telegram", poller.run, self._poller_stop)

    def pause_poller(self) -> None:
        """Setup reads the bot's updates itself, and Telegram allows one reader per bot."""
        if self._poller_stop:
            self._poller_stop.set()  # setup's first getUpdates ends this poller's long-poll
            self._poller_stop = None

    def check_health(self) -> None:
        def work() -> None:
            tg = self.tg
            if tg is None:
                value = "off"
            else:
                try:
                    tg.get_me()
                    value = "ok"
                except Exception as e:  # noqa: BLE001
                    value = "error: " + self.redactor.redact(str(e) or type(e).__name__)[:80]
            self.guard.report_health("telegram", value)
            self.guard.report_health("drive", "ok" if self.drive else "off")

        threading.Thread(target=work, name="health", daemon=True).start()

    # settings
    def on_settings(self, new) -> None:
        old = self.guard.settings
        config.save(new)
        self.guard.apply_settings(new)
        if new.start_with_windows != old.start_with_windows:
            winapi.set_autostart(new.start_with_windows, autostart_command())

    def test_message(self) -> str:
        if self.tg is None:
            return "Telegram isn't connected. Use Fix first."
        self.outbox.message("Test message from Peephole.")
        return "Queued. It should arrive in a few seconds."

    def setup_finished(self, s, refs: list[str], arm_now: bool) -> None:
        self.on_settings(s)
        self.refresh_clients()
        self.ensure_poller()
        self.check_health()
        if refs:
            self.outbox.photos(refs, "Reference photos for Peephole")
            if self.drive:
                for p in refs:
                    self.outbox.drive(p)
        self.guard.reload_faces()
        if arm_now:
            self.guard.arm("wizard")

    def persist_drive_token(self) -> None:
        tok = self.drive.token_json if self.drive else None
        if tok and tok != self._saved_drive_token:
            try:
                secretstore.set("drive_token", tok)
                self._saved_drive_token = tok
            except Exception as e:  # noqa: BLE001
                log.warning("could not save drive token: %s", type(e).__name__)

    def quit(self) -> None:
        with self._quit_lock:
            if self._quit_done:
                return
            self._quit_done = True
        if self.guard.status().state == "armed":
            self.outbox.message("Peephole was closed on the laptop while armed.")
            self.outbox.flush(5)
        self.persist_drive_token()
        self.guard.stop()
        self.stop.set()
        if self._poller_stop:
            self._poller_stop.set()
        self.store.close()
        self.on_quit_done()


# ---------------------------------------------------------------- selfcheck


def selfcheck(out=print) -> int:
    ok = True

    def line(name: str, text: str) -> None:
        out(f"{name:<11}{text}")

    cam = Camera(config.load().camera_index)
    try:
        opened = cam.open()
        line(
            "camera", "ok (frame read)" if opened and cam.frame() is not None else "FAIL: cannot open or read"
        )
    except Exception as e:  # noqa: BLE001
        line("camera", f"FAIL: {type(e).__name__}")
    finally:
        cam.close()
    line("microphone", "ok" if has_mic() else "none found")
    token = chat = None
    try:
        token, chat = secretstore.get("telegram_token"), secretstore.get("telegram_chat_id")
        line("keyring", f"ok (read, {type(keyring.get_keyring()).__module__})")
    except Exception as e:  # noqa: BLE001
        line("keyring", f"FAIL: {type(e).__name__}")
        ok = False
    if not (token and chat):
        line("telegram", "not configured")
        ok = False
    else:
        try:
            line("telegram", "ok @" + str(TelegramClient(token, chat).get_me().get("username", "?")))
        except Exception as e:  # noqa: BLE001
            line("telegram", "FAIL: " + RedactFilter([token, chat]).redact(str(e) or type(e).__name__)[:80])
            ok = False
    try:
        has_drive = _drive_client_ready() and bool(secretstore.get("drive_token"))
    except Exception:  # noqa: BLE001
        has_drive = False
    line("drive", "client file and token present" if has_drive else "not set up")
    line("autostart", "on" if winapi.autostart_enabled() else "off")
    ac, bat = winapi.on_ac_power(), winapi.battery_percent()
    line(
        "power",
        f"{'on AC' if ac else 'battery' if ac is False else 'unknown'}, battery {bat if bat is not None else '?'}%",
    )
    refs = len(list(paths.refs_dir().glob("ref-*.jpg")))
    model = (paths.refs_dir() / "lbph.yml").exists()
    line("face model", f"{refs} reference photos, model file {'present' if model else 'missing'}")
    line("settings", str(paths.config_path()))
    return 0 if ok else 1


# ---------------------------------------------------------------- GUI


def run_gui(minimized: bool) -> int:
    from PySide6.QtCore import QObject, Qt, QTimer, Signal
    from PySide6.QtWidgets import QApplication

    from peephole.core.engine import Guard
    from peephole.ui import icons, pin_dialog, theme
    from peephole.ui.dashboard import Dashboard
    from peephole.ui.overlay import WarningOverlay
    from peephole.ui.tray import Tray
    from peephole.ui.wizard import Wizard

    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    theme.apply(app)
    app.setWindowIcon(icons.app_icon())

    settings = config.load()
    store = Store(paths.db_path())
    stop = threading.Event()
    overlay = WarningOverlay()
    # Guard needs the outbox and the Runtime needs the guard: build clients once, then attach.
    rt = Runtime(None, Outbox(store, None, None), store, stop, _REDACTOR)
    guard = rt.guard = Guard(settings, store, rt.outbox, overlay)
    rt.refresh_clients()
    guard.start()
    rt.start_threads()
    rt.check_health()
    rt.on_quit_done = overlay.hide_warning

    def ask_pin() -> bool:
        return pin_dialog.ask_pin(None, guard.settings, guard)

    holder: dict = {}

    def open_dashboard() -> None:
        if guard.status().state == "armed" and not ask_pin():
            return
        d = holder["dash"]
        d.show()
        d.raise_()
        d.activateWindow()

    wizards: list = []

    def open_wizard(step: str | None) -> None:
        rt.pause_poller()
        w = Wizard(guard.settings, start_step=step)
        wizards[:] = [w]
        w.closed.connect(rt.ensure_poller)

        def done(s, refs) -> None:
            rt.setup_finished(s, refs, w.arm_now)
            open_dashboard()

        w.finished_setup.connect(done)
        w.show()

    def quit_app() -> None:
        rt.quit()
        app.quit()

    tray = Tray(guard, lambda: guard.settings, open_dashboard, quit_app, ask_pin)

    class Bridge(QObject):
        event = Signal(str, object)

    bridge = Bridge()
    bridge.event.connect(
        lambda e, p: tray.update(p) if e in ("state", "health") else None, Qt.ConnectionType.QueuedConnection
    )
    guard.subscribe(lambda e, p: bridge.event.emit(e, p))

    dash = holder["dash"] = Dashboard(
        guard, guard.settings, rt.on_settings, ask_pin, overlay, open_wizard, rt.test_message
    )
    dash.hidden.connect(tray.notify_hidden_once)

    timer = QTimer()
    timer.timeout.connect(rt.persist_drive_token)
    timer.start(10 * 60 * 1000)
    app.aboutToQuit.connect(rt.quit)

    if not guard.settings.setup_done:
        if not minimized:
            open_wizard(None)
    elif not minimized:
        dash.show()
    code = app.exec()
    rt.quit()
    return code


_REDACTOR = RedactFilter()


# ---------------------------------------------------------------- entry


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="peephole")
    ap.add_argument("--minimized", action="store_true", help="start in the tray only")
    ap.add_argument("--selfcheck", action="store_true", help="print a hardware/config report and exit")
    args = ap.parse_args(argv)
    if args.selfcheck:
        if sys.stdout is not None:
            return selfcheck()
        lines: list[str] = []  # windowed build has no console: write the report to a file instead
        code = selfcheck(lines.append)
        (paths.home() / "selfcheck.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return code
    _REDACTOR.add(secretstore.get("telegram_token"), secretstore.get("telegram_chat_id"))
    setup_logging(_REDACTOR)
    sup.install_excepthooks()
    mutex = winapi.single_instance()
    if mutex is None:
        log.info("another Peephole instance is already running; exiting")
        return 0
    log.info("Peephole starting")
    return run_gui(args.minimized)
