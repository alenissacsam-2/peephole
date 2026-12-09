"""Main window (see docs/UI.md, Dashboard)."""

import os
import threading
import wave
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from peephole import paths, secretstore
from peephole.config import Settings
from peephole.media import speech
from peephole.ui import icons, theme
from peephole.ui.tray import ui_state
from peephole.ui.widgets import Plate, Section, Segmented, Stamp, Toggle

VERSION = "Peephole 0.1"
_MODE_TEXT = {
    "silent": "Takes photos and alerts your phone. Nothing on screen.",
    "deter": "Also shows a warning and speaks it aloud.",
    "lockdown": "Also locks Windows right after the first photo.",
}
EMPTY_INCIDENTS = "No incidents yet. Use Test alert to see what your phone receives."


def stamp_kind(incident: dict) -> str:
    actions = incident.get("actions") or []
    return "locked" if "locked" in actions else "warned" if "warned" in actions else "alerted"


def _joined(parts: list[str]) -> str:
    return parts[0] if len(parts) < 2 else ", ".join(parts[:-1]) + " and " + parts[-1]


def sensor_summary(sensors: dict) -> str:
    names = {"camera": "Camera", "input": "input", "power": "charger"}
    watched = [n for k, n in names.items() if sensors.get(k) == "ok"]
    parts = [_joined(watched) + " watched"] if watched else []
    parts += [f"{k} {v}" for k, v in sensors.items() if k in (*names, "mic") and str(v).startswith("error")]
    tg = sensors.get("telegram")
    if tg:
        parts.append("phone connected" if tg == "ok" else "phone not connected")
    return " · ".join(parts) or "Nothing is being watched"


def _audio_seconds(path: str | None) -> int | None:
    if not path:
        return None
    try:
        with wave.open(path) as w:
            return round(w.getnframes() / w.getframerate())
    except (OSError, EOFError, wave.Error, ZeroDivisionError):
        return None


