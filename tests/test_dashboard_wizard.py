import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from peephole.config import Settings
from peephole.ui.dashboard import Dashboard, stamp_kind
from peephole.ui.wizard import Wizard


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeGuard:
    def __init__(self, state="disarmed"):
        self.settings = Settings()
        self.state = state

    def status(self):
        return SimpleNamespace(
            state=self.state,
            mode=self.settings.mode,
            armed_since=None,
            arming_left_s=None,
            active_incident=None,
            sensors={"telegram": "ok"},
            last_incident=None,
        )

    def subscribe(self, cb):
        pass

    def recent_incidents(self, n):
        return []

    def set_mode(self, mode, source):
        self.settings = replace(self.settings, mode=mode)
        return "ok"


def make(guard, ask=lambda: True):
    got = []
    d = Dashboard(guard, guard.settings, got.append, ask, MagicMock(), lambda s: None, lambda: "ok")
    return d, got


def test_debounce_fires_once(app):
    d, got = make(FakeGuard())
    d.sensitivity.setValue(7)
    d.sensitivity.setValue(8)
    QTest.qWait(700)
    assert len(got) == 1 and got[0].motion_sensitivity == 8


def test_remote_mode_change_not_reverted(app):
    g = FakeGuard()
    d, got = make(g)
    g.settings = replace(g.settings, mode="lockdown")  # tray/Telegram, behind our back
    d.sensitivity.setValue(3)
    QTest.qWait(700)
    assert got[0].mode == "lockdown" and got[0].motion_sensitivity == 3


def test_lock_while_armed(app):
    g = FakeGuard("armed")
    answers = [False, True]
    d, _ = make(g, ask=lambda: answers.pop(0))
    assert all(not s.isEnabled() for s in d.settings_sections)
    d.unlock_button.click()
    assert all(not s.isEnabled() for s in d.settings_sections)
    d.unlock_button.click()
    assert all(s.isEnabled() for s in d.settings_sections)
    g.state = "disarmed"
    d.refresh()
    assert all(s.isEnabled() for s in d.settings_sections)


def test_stamp_mapping():
    assert stamp_kind({"actions": ["alerted", "warned", "locked"]}) == "locked"
    assert stamp_kind({"actions": ["alerted", "warned"]}) == "warned"
    assert stamp_kind({"actions": ["alerted"]}) == "alerted"
    assert stamp_kind({}) == "alerted"


def test_wizard_pin_validation(app):
    w = Wizard(Settings())
    w._go(1)
    w.pin_edit.setText("12")
    w.pin_confirm.setText("12")
    w._next()
    assert w._step() == "pin" and not w.pin_error.isHidden()
    w.pin_edit.setText("1234")
    w.pin_confirm.setText("1235")
    w._next()
    assert w._step() == "pin" and "match" in w.pin_error.text()
    w.pin_confirm.setText("1234")
    w._next()
    assert w._step() == "telegram" and w._pin_hash.startswith("scrypt$")
    w.close()


def test_wizard_drive_step_can_be_skipped(app):
    class NoCamera:
        def __init__(self, index):
            pass

        def open(self):
            return False

        def close(self):
            pass

    w = Wizard(Settings(), camera_factory=NoCamera)
    w._go(w._steps.index("drive"))
    assert w.next_button.isEnabled() and w.next_button.text() == "Skip"
    w.next_button.click()
    assert w._step() == "photos"
    w.close()


def test_wizard_resumes_with_saved_telegram(app):
    from peephole import secretstore

    assert not Wizard(Settings())._ok["telegram"]
    secretstore.set("telegram_token", "t")
    secretstore.set("telegram_chat_id", "1")
    w = Wizard(Settings())
    w._go(w._steps.index("telegram"))
    assert w.next_button.isEnabled() and "Already connected" in w.tg_status.text()
    w.close()


def test_wizard_start_step_telegram(app):
    s = Settings()
    w = Wizard(s, start_step="telegram")
    got = []
    w.finished_setup.connect(lambda a, b: got.append((a, b)))
    w.next_button.click()
    assert got == [(s, [])]
