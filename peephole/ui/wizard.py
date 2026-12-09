"""First-run setup (see docs/UI.md, Wizard)."""

import shutil
import threading
import time
from dataclasses import replace

import cv2
from PySide6.QtCore import QRegularExpression, Qt, Signal
from PySide6.QtGui import QFont, QImage, QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from peephole import paths, secretstore
from peephole.config import Settings
from peephole.media.faces import FaceBook, detect
from peephole.pin import hash_pin, valid_pin
from peephole.remote.drive import DriveUploader
from peephole.remote.telegram import TelegramClient, TelegramError, discover_chat
from peephole.sensors.camera import Camera
from peephole.ui import icons, theme
from peephole.ui.widgets import Segmented

STEPS = ["welcome", "pin", "telegram", "drive", "photos", "ready"]
_GENERIC = "Something went wrong. Check your internet connection and try again."


def telegram_error_text(e: Exception) -> str:
    """Human line with a recovery hint; never includes the token."""
    if not isinstance(e, TelegramError):
        return _GENERIC
    msg = str(e)
    if "401" in msg or "404" in msg:
        return "Telegram rejected that token. Copy it again from @BotFather and press Check."
    if "403" in msg:
        return "Telegram blocked the message. Open your bot, press Start, then try again."
    if "400" in msg:
        return "Telegram could not use that chat. Send /start to your bot again, then press Check."
    if e.retryable:
        return "Could not reach Telegram. Check your internet connection and try again."
    return _GENERIC


def _label(text: str = "", ink2: bool = False, error: bool = False) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    if error:
        lab.setStyleSheet(f"color: {theme.ERROR_INK};")
        lab.hide()
    elif ink2:
        lab.setStyleSheet(f"color: {theme.INK_2};")
    return lab


def _button(text: str, variant: str, slot=None) -> QPushButton:
    b = QPushButton(text)
    theme.set_variant(b, variant)
    if slot:
        b.clicked.connect(lambda _=False: slot())
    return b


def _set_error(lab: QLabel, text: str) -> None:
    lab.setText(text)
    lab.setVisible(bool(text))