def _hhmm(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%H:%M")  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""


def _label(text: str = "", ink2: bool = False, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    if ink2:
        lab.setStyleSheet(f"color: {theme.INK_2};")
    return lab


def _row(label: str, control: QWidget) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(_label(label))
    lay.addStretch(1)
    lay.addWidget(control)
    return w


def _button(text: str, variant: str, slot: Callable) -> QPushButton:
    b = QPushButton(text)
    theme.set_variant(b, variant)
    b.clicked.connect(lambda _=False: slot())
    return b


class Dashboard(QWidget):
    _event = Signal(str, object)  # guard callback (worker thread) -> UI thread
    _test_done = Signal(str)
    hidden = Signal()

    def __init__(
        self,
        guard,
        settings: Settings,
        on_settings: Callable[[Settings], None],
        ask_pin: Callable[[], bool],
        overlay,
        on_wizard: Callable[[str | None], None],
        on_test_message: Callable[[], str],
    ):
        super().__init__()
        self._guard, self._s, self._on_settings, self._ask_pin = guard, settings, on_settings, ask_pin
        self._overlay, self._on_wizard, self._on_test_message = overlay, on_wizard, on_test_message
        self._unlocked = False
        self._pending: dict = {}
        self._bind: dict = {}
        self.setWindowTitle("Peephole")
        self.setWindowIcon(icons.app_icon())
        self.resize(440, 720)
        self.setMinimumSize(400, 560)

        self._debounce = QTimer(self, singleShot=True, interval=400)
        self._debounce.timeout.connect(self._flush)
        self._tick = QTimer(self, interval=1000)
        self._tick.timeout.connect(self._on_tick)
        self._hide_overlay = QTimer(self, singleShot=True, interval=5000)
        self._hide_overlay.timeout.connect(self._overlay.hide_warning)

        self._build()
        self._event.connect(self._on_event, Qt.ConnectionType.QueuedConnection)
        self._test_done.connect(self._set_test_msg, Qt.ConnectionType.QueuedConnection)
        guard.subscribe(lambda e, p: self._event.emit(e, p))  # never touch widgets here
        self._tick.start()
        self.refresh()

    # ------------------------------------------------------------ build

    def _build(self) -> None:
        s = self._s
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        col = QVBoxLayout(body)
        col.setContentsMargins(24, 20, 24, 24)
        col.setSpacing(24)

        title = QHBoxLayout()
        glyph = QLabel()
        glyph.setPixmap(icons.glyph_pixmap(28, "armed"))
        name = QLabel("Peephole")
        name.setFont(theme.font(20, QFont.Weight.DemiBold, display=True))
        title.addWidget(glyph)
        title.addWidget(name)
        title.addStretch(1)
        col.addLayout(title)

        self.plate = Plate()
        self.plate.primary_button.clicked.connect(self._on_primary)
        self.plate.secondary_button.clicked.connect(self._on_test_alert)
        col.addWidget(self.plate)

        # Response (the mode control stays live while armed; the rest of the app locks around it)
        resp = Section("Response")
        self.unlock_button = _button("Unlock settings", "ghost", self._unlock)
        self.unlock_button.hide()
        self.mode = Segmented(
            [("silent", "Silent"), ("deter", "Deter"), ("lockdown", "Lockdown")], _MODE_TEXT, name="Response"
        )
        self.mode.set_value(s.mode)
        self.mode.changed.connect(self._on_mode)
        self.mode_text = _label(_MODE_TEXT.get(s.mode, ""), ink2=True, wrap=True)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        hl.addWidget(self.unlock_button, 0, Qt.AlignmentFlag.AlignLeft)
        hl.addWidget(self.mode)
        hl.addWidget(self.mode_text)
        resp.add_row(holder)
        col.addWidget(resp)

        sensors = Section("Sensors")
        for label, field in (
            ("Camera watch", "camera_watch"),
            ("Keyboard and mouse", "input_watch"),
            ("Charger unplugged", "power_watch"),
        ):
            sensors.add_row(_row(label, self._toggle(label, field)))
        self.sensitivity = QSlider(Qt.Orientation.Horizontal)
        self.sensitivity.setRange(1, 10)
        self.sensitivity.setValue(s.motion_sensitivity)
        self.sensitivity.setFixedWidth(150)
        self.sensitivity.setAccessibleName("Motion sensitivity")
        self.sens_value = _label(str(s.motion_sensitivity))
        self.sens_value.setMinimumWidth(18)
        self.sensitivity.valueChanged.connect(self._on_sensitivity)
        self._bind["motion_sensitivity"] = lambda v: (
            self._quiet(self.sensitivity, self.sensitivity.setValue, v),
            self.sens_value.setText(str(v)),
        )
        sl = QWidget()
        sll = QHBoxLayout(sl)
        sll.setContentsMargins(0, 0, 0, 0)
        sll.addWidget(self.sensitivity)
        sll.addWidget(self.sens_value)
        sensors.add_row(_row("Motion sensitivity", sl))
        col.addWidget(sensors)

        timing = Section("Timing")
        for label, field, lo, hi, suffix in (
            ("Arm delay", "arm_delay_s", 0, 600, " s"),
            ("Cooldown", "cooldown_s", 10, 3600, " s"),
            ("Photos per incident", "photos_per_incident", 1, 10, ""),
            ("Audio clip (0 = off)", "audio_seconds", 0, 60, " s"),
        ):
            timing.add_row(_row(label, self._spin(label, field, lo, hi, suffix)))
        col.addWidget(timing)

        warning = Section("Warning")
        self.warning_text = QLineEdit(s.warning_text)
        self.warning_text.setMaxLength(200)
        self.warning_text.setAccessibleName("Warning message")
        self.warning_text.textEdited.connect(self._on_warning_text)
        self._bind["warning_text"] = lambda v: (
            self.warning_text.hasFocus()  # don't move the cursor under someone typing
            or (self._quiet(self.warning_text, self.warning_text.setText, v), self.warning_text.home(False))
        )
        wl = QWidget()
        wll = QHBoxLayout(wl)
        wll.setContentsMargins(0, 0, 0, 0)
        wll.addWidget(self.warning_text, 1)
        wll.addWidget(_button("Preview", "secondary", self._preview))
        warning.add_row(wl)
        col.addWidget(warning)

        phone = Section("Phone")
        self.tg_status = _label(wrap=True)
        self.tg_fix = _button("Fix", "secondary", lambda: self._on_wizard("telegram"))
        phone.add_row(_row_widgets(self.tg_status, self.tg_fix))
        self.test_button = _button("Send test message", "secondary", self._send_test)
        self._test_msg = _label(ink2=True, wrap=True)
        self._test_msg.hide()
        tl = QWidget()
        tll = QVBoxLayout(tl)
        tll.setContentsMargins(0, 0, 0, 0)
        tll.setSpacing(8)
        tll.addWidget(self.test_button, 0, Qt.AlignmentFlag.AlignLeft)
        tll.addWidget(self._test_msg)
        phone.add_row(tl)
        self.drive_toggle = Toggle(s.drive_enabled, name="Google Drive")
        self.drive_toggle.toggled.connect(self._on_drive)
        self._bind["drive_enabled"] = lambda v: self._quiet(
            self.drive_toggle, self.drive_toggle.setChecked, v
        )
        self._bind["mode"] = lambda v: (
            self._quiet(self.mode, self.mode.set_value, v),
            self.mode_text.setText(_MODE_TEXT.get(v, "")),
        )
        self.drive_status = _label(ink2=True)
        dl = QWidget()
        dll = QVBoxLayout(dl)
        dll.setContentsMargins(0, 0, 0, 0)
        dll.setSpacing(4)
        dll.addWidget(_row("Google Drive", self.drive_toggle))
        dll.addWidget(self.drive_status)
        phone.add_row(dl)
        col.addWidget(phone)

        inc = Section("Incidents")
        self._inc_box = QWidget()
        self._inc_lay = QVBoxLayout(self._inc_box)
        self._inc_lay.setContentsMargins(0, 0, 0, 0)
        self._inc_lay.setSpacing(12)
        inc.add_row(self._inc_box)
        col.addWidget(inc)

        foot = Section("")
        self.autostart = self._toggle("Start with Windows", "start_with_windows")
        foot.add_row(_row("Start with Windows", self.autostart))
        links = QWidget()
        ll = QHBoxLayout(links)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(_button("Open captures folder", "secondary", self._open_captures))
        ll.addWidget(_button("Run setup again", "secondary", lambda: self._on_wizard(None)))
        ll.addStretch(1)
        foot.add_row(links)
        foot.add_row(_label(VERSION, ink2=True))
        col.addWidget(foot)
        col.addStretch(1)

        # Everything that edits settings; Response (mode) and Incidents stay live.
        self.settings_sections = [sensors, timing, warning, phone, foot]

    def _toggle(self, name: str, field: str) -> Toggle:
        t = Toggle(getattr(self._s, field), name=name)
        t.toggled.connect(lambda v: self._edit(**{field: v}))
        self._bind[field] = lambda v: self._quiet(t, t.setChecked, v)
        return t

    def _spin(self, name: str, field: str, lo: int, hi: int, suffix: str) -> QSpinBox:
        sp = QSpinBox()
        sp.setRange(lo, hi)
        sp.setSuffix(suffix)
        sp.setValue(getattr(self._s, field))
        sp.setFixedWidth(90)
        sp.setAccessibleName(name)
        sp.valueChanged.connect(lambda v: self._edit(**{field: v}))
        self._bind[field] = lambda v: self._quiet(sp, sp.setValue, v)
        return sp

    # ------------------------------------------------------------ settings

    @staticmethod
    def _quiet(widget, setter, value) -> None:
        widget.blockSignals(True)
        setter(value)
        widget.blockSignals(False)
        widget.update()

    def _edit(self, **fields) -> None:
        self._pending.update(fields)
        self._debounce.start()

    def _flush(self) -> None:
        if self._pending:
            changes, self._pending = self._pending, {}
            # Rebuild from the live settings so remote changes (tray, Telegram) are not reverted.
            self._on_settings(replace(self._guard.settings, **changes))

    def _sync_controls(self) -> None:
        s = self._guard.settings
        for field, setter in self._bind.items():
            if field not in self._pending:
                setter(getattr(s, field))

    def _on_sensitivity(self, v: int) -> None:
        self.sens_value.setText(str(v))
        self._edit(motion_sensitivity=v)

    def _on_warning_text(self, text: str) -> None:
        if text.strip():
            self._edit(warning_text=text)

    def _on_drive(self, on: bool) -> None:
        if on and not secretstore.get("drive_token"):
            self.drive_toggle.blockSignals(True)
            self.drive_toggle.setChecked(False)
            self.drive_toggle.blockSignals(False)
            self.drive_toggle.update()
            self._on_wizard("drive")
            return
        self._edit(drive_enabled=on)

    def _on_mode(self, mode: str) -> None:
        if self._guard.status().state == "armed" and not self._ask_pin():
            self.mode.set_value(self._guard.settings.mode)
            return
        self.mode_text.setText(_MODE_TEXT[mode])
        self._guard.set_mode(mode, "dashboard")  # the guard saves the config itself

    def _unlock(self) -> None:
        if self._ask_pin():
            self._unlocked = True
            self._apply_lock(self._guard.status())

    def _apply_lock(self, st) -> None:
        armed = ui_state(st) in ("armed", "alert")
        if not armed:
            self._unlocked = False
        locked = armed and not self._unlocked
        for sec in self.settings_sections:
            sec.setEnabled(not locked)
        self.unlock_button.setVisible(locked)

    # ------------------------------------------------------------ status

    def refresh(self) -> None:
        st = self._guard.status()
        self._render(st)
        self._render_incidents()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.refresh()

    def _on_tick(self) -> None:
        if self.isVisible() and self.plate.state() == "arming":
            self._render(self._guard.status())

    def _on_event(self, event: str, payload) -> None:
        if event == "incident":
            self._render_incidents()
        else:
            self._render(payload if hasattr(payload, "state") else self._guard.status())

    def _render(self, st) -> None:
        state = ui_state(st)
        sensors = st.sensors or {}
        if state == "armed":
            since = st.armed_since.strftime("%H:%M") if st.armed_since else ""
            self.plate.set_state(
                "armed", "Guarding", sensor_summary(sensors), f"ARMED SINCE {since} · {str(st.mode).upper()}"
            )
        elif state == "alert":
            li = getattr(st, "last_incident", None) or {}
            parts = [f"Incident #{st.active_incident}"]
            if li.get("id") == st.active_incident:
                parts += [f"{len(li.get('photos') or [])} photos sent", _hhmm(li.get("started_at"))]
            self.plate.set_state("alert", "Someone's here", " · ".join(p for p in parts if p))
        elif state == "arming":
            self.plate.set_state(
                "arming",
                f"Arming in {st.arming_left_s or 0} s",
                "Step away. It starts watching when this reaches zero.",
            )
        else:
            self.plate.set_state("disarmed", "Not guarding", "Arm it before you leave.")
        self._sync_controls()
        tg = sensors.get("telegram")
        ok = tg == "ok"
        if ok:
            self.tg_status.setText("Connected")
            self.tg_status.setStyleSheet("")
        else:
            self.tg_status.setText(str(tg or "Not set up").removeprefix("error: ").capitalize())
            self.tg_status.setStyleSheet(f"color: {theme.ERROR_INK};")
        self.tg_fix.setVisible(not ok)
        d = sensors.get("drive")
        self.drive_status.setText(
            "Not connected"
            if not self._guard.settings.drive_enabled
            else "Connected"
            if d == "ok"
            else str(d or "Starting…")
        )
        self._apply_lock(st)

    # ------------------------------------------------------------ plate buttons

    def _on_primary(self) -> None:
        state = self.plate.state()
        if state == "disarmed":
            self._guard.arm("dashboard")
        elif state == "arming" or self._ask_pin():
            self._guard.disarm("dashboard")

    def _on_test_alert(self) -> None:
        threading.Thread(target=self._guard.test_alert, daemon=True).start()

    def _preview(self) -> None:
        text = self.warning_text.text().strip() or self._guard.settings.warning_text
        self._overlay.show_warning(text, "Preview")
        self._hide_overlay.start()
        threading.Thread(target=speech.speak, args=(text,), daemon=True).start()

    def _set_test_msg(self, text: str) -> None:
        self._test_msg.setText(text)
        self._test_msg.setVisible(bool(text))

    def _send_test(self) -> None:
        self._set_test_msg("Sending…")

        def work() -> None:
            try:
                msg = self._on_test_message()
            except Exception:  # noqa: BLE001
                msg = "Could not send. Check your connection, or press Fix."
            self._test_done.emit(msg)

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ incidents

    def _render_incidents(self) -> None:
        while self._inc_lay.count():
            w = self._inc_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        rows = self._guard.recent_incidents(20)
        if not rows:
            self._inc_lay.addWidget(_label(EMPTY_INCIDENTS, ink2=True, wrap=True))
        for inc in rows:
            self._inc_lay.addWidget(self._incident_row(inc))

    def _incident_row(self, inc: dict) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        photos = inc.get("photos") or []
        thumb = QPushButton()
        thumb.setFixedSize(44, 33)
        thumb.setCursor(Qt.CursorShape.PointingHandCursor)
        thumb.setStyleSheet(
            f"QPushButton {{ background: {theme.BONE}; border: none; border-radius: 4px; padding: 0; min-height: 0; }}"
        )
        pm = QPixmap(photos[0]) if photos else QPixmap()
        if not pm.isNull():
            pm = pm.scaled(44, 33, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            thumb.setIcon(pm.copy(0, 0, 44, 33))
            thumb.setIconSize(pm.copy(0, 0, 44, 33).size())
            thumb.clicked.connect(lambda _=False, p=photos[0]: self._open(p))
        lay.addWidget(thumb)

        face = inc.get("face")
        reason = str(inc.get("reason") or "incident")
        title = QLabel(reason[:1].upper() + reason[1:] + (f" · {face}" if face else ""))
        title.setFont(theme.font(13, QFont.Weight.DemiBold))
        n = len(photos)
        secs = _audio_seconds(inc.get("audio"))
        meta = [_hhmm(inc.get("started_at")), f"{n} photo{'s' if n != 1 else ''}"]
        if secs is not None:
            meta.append(f"audio {secs} s")
        if inc.get("merged"):
            meta.append(f"merged {inc['merged']}")
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(title)
        text.addWidget(_label(" · ".join(m for m in meta if m), ink2=True))
        lay.addLayout(text, 1)

        stamps = QVBoxLayout()
        stamps.setSpacing(2)
        # "sent" is optional; the engine's dict does not carry it today
        stamps.addWidget(Stamp("queued" if inc.get("sent") is False else stamp_kind(inc)))
        lay.addLayout(stamps)

        row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        folder = str(Path(photos[0]).parent) if photos else str(paths.home() / "captures")
        row.customContextMenuRequested.connect(lambda pos, r=row, f=folder: self._row_menu(r, pos, f))
        return row

    def _row_menu(self, row: QWidget, pos, folder: str) -> None:
        menu = QMenu(self)
        menu.addAction("Open folder").triggered.connect(lambda: self._open(folder))
        menu.exec(row.mapToGlobal(pos))

    def _open_captures(self) -> None:
        self._open(str(paths.home() / "captures"))

    @staticmethod
    def _open(path: str) -> None:
        try:
            os.startfile(path)
        except OSError:
            pass

    def closeEvent(self, e) -> None:
        self._flush()
        e.ignore()
        self.hide()
        self.hidden.emit()


def _row_widgets(left: QWidget, right: QWidget) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(left, 1)
    lay.addWidget(right)
    return w
