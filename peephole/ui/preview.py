"""Standalone UI kit preview: `python -m peephole.ui.preview [--shot DIR]`."""

import argparse
import sys
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from peephole.config import Settings
from peephole.ui import icons, theme
from peephole.ui.dashboard import Dashboard
from peephole.ui.overlay import WarningOverlay
from peephole.ui.tray import Tray
from peephole.ui.widgets import Plate, Section, Segmented, Stamp, Toggle
from peephole.ui.wizard import STEPS, Wizard


class StubGuard:
    """Just enough of Guard for the tray; no engine."""

    def __init__(self):
        self.state, self.mode = "armed", "deter"
        self.subs = []
        self.settings = Settings()
        self.incidents = []

    def status(self):
        return SimpleNamespace(
            state=self.state,
            mode=self.mode,
            armed_since=datetime.now().astimezone(),
            arming_left_s=None,
            active_incident=None,
            sensors={"camera": "ok", "input": "ok", "power": "ok", "telegram": "ok", "drive": "off"},
            last_incident=None,
        )

    def recent_incidents(self, n):
        return self.incidents[:n]

    def apply_settings(self, s):
        self.settings = s

    def test_alert(self):
        return "Test alert sent."

    def _emit(self) -> str:
        for cb in self.subs:
            cb("state", self.status())
        return "ok"

    def arm(self, source, immediate=False):
        self.state = "armed"
        return self._emit()

    def disarm(self, source):
        self.state = "disarmed"
        return self._emit()

    def set_mode(self, mode, source):
        self.mode = mode
        self.settings = replace(self.settings, mode=mode)
        return self._emit()

    def trigger(self, t):
        pass

    def subscribe(self, cb):
        self.subs.append(cb)


class FakeCamera:
    """Synthetic frames so the wizard's photo step shows a preview with no hardware."""

    def __init__(self, index=0):
        pass

    def open(self):
        return True

    def close(self):
        pass

    def frame(self):
        x = np.linspace(40, 200, 640, dtype=np.uint8)
        return np.dstack([np.tile(x, (480, 1))] * 3)


def fake_incidents() -> list[dict]:
    d = Path(tempfile.mkdtemp(prefix="peephole-prev-"))
    pm = QPixmap(640, 480)
    pm.fill(QColor("#7C8AA5"))
    shot = str(d / "a.jpg")
    pm.save(shot)
    now = datetime.now().astimezone().replace(microsecond=0)
    base = {"started_at": now.isoformat(), "photos": [shot] * 3, "audio": None, "merged": 0}
    return [
        {
            **base,
            "id": 12,
            "reason": "keyboard or mouse used",
            "face": "unknown",
            "merged": 4,
            "actions": ["alerted", "warned"],
        },
        {
            **base,
            "id": 11,
            "reason": "motion near the laptop",
            "face": "owner",
            "actions": ["alerted", "warned", "spoke", "locked"],
        },
        {
            **base,
            "id": 10,
            "reason": "charger unplugged",
            "face": "no face",
            "photos": [str(d / "gone.jpg")],
            "actions": ["alerted"],
            "sent": False,
        },
    ]


def build_dashboard(guard, overlay) -> Dashboard:
    guard.incidents = fake_incidents()
    return Dashboard(
        guard, guard.settings, lambda s: None, lambda: True, overlay, lambda step: None, lambda: "Sent."
    )


