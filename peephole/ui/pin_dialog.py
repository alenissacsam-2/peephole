"""Modal PIN prompt with a process-wide attempt counter and lockout."""

import math
import time
from datetime import datetime

from PySide6.QtCore import QRegularExpression, Qt, QTimer
from PySide6.QtGui import QFont, QRegularExpressionValidator
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from peephole.pin import verify_pin
from peephole.ui import theme

MAX_TRIES = 5
LOCKOUT_S = 60

_fails = 0
_locked_until = 0.0


def lockout_left(now: float | None = None) -> int:
    """Whole seconds of lockout remaining (0 = not locked)."""
    left = _locked_until - (time.monotonic() if now is None else now)
    return max(0, math.ceil(left))


def register_failure(now: float | None = None) -> int:
    """Count a wrong PIN. Returns tries left; 0 means the lockout just started (counter resets)."""
    global _fails, _locked_until
    _fails += 1
    if _fails >= MAX_TRIES:
        _fails = 0
        _locked_until = (time.monotonic() if now is None else now) + LOCKOUT_S
        return 0
    return MAX_TRIES - _fails


def register_success() -> None:
    global _fails
    _fails = 0


def reset() -> None:
    global _fails, _locked_until
    _fails, _locked_until = 0, 0.0


class _PinDialog(QDialog):
    def __init__(self, parent, settings, guard):
        super().__init__(parent)
        self._settings, self._guard = settings, guard
        self.setWindowTitle("Peephole")
        self.setModal(True)
        self.setMinimumWidth(320)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(8)
        title = QLabel("Enter your PIN")
        title.setFont(theme.font(20, display=True, weight=QFont.Weight.DemiBold))
        lay.addWidget(title)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setMaxLength(12)
        self.edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,12}")))
        self.edit.setAccessibleName("PIN")
        self.edit.textChanged.connect(self._sync)
        self.edit.returnPressed.connect(self._submit)
        lay.addWidget(self.edit)
        self.error = QLabel()
        self.error.setStyleSheet(f"color: {theme.ERROR_INK};")
        self.error.setWordWrap(True)
        self.error.hide()
        lay.addWidget(self.error)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel = QPushButton("Cancel")
        theme.set_variant(self.cancel, "ghost")
        self.cancel.clicked.connect(self.reject)
        self.unlock = QPushButton("Unlock")
        theme.set_variant(self.unlock, "primary")
        self.unlock.setDefault(True)
        self.unlock.clicked.connect(self._submit)
        row.addWidget(self.cancel)
        row.addWidget(self.unlock)
        lay.addSpacing(8)
        lay.addLayout(row)
        self._was_locked = False
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self._tick)
        self._sync()
        self._tick()
        self._timer.start()

    def _sync(self) -> None:
        self.unlock.setEnabled(len(self.edit.text()) >= 4 and lockout_left() == 0)

    def _tick(self) -> None:
        left = lockout_left()
        self.edit.setEnabled(left == 0)
        if left:
            self._error(f"Too many wrong PINs. Try again in {left} s.")
        elif self._was_locked:
            self.error.hide()
            self.edit.setFocus()
        self._was_locked = left > 0
        self._sync()

    def _error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _submit(self) -> None:
        if lockout_left() or not self.unlock.isEnabled():
            return
        if verify_pin(self.edit.text(), self._settings.pin_hash):
            register_success()
            self.accept()
            return
        self.edit.clear()
        if self._guard.status().state == "armed":
            from peephole.core.events import Trigger

            self._guard.trigger(Trigger("pin", "wrong PIN entered", datetime.now().astimezone()))
        tries = register_failure()
        if tries == 0:
            self._tick()
        else:
            self._error(f"Wrong PIN. {tries} {'try' if tries == 1 else 'tries'} left.")
            self.edit.setFocus()


def ask_pin(parent, settings, guard) -> bool:
    dlg = _PinDialog(parent, settings, guard)
    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    return dlg.exec() == QDialog.DialogCode.Accepted
