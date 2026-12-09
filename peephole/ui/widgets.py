"""Reusable widgets: Toggle, Segmented, Plate, Stamp, Section (see docs/UI.md)."""

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from peephole.ui import theme

# ---------------------------------------------------------------- enamel helpers (Plate + overlay)


def paint_border(p: QPainter, rect: QRectF, radius: float, color: QColor, kind: str = "solid") -> None:
    """1 px inner border: kind solid | dashed | double (second line 3 px further in)."""
    pen = QPen(color, 1.0)
    if kind == "dashed":
        pen.setDashPattern([4.0, 3.0])
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(rect, radius, radius)
    if kind == "double":
        inner = rect.adjusted(3, 3, -3, -3)
        p.drawRoundedRect(inner, max(radius - 3, 0), max(radius - 3, 0))


def paint_screws(p: QPainter, rect: QRectF, inset: float, color: QColor, d: float = 6.0) -> None:
    """Four d-px dots, inset px in from the corners of rect (dot's outer edge)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    for x in (rect.left() + inset, rect.right() - inset - d):
        for y in (rect.top() + inset, rect.bottom() - inset - d):
            p.drawEllipse(QRectF(x, y, d, d))


# ---------------------------------------------------------------- Toggle


class Toggle(QAbstractButton):
    """40x22 pill (inside a 2 px transparent margin that holds the focus ring)."""

    def __init__(self, checked: bool = False, name: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self._t = 1.0 if checked else 0.0
        self.setFixedSize(44, 26)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if name:
            self.setAccessibleName(name)
        self._anim = QVariantAnimation(self, duration=120, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_t)
        self.toggled.connect(self._animate)

    def _set_t(self, v: float) -> None:
        self._t = float(v)
        self.update()

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(2, 2, 40, 22)
        off, on = QColor(theme.LINE_STRONG), QColor(theme.COBALT)
        mix = QColor(
            *(round(off.getRgb()[i] + (on.getRgb()[i] - off.getRgb()[i]) * self._t) for i in range(3))
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(mix)
        p.drawRoundedRect(track, 11, 11)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(2 + 3 + 18 * self._t, 2 + 3, 16, 16))
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.COBALT), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, 42, 24), 12, 12)


# ---------------------------------------------------------------- Segmented


class Segmented(QWidget):
    """Equal-width option group. options: [(value, label)], tooltips: {value: text}."""

    changed = Signal(str)

    def __init__(
        self,
        options: list[tuple[str, str]],
        tooltips: dict[str, str] | None = None,
        name: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._opts = options
        self._tips = tooltips or {}
        self._i = 0
        self.setFixedHeight(34)
        self.setMinimumWidth(80 * len(options))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if name:
            self.setAccessibleName(name)

    def value(self) -> str:
        return self._opts[self._i][0]

    def set_value(self, v: str) -> None:
        """Programmatic change; does not emit."""
        for i, (val, _) in enumerate(self._opts):
            if val == v and i != self._i:
                self._i = i
                self.update()

    def _select(self, i: int) -> None:
        i = max(0, min(len(self._opts) - 1, i))
        if i != self._i:
            self._i = i
            self.update()
            self.changed.emit(self.value())

    def _index_at(self, x: float) -> int:
        return min(len(self._opts) - 1, max(0, int(x / (self.width() / len(self._opts)))))

    def sizeHint(self) -> QSize:
        return QSize(80 * len(self._opts), 34)

    def mousePressEvent(self, e) -> None:
        self._select(self._index_at(e.position().x()))

    def event(self, e) -> bool:
        if e.type() == e.Type.ToolTip:
            tip = self._tips.get(self._opts[self._index_at(e.pos().x())][0], "")
            QToolTip.showText(e.globalPos(), tip, self) if tip else QToolTip.hideText()
            return True
        return super().event(e)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        k = e.key()
        if k in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            self._select(self._i + 1)
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self._select(self._i - 1)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.RAISED))
        p.drawRoundedRect(r, 8, 8)
        w = r.width() / len(self._opts)
        p.setFont(theme.font(13, QFont.Weight.DemiBold))
        for i, (_, label) in enumerate(self._opts):
            seg = QRectF(r.left() + i * w, r.top(), w, r.height())
            if i == self._i:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(theme.INK))
                p.drawRoundedRect(seg.adjusted(0.5, 0.5, -0.5, -0.5), 7.5, 7.5)
            p.setPen(QColor("#FFFFFF" if i == self._i else theme.INK_2))
            p.drawText(seg, Qt.AlignmentFlag.AlignCenter, label)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.COBALT), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)


# ---------------------------------------------------------------- Plate

_PLATE = {
    # state: (fill, headline ink, sub ink, border colour, border kind, primary (text, variant), secondary)
    "disarmed": (theme.BONE, theme.INK, theme.INK_2, theme.INK, "solid", ("Arm", "primary"), None),
    "arming": (theme.COBALT, "#FFFFFF", theme.COBALT_INK, "#FFFFFF", "dashed", ("Cancel", "onPlate"), None),
    "armed": (
        theme.COBALT,
        "#FFFFFF",
        theme.COBALT_INK,
        "#FFFFFF",
        "solid",
        ("Disarm", "onPlate"),
        ("Test alert", "onPlateOutline"),
    ),
    "alert": (theme.SIGNAL, "#FFFFFF", theme.SIGNAL_INK, "#FFFFFF", "double", ("Disarm", "onPlate"), None),
}


class Plate(QWidget):
    """The status plate. Chrome is painted; text and buttons are child widgets."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumHeight(170)
        self._state = "disarmed"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(4)
        self._caps = QLabel()
        self._caps.setFont(theme.caps_font(11))
        self._head = QLabel()
        self._head.setFont(theme.font(28, QFont.Weight.DemiBold, display=True))
        self._sub = QLabel()
        self._sub.setWordWrap(True)
        lay.addWidget(self._caps)
        lay.addWidget(self._head)
        lay.addWidget(self._sub)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.primary_button = QPushButton()
        self.secondary_button = QPushButton()
        row.addWidget(self.primary_button)
        row.addWidget(self.secondary_button)
        row.addStretch(1)
        lay.addLayout(row)
        self.setAccessibleName("Status")
        self.set_state("disarmed", "Not guarding", "Arm it before you leave.")

    def state(self) -> str:
        return self._state

    def set_state(self, state: str, headline: str, sub: str, caps_line: str | None = None) -> None:
        _, head_ink, sub_ink, _, _, (ptext, pvar), sec = _PLATE[state]
        self._state = state
        # QSS would override QWidget fonts' size only; colours come from per-label sheets.
        self._head.setStyleSheet(f"color: {head_ink};")
        self._sub.setStyleSheet(f"color: {sub_ink};")
        self._caps.setStyleSheet(f"color: {sub_ink};")
        self._head.setText(headline)
        self._sub.setText(sub)
        self._caps.setText(caps_line or "")
        self._caps.setVisible(bool(caps_line))
        self.primary_button.setText(ptext)
        theme.set_variant(self.primary_button, pvar)
        # alert: white button with signal text so it does not read as cobalt on orange
        self.primary_button.setStyleSheet(f"color: {theme.SIGNAL};" if state == "alert" else "")
        self.secondary_button.setVisible(sec is not None)
        if sec:
            self.secondary_button.setText(sec[0])
            theme.set_variant(self.secondary_button, sec[1])
        self.setAccessibleDescription(f"{headline}. {sub}")
        self.update()

    def paintEvent(self, _e) -> None:
        fill, _, _, border, kind, _, _ = _PLATE[self._state]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, 14, 14)
        col = QColor(border)
        col.setAlphaF(0.55)
        paint_border(p, r.adjusted(6.5, 6.5, -6.5, -6.5), 8, col, kind)
        paint_screws(p, r, 12, col)