def build_window(overlay: WarningOverlay) -> QWidget:
    win = QWidget()
    win.setWindowTitle("Peephole UI kit")
    win.setWindowIcon(icons.app_icon())
    win.resize(980, 1180)
    outer = QHBoxLayout(win)
    outer.setContentsMargins(24, 24, 24, 24)
    outer.setSpacing(32)

    left, right = QVBoxLayout(), QVBoxLayout()
    left.setSpacing(24)
    right.setSpacing(16)
    outer.addLayout(left, 1)
    outer.addLayout(right, 1)

    sec = Section("Controls")
    for label, checked, focus in (("On", True, False), ("Off", False, False), ("Focused", True, True)):
        row = QHBoxLayout()
        t = Toggle(checked, name=label)
        row.addWidget(t)
        row.addWidget(QLabel(label))
        row.addStretch(1)
        w = QWidget()
        w.setLayout(row)
        sec.add_row(w)
        if focus:
            t.setFocus()
    seg = Segmented(
        [("silent", "Silent"), ("deter", "Deter"), ("lockdown", "Lockdown")],
        {"silent": "Takes photos and alerts your phone.", "deter": "Also shows a warning."},
        name="Response",
    )
    seg.set_value("deter")
    sec.add_row(seg)
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(1, 10)
    slider.setValue(5)
    sec.add_row(slider)
    sec.add_row(QSpinBox())
    left.addWidget(sec)

    stamps = Section("Stamps")
    row = QHBoxLayout()
    for k in ("warned", "locked", "alerted", "queued"):
        row.addWidget(Stamp(k))
    row.addStretch(1)
    w = QWidget()
    w.setLayout(row)
    stamps.add_row(w)
    left.addWidget(stamps)

    btn = QPushButton("Show overlay for 5 s")
    theme.set_variant(btn, "primary")

    def show_overlay():
        overlay.show_warning(
            "This laptop is protected. The owner has been alerted.", "Photo recorded · 11:02"
        )
        QTimer.singleShot(5000, overlay.hide_warning)

    btn.clicked.connect(show_overlay)
    left.addWidget(btn)
    for v in ("secondary", "ghost"):
        b = QPushButton(v)
        theme.set_variant(b, v)
        left.addWidget(b)
    left.addStretch(1)

    states = [
        ("disarmed", "Not guarding", "Arm it before you leave.", None),
        ("arming", "Arming in 23 s", "Step away. It starts watching when this reaches zero.", None),
        (
            "armed",
            "Guarding",
            "Camera, input and charger watched · phone connected",
            "ARMED SINCE 09:14 · DETER",
        ),
        ("alert", "Someone's here", "Incident #12 · 3 photos sent · 11:02", None),
    ]
    for st, head, sub, caps in states:
        p = Plate()
        p.set_state(st, head, sub, caps)
        right.addWidget(p)
    right.addStretch(1)
    return win


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", metavar="DIR", help="render PNGs to DIR and exit")
    args = ap.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv[:1])
    theme.apply(app)
    overlay = WarningOverlay()
    win = build_window(overlay)
    win.show()

    if args.shot:
        out = Path(args.shot)
        out.mkdir(parents=True, exist_ok=True)
        app.processEvents()
        win.grab().save(str(out / "preview.png"))
        overlay.show_warning(
            "This laptop is protected. The owner has been alerted and is watching.",
            "Photo and audio recorded · 11:02:37",
        )
        app.processEvents()
        overlay._wins[0].grab().save(str(out / "overlay.png"))
        guard = StubGuard()
        tray = Tray(guard, lambda: SimpleNamespace(pin_hash=""), lambda: None, app.quit, lambda: True)
        tray.menu.adjustSize()
        tray.menu.grab().save(str(out / "tray_menu.png"))
        sheet = icons.glyph_pixmap(16, "disarmed")
        for s in ("arming", "armed", "alert"):
            sheet = _hjoin(sheet, icons.glyph_pixmap(16, s))
        sheet.scaled(sheet.width() * 8, sheet.height() * 8).save(str(out / "glyphs_16x8.png"))
        overlay.hide_warning()
        dash = build_dashboard(StubGuard(), overlay)
        dash.show()
        app.processEvents()
        QTest.qWait(200)
        dash.grab().save(str(out / "dashboard.png"))
        from PySide6.QtWidgets import QScrollArea

        QTest.qWait(200)
        dash.findChild(QScrollArea).widget().grab().save(str(out / "dashboard-full.png"))
        wiz = Wizard(Settings(), camera_factory=FakeCamera)
        wiz.show()
        for i, step in enumerate(STEPS):
            wiz._go(i)
            if step == "photos":
                for _ in range(20):  # let the worker deliver a frame
                    QTest.qWait(50)
            app.processEvents()
            wiz.grab().save(str(out / f"wizard-{step}.png"))
        wiz.close()
        return 0

    guard = StubGuard()
    tray = Tray(guard, lambda: SimpleNamespace(pin_hash=""), win.show, app.quit, lambda: True)
    guard.subscribe(lambda _e, s: tray.update(s))
    win._tray = tray  # keep alive
    win._dash = build_dashboard(guard, overlay)
    win._dash.show()
    return app.exec()


def _hjoin(a, b):
    out = QPixmap(a.width() + b.width(), max(a.height(), b.height()))
    out.fill(QColor("white"))
    p = QPainter(out)
    p.drawPixmap(0, 0, a)
    p.drawPixmap(a.width(), 0, b)
    p.end()
    return out


if __name__ == "__main__":
    sys.exit(main())
