"""Full-screen PRIVATE warning overlay, one frameless window per screen."""

from PySide6.QtCore import QObject, QPropertyAnimation, QRect, QRectF, Qt, Signal, Slot
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from peephole.ui import theme
from peephole.ui.widgets import paint_border, paint_screws

_WRAP = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop


class _Window(QWidget):
    def __init__(self, screen, text: str, sub: str):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool,
        )
        self.text, self.sub = text, sub
        self.allow_close = False
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.setWindowOpacity(0.0)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self, duration=180)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)

    def present(self) -> None:
        self.show()
        self.raise_()
        self._fade.start()

    def closeEvent(self, e) -> None:
        e.accept() if self.allow_close else e.ignore()

    def keyPressEvent(self, e) -> None:
        e.accept()  # Esc and everything else ignored

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.COBALT))
        frame = QRectF(self.rect()).adjusted(24.5, 24.5, -24.5, -24.5)
        line = QColor("#FFFFFF")
        line.setAlphaF(0.55)
        paint_border(p, frame, 18, line)
        paint_screws(p, frame, 12, line)

        # centre stack: glyph, PRIVATE, message, sub
        caps = theme.caps_font(14, 0.2)
        msg = theme.font(34, QFont.Weight.DemiBold, display=True)
        subf = theme.font(15)
        w = min(760, self.width() - 160)
        probe = QRect(0, 0, w, 4000)
        mh = QFontMetrics(msg).boundingRect(probe, int(_WRAP), self.text).height()
        sh = QFontMetrics(subf).boundingRect(probe, int(_WRAP), self.sub).height() if self.sub else 0
        ch = QFontMetrics(caps).height()
        total = 72 + 20 + ch + 12 + mh + (14 + sh if sh else 0)
        y = (self.height() - total) / 2
        cx = self.width() / 2

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#FFFFFF"), 3))
        p.drawEllipse(QRectF(cx - 34.5, y + 1.5, 69, 69))  # 72 px ring, 3 px stroke
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(cx - 11, y + 25, 22, 22))
        y += 72 + 20

        def block(font: QFont, color: str, h: float, text: str) -> None:
            nonlocal y
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(QRectF(cx - w / 2, y, w, h), int(_WRAP), text)
            y += h

        block(caps, theme.COBALT_INK, ch, "PRIVATE")
        y += 12
        block(msg, "#FFFFFF", mh, self.text)
        if sh:
            y += 14
            block(subf, theme.COBALT_INK, sh, self.sub)


class WarningOverlay(QObject):
    """Implements UiHooks; show_warning/hide_warning are safe from any thread."""

    _show = Signal(str, str)
    _hide = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._wins: list[_Window] = []
        self._show.connect(self._do_show, Qt.ConnectionType.QueuedConnection)
        self._hide.connect(self._do_hide, Qt.ConnectionType.QueuedConnection)

    @property
    def active(self) -> bool:
        return bool(self._wins)

    def show_warning(self, text: str, sub: str = "") -> None:
        self._show.emit(text, sub)

    def hide_warning(self) -> None:
        self._hide.emit()

    @Slot(str, str)
    def _do_show(self, text: str, sub: str) -> None:
        if self._wins:
            for w in self._wins:
                w.text, w.sub = text, sub
                w.update()
            return
        for screen in QGuiApplication.screens():
            w = _Window(screen, text, sub)
            self._wins.append(w)
            w.present()

    @Slot()
    def _do_hide(self) -> None:
        wins, self._wins = self._wins, []
        for w in wins:
            w.allow_close = True
            w.close()
            w.deleteLater()
