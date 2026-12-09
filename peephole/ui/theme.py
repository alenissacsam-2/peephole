"""Design tokens, fonts and the app-wide stylesheet (see docs/UI.md)."""

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QPushButton

GROUND = "#F3F4F6"
RAISED = "#FFFFFF"
LINE = "#DFE2E8"
LINE_STRONG = "#C9CDD5"
INK = "#14171F"
INK_2 = "#5A6170"
COBALT = "#1F3FAE"
COBALT_HOVER = "#19348F"
COBALT_INK = "#D6DDF5"
BONE = "#E4E7EC"
SIGNAL = "#C2410C"
SIGNAL_INK = "#FFE6D9"
ERROR_BG = "#FFF1E8"
ERROR_INK = "#9A3412"

TEXT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI"]
DISPLAY_FAMILIES = ["Segoe UI Variable Display", "Segoe UI"]


def font(px: float = 13, weight: QFont.Weight = QFont.Weight.Normal, display: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(DISPLAY_FAMILIES if display else TEXT_FAMILIES)
    f.setPixelSize(round(px))
    f.setWeight(weight)
    return f


def caps_font(px: float = 11, spacing_em: float = 0.08) -> QFont:
    f = font(px, QFont.Weight.DemiBold)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, px * spacing_em)
    return f


def set_variant(btn: QPushButton, variant: str) -> None:
    """variant: primary | secondary | ghost | onPlate | onPlateOutline."""
    btn.setProperty("variant", variant)
    btn.style().unpolish(btn)
    btn.style().polish(btn)


def _qss(pill_on: str, pill_off: str) -> str:
    return f"""
QDialog, QMainWindow {{ background: {GROUND}; }}
QWidget {{ color: {INK}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {RAISED}; color: {INK}; border: 1px solid {LINE_STRONG}; padding: 4px 8px; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {{
    background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: 8px; padding: 6px 10px;
    selection-background-color: {COBALT}; selection-color: #FFFFFF;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {COBALT};
}}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 0; border: none;
}}
QLineEdit:disabled, QSpinBox:disabled {{ color: {INK_2}; background: {GROUND}; }}
QPushButton {{
    background: {RAISED}; color: {INK}; border: 1px solid {LINE_STRONG}; border-radius: 8px;
    padding: 0 16px; min-height: 32px; font-weight: 600;
}}
QPushButton:hover {{ border-color: {INK_2}; }}
QPushButton:focus {{ border: 2px solid {COBALT}; }}
QPushButton:disabled {{ color: {INK_2}; background: {LINE}; border-color: {LINE}; }}
QPushButton[variant="primary"] {{ background: {COBALT}; color: #FFFFFF; border: 1px solid {COBALT}; }}
QPushButton[variant="primary"]:hover {{ background: {COBALT_HOVER}; border-color: {COBALT_HOVER}; }}
QPushButton[variant="secondary"] {{ background: transparent; border: 1px solid {LINE_STRONG}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; color: {INK_2}; }}
QPushButton[variant="ghost"]:hover {{ color: {INK}; background: {LINE}; }}
QPushButton[variant="onPlate"] {{ background: #FFFFFF; color: {COBALT}; border: 1px solid #FFFFFF; }}
QPushButton[variant="onPlate"]:hover {{ background: {COBALT_INK}; border-color: {COBALT_INK}; }}
QPushButton[variant="onPlateOutline"] {{ background: transparent; color: #FFFFFF; border: 1px solid #FFFFFF; }}
QPushButton[variant="onPlateOutline"]:hover {{ background: {COBALT_HOVER}; }}
QPushButton[variant="onPlate"]:focus, QPushButton[variant="onPlateOutline"]:focus {{ border: 2px solid #FFFFFF; }}
QPushButton[variant]:disabled {{ color: {INK_2}; background: {LINE}; border-color: {LINE}; }}
QMenu {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 14px 6px 50px; border-radius: 6px; background: transparent; }}
QMenu::item:selected {{ background: {GROUND}; color: {INK}; }}
QMenu::item:disabled {{ color: {INK_2}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 8px; }}
QMenu::indicator {{ width: 30px; height: 16px; left: 10px; }}
QMenu::indicator:non-exclusive:checked, QMenu::indicator:exclusive:checked {{ image: url({pill_on}); }}
QMenu::indicator:non-exclusive:unchecked, QMenu::indicator:exclusive:unchecked {{ image: url({pill_off}); }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {LINE_STRONG}; border-radius: 4px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {INK_2}; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {LINE_STRONG}; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ border: none; background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE_STRONG}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {INK}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 16px; height: 16px; margin: -6px 0; background: #FFFFFF;
    border: 1px solid {LINE_STRONG}; border-radius: 8px;
}}
QSlider::handle:horizontal:focus {{ border: 2px solid {COBALT}; }}
"""


def apply(app: QApplication) -> None:
    from peephole.ui import icons  # lazy: icons imports tokens from here

    app.setStyle("Fusion")
    app.setFont(font())
    pal = QPalette()
    for role, col in (
        (QPalette.ColorRole.Window, GROUND),
        (QPalette.ColorRole.Base, RAISED),
        (QPalette.ColorRole.AlternateBase, GROUND),
        (QPalette.ColorRole.Button, RAISED),
        (QPalette.ColorRole.WindowText, INK),
        (QPalette.ColorRole.Text, INK),
        (QPalette.ColorRole.ButtonText, INK),
        (QPalette.ColorRole.ToolTipBase, RAISED),
        (QPalette.ColorRole.ToolTipText, INK),
        (QPalette.ColorRole.PlaceholderText, INK_2),
        (QPalette.ColorRole.Highlight, COBALT),
        (QPalette.ColorRole.HighlightedText, "#FFFFFF"),
    ):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(_qss(icons.pill_pixmap(True), icons.pill_pixmap(False)))