# ---------------------------------------------------------------- Stamp

_STAMPS = {
    "warned": ("WARNED", theme.SIGNAL, False),
    "locked": ("LOCKED", theme.INK, False),
    "alerted": ("ALERTED", theme.INK_2, False),
    "queued": ("QUEUED", theme.INK_2, True),
}


class Stamp(QWidget):
    """Rubber-stamp outcome tag, rotated -3 degrees. kind: warned | locked | alerted | queued."""

    def __init__(self, kind: str = "alerted", parent: QWidget | None = None):
        super().__init__(parent)
        self._kind = kind
        self._font = theme.font(10.5, QFont.Weight.DemiBold)
        self._font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        text = _STAMPS[kind][0]
        w = QFontMetrics(self._font).horizontalAdvance(text) + len(text) * 0.6
        self.setFixedSize(int(w) + 20 + 6, 22 + 6)
        self.setAccessibleName(text.capitalize())
        self.update()

    def paintEvent(self, _e) -> None:
        text, color, dashed = _STAMPS[self._kind]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(QPointF(self.width() / 2, self.height() / 2))
        p.rotate(-3)
        w, h = self.width() - 6, self.height() - 6
        box = QRectF(-w / 2, -h / 2, w, h)
        pen = QPen(QColor(color), 1.5)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(box.adjusted(0.75, 0.75, -0.75, -0.75), 3, 3)
        p.setFont(self._font)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


# ---------------------------------------------------------------- Section


class Section(QWidget):
    """Caps heading + rows separated by 1 px lines."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        head = QLabel(title.upper())
        head.setFont(theme.caps_font(11))
        head.setStyleSheet(f"color: {theme.INK_2};")
        head.setContentsMargins(0, 0, 0, 8)
        head.setAccessibleName(title)
        head.setVisible(bool(title))
        self._lay.addWidget(head)
        self._n = 0

    def add_row(self, widget: QWidget) -> QWidget:
        if self._n:
            line = QFrame()
            line.setFixedHeight(1)
            line.setStyleSheet(f"background: {theme.LINE};")
            self._lay.addWidget(line)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 16, 0, 16)
        hl.addWidget(widget)
        self._lay.addWidget(holder)
        self._n += 1
        return widget
