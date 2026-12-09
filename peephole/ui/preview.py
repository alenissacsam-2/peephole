"""Standalone UI kit preview: `python -m peephole.ui.preview [--shot DIR]`."""

import argparse
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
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

from peephole.ui import icons, theme
from peephole.ui.overlay import WarningOverlay
from peephole.ui.tray import Tray
from peephole.ui.widgets import Plate, Section, Segmented, Stamp, Toggle


class StubGuard:
    """Just enough of Guard for the tray; no engine."""

    def __init__(self):
        self.state, self.mode = "armed", "deter"
        self.subs = []

    def status(self):
        return SimpleNamespace(
            state=self.state,
            mode=self.mode,
            armed_since=datetime.now().astimezone(),
            arming_left_s=None,
            active_incident=None,
            sensors={},
        )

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
        return self._emit()

    def trigger(self, t):
        pass

    def subscribe(self, cb):
        self.subs.append(cb)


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
        app.processEvents()
        return 0

    guard = StubGuard()
    tray = Tray(guard, lambda: SimpleNamespace(pin_hash=""), win.show, app.quit, lambda: True)
    guard.subscribe(lambda _e, s: tray.update(s))
    win._tray = tray  # keep alive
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
