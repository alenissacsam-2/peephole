import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from peephole.ui import icons, pin_dialog
from peephole.ui.overlay import WarningOverlay
from peephole.ui.widgets import Plate, Segmented, Toggle


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_toggle_click_and_space(app):
    t = Toggle(name="x")
    t.show()
    seen = []
    t.toggled.connect(seen.append)
    QTest.mouseClick(t, Qt.MouseButton.LeftButton)
    assert t.isChecked() and seen == [True]
    t.setFocus()
    QTest.keyClick(t, Qt.Key.Key_Space)
    assert not t.isChecked() and seen == [True, False]
    assert t.accessibleName() == "x"


def test_segmented_arrows(app):
    s = Segmented([("a", "A"), ("b", "B"), ("c", "C")])
    s.show()
    got = []
    s.changed.connect(got.append)
    s.setFocus()
    QTest.keyClick(s, Qt.Key.Key_Right)
    QTest.keyClick(s, Qt.Key.Key_Right)
    QTest.keyClick(s, Qt.Key.Key_Right)  # clamped
    QTest.keyClick(s, Qt.Key.Key_Left)
    assert got == ["b", "c", "b"] and s.value() == "b"


def test_plate_buttons(app):
    p = Plate()
    p.set_state("armed", "Guarding", "ok", "ARMED SINCE 09:14 · DETER")
    assert (p.primary_button.text(), p.secondary_button.text()) == ("Disarm", "Test alert")
    assert not p.secondary_button.isHidden()
    p.set_state("disarmed", "Not guarding", "x")
    assert p.primary_button.text() == "Arm" and p.secondary_button.isHidden()
    p.set_state("arming", "Arming in 3 s", "x")
    assert p.primary_button.text() == "Cancel"


def test_glyphs(app):
    for s in ("disarmed", "arming", "armed", "alert"):
        assert not icons.glyph_pixmap(16, s).isNull()
    assert not icons.app_icon().isNull()
    assert icons.pill_pixmap(True).endswith("pill_on.png")


def test_overlay_signals(app):
    o = WarningOverlay()
    o.show_warning("hi", "sub")
    app.processEvents()
    assert o.active
    win = o._wins[0]
    o.show_warning("again", "")
    app.processEvents()
    assert o._wins[0] is win and win.text == "again"
    assert not win.close()  # close ignored while shown
    o.hide_warning()
    app.processEvents()
    assert not o.active


def test_pin_lockout_counter():
    pin_dialog.reset()
    assert [pin_dialog.register_failure(100.0) for _ in range(4)] == [4, 3, 2, 1]
    assert pin_dialog.lockout_left(100.0) == 0
    assert pin_dialog.register_failure(100.0) == 0
    assert pin_dialog.lockout_left(100.0) == 60
    assert pin_dialog.lockout_left(130.5) == 30
    assert pin_dialog.lockout_left(161.0) == 0
    assert pin_dialog.register_failure(200.0) == 4  # counter restarted
    pin_dialog.reset()