class Wizard(QWidget):
    finished_setup = Signal(object, list)
    closed = Signal()
    _tg_msg = Signal(object)
    _drive_msg = Signal(object)
    _frame = Signal(object)
    _cam_err = Signal()
    _progress = Signal(int)
    _captured = Signal()
    _trained = Signal(object)

    def __init__(self, settings: Settings, start_step: str | None = None, camera_factory=Camera):
        super().__init__()
        self._s = settings
        self._steps = [start_step] if start_step in ("telegram", "drive") else list(STEPS)
        self._single = len(self._steps) == 1
        self._camera_factory = camera_factory
        self.arm_now = False
        self._closed = False
        self._pin_hash = settings.pin_hash
        self._token = ""
        self._chat: tuple[str, str] | None = None
        self._ok = {"telegram": False, "photos": False}  # Drive is optional: never gates Next
        self._drive_ok = False
        self._refs: list[str] = []
        self._tg_stop = threading.Event()
        self._cam_stop: threading.Event | None = None
        self._cam_thread: threading.Thread | None = None
        self._capturing = threading.Event()
        self._kept: list = []
        self._target = 8
        self._cur = -1

        self.setWindowTitle("Peephole setup")
        self.setWindowIcon(icons.app_icon())
        self.setFixedSize(520, 620)
        self.setAutoFillBackground(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 28, 32, 24)
        self._stack = QStackedWidget()
        build = {
            "welcome": self._welcome,
            "pin": self._pin,
            "telegram": self._telegram,
            "drive": self._drive,
            "photos": self._photos,
            "ready": self._ready,
        }
        for name in self._steps:
            self._stack.addWidget(build[name]())
        lay.addWidget(self._stack, 1)
        foot = QHBoxLayout()
        self.back_button = _button("Back", "ghost", self._back)
        self.next_button = _button("Continue", "primary", self._next)
        self.arm_button = _button("Arm now", "primary", lambda: self._finish(True))
        self.finish_button = _button("Finish", "secondary", lambda: self._finish(False))
        foot.addWidget(self.back_button)
        foot.addStretch(1)
        for b in (self.finish_button, self.arm_button, self.next_button):
            foot.addWidget(b)
        lay.addLayout(foot)

        self._tg_msg.connect(self._on_tg, Qt.ConnectionType.QueuedConnection)
        self._drive_msg.connect(self._on_drive, Qt.ConnectionType.QueuedConnection)
        self._frame.connect(self._on_frame, Qt.ConnectionType.QueuedConnection)
        self._cam_err.connect(self._on_cam_err, Qt.ConnectionType.QueuedConnection)
        self._progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self._captured.connect(self._on_captured, Qt.ConnectionType.QueuedConnection)
        self._trained.connect(self._on_trained, Qt.ConnectionType.QueuedConnection)
        self._go(0)

    # ------------------------------------------------------------ page helpers

    def _page(self, title: str, *body: str) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        t = QLabel(title)
        t.setFont(theme.font(20, QFont.Weight.DemiBold, display=True))
        lay.addWidget(t)
        for line in body:
            lay.addWidget(_label(line, ink2=True))
        lay.addSpacing(8)
        return w, lay

    # ------------------------------------------------------------ steps

    def _welcome(self) -> QWidget:
        w, lay = self._page(
            "Welcome to Peephole",
            "Arm it when you leave. If someone touches your laptop, it takes photos and a short audio clip "
            "and alerts your phone.",
            "Everything stays on this laptop except what it sends to your Telegram (and Drive, if you turn it on).",
        )
        lay.addStretch(1)
        return w

    def _pin(self) -> QWidget:
        w, lay = self._page(
            "Choose a PIN", "You'll need this to disarm or quit on this laptop. Use 4 to 12 digits."
        )
        self.pin_edit, self.pin_confirm = QLineEdit(), QLineEdit()
        for edit, name in ((self.pin_edit, "PIN"), (self.pin_confirm, "Confirm PIN")):
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.setMaxLength(12)
            edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,12}")))
            edit.setPlaceholderText(name)
            edit.setAccessibleName(name)
            lay.addWidget(edit)
        self.pin_error = _label(error=True)
        lay.addWidget(self.pin_error)
        lay.addStretch(1)
        return w

    def _telegram(self) -> QWidget:
        w, lay = self._page(
            "Connect Telegram",
            "1. Open @BotFather in Telegram.\n2. Send /newbot and follow the steps.\n3. Paste the token it gives you here.",
        )
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("Bot token")
        self.token_edit.setAccessibleName("Bot token")
        self.token_edit.returnPressed.connect(self._check_token)
        row = QHBoxLayout()
        row.addWidget(self.token_edit, 1)
        self.check_button = _button("Check", "secondary", self._check_token)
        row.addWidget(self.check_button)
        lay.addLayout(row)
        self.tg_status = _label()
        self.tg_error = _label(error=True)
        lay.addWidget(self.tg_status)
        lay.addWidget(self.tg_error)
        self.use_chat = _button("Use this chat", "primary", self._use_chat)
        self.use_chat.hide()
        lay.addWidget(self.use_chat, 0, Qt.AlignmentFlag.AlignLeft)
        if secretstore.get("telegram_token") and secretstore.get("telegram_chat_id"):
            self._ok["telegram"] = True  # resumed setup: keep the bot already connected
            self.tg_status.setText("Already connected. Paste a new token to change the bot.")
        lay.addStretch(1)
        return w

    def _drive(self) -> QWidget:
        w, lay = self._page(
            "Google Drive (optional)",
            "Keep a second copy of every capture in your own Drive. You can skip this and add it later.",
        )
        self.drive_choose = _button("Choose client file…", "secondary", self._choose_client)
        self.drive_connect = _button("Connect", "secondary", self._connect_drive)
        self.drive_connect.setEnabled(paths.drive_client_path().exists())
        row = QHBoxLayout()
        row.addWidget(self.drive_choose)
        row.addWidget(self.drive_connect)
        row.addStretch(1)
        lay.addLayout(row)
        self.drive_status = _label()
        self.drive_error = _label(error=True)
        lay.addWidget(self.drive_status)
        lay.addWidget(self.drive_error)
        lay.addStretch(1)
        return w

    def _photos(self) -> QWidget:
        w, lay = self._page(
            "Reference photos",
            "Look at the camera. Peephole keeps only frames with exactly one face, so it can tell you from a stranger.",
        )
        self.preview = QLabel()
        self.preview.setFixedSize(320, 240)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet(f"background: {theme.BONE}; border-radius: 8px;")
        lay.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        row = QHBoxLayout()
        row.addWidget(_label("Photos"))
        self.count = QSpinBox()
        self.count.setRange(5, 10)
        self.count.setValue(8)
        self.count.setAccessibleName("Number of photos")
        row.addWidget(self.count)
        self.capture_button = _button("Start capture", "secondary", self._start_capture)
        row.addWidget(self.capture_button)
        row.addStretch(1)
        lay.addLayout(row)
        self.photo_status = _label()
        self.photo_error = _label(error=True)
        self.skip_photos = _button("Skip photos", "ghost", self._skip_photos)
        self.skip_photos.hide()
        lay.addWidget(self.photo_status)
        lay.addWidget(self.photo_error)
        lay.addWidget(self.skip_photos, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)
        return w

    def _ready(self) -> QWidget:
        w, lay = self._page("You're set", "Pick how it responds and how long you get to walk away.")
        self.mode = Segmented(
            [("silent", "Silent"), ("deter", "Deter"), ("lockdown", "Lockdown")], name="Response"
        )
        self.mode.set_value(self._s.mode)
        lay.addWidget(self.mode)
        self.delay = QSpinBox()
        self.delay.setRange(0, 600)
        self.delay.setSuffix(" s")
        self.delay.setValue(self._s.arm_delay_s)
        self.delay.setAccessibleName("Arm delay")
        row = QHBoxLayout()
        row.addWidget(_label("Arm delay"))
        row.addStretch(1)
        row.addWidget(self.delay)
        lay.addLayout(row)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------ navigation

    def _step(self) -> str:
        return self._steps[self._cur]

    def _go(self, i: int) -> None:
        if self._cur >= 0:
            self._leave(self._step())
        self._cur = i
        self._stack.setCurrentIndex(i)
        if self._step() == "photos":
            self._start_camera()
        self._sync_footer()

    def _leave(self, step: str) -> None:
        if step == "telegram":
            self._tg_stop.set()
        elif step == "photos":
            self._stop_camera()

    def _sync_footer(self) -> None:
        step = self._step()
        last = step == "ready"
        self.back_button.setVisible(self._cur > 0)
        self.next_button.setVisible(not last)
        self.arm_button.setVisible(last)
        self.finish_button.setVisible(last)
        self.next_button.setEnabled(self._single or self._ok.get(step, True))
        self.next_button.setText("Skip" if step == "drive" and not self._drive_ok else "Continue")

    def _back(self) -> None:
        self._go(self._cur - 1)

    def _next(self) -> None:
        step = self._step()
        if step == "pin" and not self._check_pin():
            return
        if self._single:
            self._emit(self._s, [])
        else:
            self._go(self._cur + 1)

    def _check_pin(self) -> bool:
        pin, again = self.pin_edit.text(), self.pin_confirm.text()
        if not valid_pin(pin):
            _set_error(self.pin_error, "Use 4 to 12 digits, numbers only.")
        elif pin != again:
            _set_error(self.pin_error, "The two PINs don't match. Type the same PIN in both boxes.")
        else:
            _set_error(self.pin_error, "")
            self._pin_hash = hash_pin(pin)
            return True
        return False

    def _finish(self, arm_now: bool) -> None:
        self.arm_now = arm_now
        s = replace(
            self._s,
            setup_done=True,
            pin_hash=self._pin_hash,
            mode=self.mode.value(),
            arm_delay_s=self.delay.value(),
            drive_enabled=self._s.drive_enabled or self._drive_ok,
        )
        self._emit(s, list(self._refs))

    def _emit(self, s: Settings, refs: list[str]) -> None:
        self.finished_setup.emit(s, refs)
        self.close()

    def closeEvent(self, e) -> None:
        self._closed = True
        self._tg_stop.set()
        self._stop_camera()
        super().closeEvent(e)
        self.closed.emit()

    # ------------------------------------------------------------ telegram

    def _check_token(self) -> None:
        token = self.token_edit.text().strip()
        if not token:
            _set_error(self.tg_error, "Paste the token from @BotFather first.")
            return
        self._tg_stop.set()  # cancel any earlier wait
        stop = self._tg_stop = threading.Event()
        _set_error(self.tg_error, "")
        self.use_chat.hide()
        self.tg_status.setText("Checking…")

        def work() -> None:
            try:
                name = "@" + str(TelegramClient(token, "").get_me().get("username", "bot"))
                self._tg_msg.emit(("bot", token, name))
                chat = discover_chat(token, timeout_s=120, stop=stop)
                if not stop.is_set():
                    self._tg_msg.emit(("chat", chat))
            except Exception as e:  # noqa: BLE001
                if not stop.is_set():
                    self._tg_msg.emit(("err", telegram_error_text(e)))

        threading.Thread(target=work, daemon=True).start()

    def _on_tg(self, msg) -> None:
        if self._closed:
            return
        kind = msg[0]
        if kind == "bot":
            self._token, self._bot = msg[1], msg[2]
            self.tg_status.setText(
                f"Found {self._bot}. Send /start to {self._bot} in Telegram. Waiting for /start…"
            )
        elif kind == "chat":
            if msg[1] is None:
                self.tg_status.setText("")
                _set_error(self.tg_error, "No /start arrived in 2 minutes. Press Check to wait again.")
            else:
                self._chat = msg[1]
                self.tg_status.setText(f"Found chat: {self._chat[1] or self._chat[0]}")
                self.use_chat.setEnabled(True)
                self.use_chat.show()
        elif kind == "saved":
            self.tg_status.setText("Connected. A confirmation was sent to your phone.")
            self.use_chat.hide()
            self._ok["telegram"] = True
            self._sync_footer()
        else:
            self.tg_status.setText("")
            self.use_chat.setEnabled(True)
            _set_error(self.tg_error, msg[1])

    def _use_chat(self) -> None:
        if not self._chat:
            return
        token, chat_id = self._token, self._chat[0]
        self.use_chat.setEnabled(False)
        _set_error(self.tg_error, "")

        def work() -> None:
            try:
                TelegramClient(token, chat_id).send_message("Peephole is connected.")
                secretstore.set("telegram_token", token)
                secretstore.set("telegram_chat_id", chat_id)
                self._tg_msg.emit(("saved",))
            except Exception as e:  # noqa: BLE001
                self._tg_msg.emit(("err", telegram_error_text(e)))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ drive

    def _choose_client(self) -> None:
        src, _ = QFileDialog.getOpenFileName(self, "Choose client file", "", "JSON (*.json)")
        if not src:
            return
        try:
            shutil.copyfile(src, paths.drive_client_path())
        except OSError:
            _set_error(self.drive_error, "Could not copy that file. Pick it again, or skip Drive for now.")
            return
        _set_error(self.drive_error, "")
        self.drive_status.setText("Client file saved. Press Connect to sign in.")
        self.drive_connect.setEnabled(True)

    def _connect_drive(self) -> None:
        self.drive_connect.setEnabled(False)
        _set_error(self.drive_error, "")
        self.drive_status.setText("Finish signing in in your browser…")

        def work() -> None:
            try:
                token = DriveUploader(paths.drive_client_path(), None).connect_interactive()
                secretstore.set("drive_token", token)
                self._drive_msg.emit(None)
            except Exception:  # noqa: BLE001
                self._drive_msg.emit(
                    "Could not connect to Drive. Check the client file and try Connect again, or skip."
                )

        threading.Thread(target=work, daemon=True).start()

    def _on_drive(self, err) -> None:
        if self._closed:
            return
        if err:
            self.drive_status.setText("")
            self.drive_connect.setEnabled(True)
            _set_error(self.drive_error, err)
            return
        self.drive_status.setText("Connected")
        self._drive_ok = True
        self._sync_footer()

    # ------------------------------------------------------------ reference photos

    def _start_camera(self) -> None:
        self._stop_camera()
        _set_error(self.photo_error, "")
        self.skip_photos.hide()
        stop = self._cam_stop = threading.Event()
        self._cam_thread = threading.Thread(target=self._cam_worker, args=(stop,), daemon=True)
        self._cam_thread.start()

    def _stop_camera(self) -> None:
        self._capturing.clear()
        if self._cam_stop:
            self._cam_stop.set()
        if self._cam_thread:
            self._cam_thread.join(2)  # the worker releases the camera in its finally
        self._cam_stop = self._cam_thread = None

    def _cam_worker(self, stop: threading.Event) -> None:
        cam = self._camera_factory(self._s.camera_index)
        try:
            if not cam.open():
                self._cam_err.emit()
                return
            last, misses = 0.0, 0
            while not stop.is_set():
                f = cam.frame()
                if f is None:
                    misses += 1
                    if misses > 30:
                        self._cam_err.emit()
                        return
                    stop.wait(0.07)
                    continue
                misses = 0
                self._frame.emit(f.copy())
                now = time.monotonic()
                if self._capturing.is_set() and now - last >= 0.8:
                    last = now
                    if len(detect(f)) == 1:
                        self._kept.append(f.copy())
                        self._progress.emit(len(self._kept))
                        if len(self._kept) >= self._target:
                            self._capturing.clear()
                            self._captured.emit()
                stop.wait(1 / 15)
        finally:
            cam.close()

    def _on_frame(self, f) -> None:
        if self._closed or self._step() != "photos":
            return
        h, w = f.shape[:2]
        img = QImage(f.data, w, h, 3 * w, QImage.Format.Format_BGR888)
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(320, 240, Qt.AspectRatioMode.KeepAspectRatio))

    def _on_cam_err(self) -> None:
        if self._closed:
            return
        self.capture_button.setEnabled(False)
        self.photo_status.setText("")
        _set_error(
            self.photo_error,
            "No camera found. Close other apps that use it, or skip photos and add them later.",
        )
        self.skip_photos.show()

    def _start_capture(self) -> None:
        self._kept = []
        self._refs = []
        self._ok["photos"] = False
        self._target = self.count.value()
        self.capture_button.setEnabled(False)
        self.photo_status.setText(f"0 of {self._target}")
        _set_error(self.photo_error, "")
        self._sync_footer()
        self._capturing.set()

    def _on_progress(self, n: int) -> None:
        if not self._closed:
            self.photo_status.setText(f"{n} of {self._target}")

    def _on_captured(self) -> None:
        if self._closed:
            return
        frames = list(self._kept)
        self.photo_status.setText("Saving and learning your face…")

        def work() -> None:
            try:
                d = paths.refs_dir()
                for old in d.glob("ref-*.jpg"):
                    old.unlink()
                saved = []
                for n, f in enumerate(frames, 1):
                    p = d / f"ref-{n}.jpg"
                    cv2.imwrite(str(p), f)
                    saved.append(str(p))
                self._trained.emit((saved, FaceBook(d).train()))
            except Exception:  # noqa: BLE001
                self._trained.emit(None)

        threading.Thread(target=work, daemon=True).start()

    def _on_trained(self, res) -> None:
        if self._closed:
            return
        self.capture_button.setText("Retake")
        self.capture_button.setEnabled(True)
        if res is None:
            self.photo_status.setText("")
            _set_error(self.photo_error, "Could not save the photos. Press Retake, or skip photos.")
            return
        self._refs, used = res
        self.photo_status.setText(f"Saved {len(self._refs)} photos. Face model trained on {used}.")
        self._ok["photos"] = True
        self._sync_footer()

    def _skip_photos(self) -> None:
        self._ok["photos"] = True
        self._refs = []
        self._next()
