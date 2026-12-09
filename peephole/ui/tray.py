"""System tray icon and menu."""

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from peephole.ui.icons import tray_icon

_MODES = (("silent", "Silent"), ("deter", "Deter"), ("lockdown", "Lockdown"))
_balloon_shown = False


def ui_state(status) -> str:
    """Map engine Status to a glyph state: disarmed | arming | armed | alert."""
    if status.state == "armed" and status.active_incident is not None:
        return "alert"
    return str(status.state.value if hasattr(status.state, "value") else status.state)


def tooltip(status) -> str:
    return {
        "disarmed": "Peephole — Not guarding",
        "arming": "Peephole — Arming",
        "armed": f"Peephole — Guarding ({str(status.mode).capitalize()})",
        "alert": "Peephole — Someone's here",
    }[ui_state(status)]


class Tray(QObject):
    def __init__(self, guard, settings_getter, on_open_dashboard, on_quit, ask_pin):
        super().__init__()
        self._guard, self._settings, self._ask_pin, self._quit = guard, settings_getter, ask_pin, on_quit
        self._state = ""
        self.icon = QSystemTrayIcon(tray_icon("disarmed"))
        self.menu = QMenu()
        self.armed_action = self._action("Armed", checkable=True)
        self.armed_action.triggered.connect(self._on_armed)
        self.menu.addSeparator()
        label = self.menu.addAction("RESPONSE")
        label.setEnabled(False)
        self._modes: dict[str, QAction] = {}
        group = QActionGroup(self.menu)
        group.setExclusive(True)
        for key, text in _MODES:
            a = self._action(text, checkable=True)
            group.addAction(a)
            a.triggered.connect(lambda _c=False, k=key: self._on_mode(k))
            self._modes[key] = a
        self.menu.addSeparator()
        self.menu.addAction("Open dashboard").triggered.connect(lambda: on_open_dashboard())
        self.menu.addAction("Quit").triggered.connect(self._on_quit)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(
            lambda r: on_open_dashboard() if r == QSystemTrayIcon.ActivationReason.Trigger else None
        )
        self.update(guard.status())
        self.icon.show()

    def _action(self, text: str, checkable: bool) -> QAction:
        a = QAction(text, self.menu)
        a.setCheckable(checkable)
        self.menu.addAction(a)
        return a

    def _is_armed(self) -> bool:
        return self._guard.status().state == "armed"

    def _set_checked(self, action: QAction, on: bool) -> None:
        action.blockSignals(True)
        action.setChecked(on)
        action.blockSignals(False)

    def _on_armed(self, checked: bool) -> None:
        if checked:
            self._guard.arm("tray")
        elif self._is_armed() and not self._ask_pin():
            self._set_checked(self.armed_action, True)
        else:
            self._guard.disarm("tray")

    def _on_mode(self, mode: str) -> None:
        if self._is_armed() and not self._ask_pin():
            self.update(self._guard.status())  # revert the radio
            return
        self._guard.set_mode(mode, "tray")

    def _on_quit(self) -> None:
        if self._is_armed() and not self._ask_pin():
            return
        self._quit()

    def update(self, status) -> None:
        st = ui_state(status)
        if st != self._state:
            self._state = st
            self.icon.setIcon(tray_icon(st))
        self.icon.setToolTip(tooltip(status))
        self._set_checked(self.armed_action, status.state in ("armed", "arming"))
        for key, a in self._modes.items():
            self._set_checked(a, key == status.mode)

    def notify_hidden_once(self) -> None:
        global _balloon_shown
        if not _balloon_shown:
            _balloon_shown = True
            self.icon.showMessage(
                "Peephole", "Peephole is still running in the tray.", QSystemTrayIcon.MessageIcon.Information
            )
