"""QPainter-drawn glyphs: tray/app icons per state and menu pill indicators."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from peephole import paths
from peephole.ui import theme


def _painter(pm: QPixmap) -> QPainter:
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return p


def glyph_pixmap(size: int, state: str) -> QPixmap:
    """Peephole glyph: ring + pupil. Geometry sits on half pixels so it stays crisp at 16 px."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = _painter(pm)
    c = QPointF(size / 2, size / 2)
    stroke = max(1.5, round(size * 0.09 * 2) / 2)
    pupil_r = size * 0.15
    if state in ("armed", "alert"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.COBALT if state == "armed" else theme.SIGNAL))
        p.drawEllipse(c, size / 2 - 1, size / 2 - 1)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(c, pupil_r, pupil_r)
    else:
        col = QColor(theme.INK if state == "disarmed" else theme.COBALT)
        pen = QPen(col, stroke)
        if state == "arming":
            pen.setDashPattern([2.0, 1.6])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        r = size / 2 - 1 - stroke / 2
        p.drawEllipse(c, r, r)
        if state == "disarmed":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(c, pupil_r, pupil_r)
    p.end()
    return pm


def _icon(state: str, sizes: tuple[int, ...]) -> QIcon:
    ic = QIcon()
    for s in sizes:
        ic.addPixmap(glyph_pixmap(s, state))
    return ic


def app_icon() -> QIcon:
    return _icon("armed", (16, 20, 24, 32, 48, 256))


def tray_icon(state: str) -> QIcon:
    return _icon(state, (16, 20, 24, 32))


def pill_pixmap(on: bool) -> str:
    """30x16 toggle-pill PNG for QMenu::indicator; written once, returns a forward-slash path."""
    f = paths.home() / "cache" / f"pill_{'on' if on else 'off'}.png"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        pm = QPixmap(30, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = _painter(pm)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.COBALT if on else theme.LINE_STRONG))
        p.drawRoundedRect(QRectF(0, 0, 30, 16), 8, 8)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(16 if on else 2, 2, 12, 12))
        p.end()
        pm.save(str(f), "PNG")
    return f.as_posix()
