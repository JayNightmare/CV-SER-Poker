# * Warm charcoal and stone palette, Manrope, line-art styling

from PySide6.QtGui import QColor, QFont, QFontDatabase

BG = "#1C1917"
LINE = "#44403C"
MUTED = "#78716C"
TEXT_DIM = "#D6D3D1"
TEXT = "#FAFAF9"
DANGER = "#EF4444"
OK = "#22C55E"

ACCENT_PRESETS = {
    "Amber": "#F59E0B",
    "Teal": "#14B8A6",
    "Rose": "#F43F5E",
    "Violet": "#8B5CF6",
    "Sky": "#38BDF8",
    "Lime": "#84CC16",
}

FAMILY = "Manrope"
ACCENT = "#F59E0B"


def load_font(path) -> str:
    global FAMILY
    if path.exists():
        font_id = QFontDatabase.addApplicationFont(str(path))
        families = (
            QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        )
        if families:
            FAMILY = families[0]
    return FAMILY


def font(size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(FAMILY)
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


def mix(a: str, b: str, t: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    t = max(0.0, min(1.0, t))
    return QColor(
        round(ca.red() + (cb.red() - ca.red()) * t),
        round(ca.green() + (cb.green() - ca.green()) * t),
        round(ca.blue() + (cb.blue() - ca.blue()) * t),
    )


def read_color(score: float, accent: str) -> QColor:
    """Stone when calm, accent when elevated, red when very stressed."""
    if score < 0.5:
        return mix(TEXT_DIM, accent, (score - 0.12) / 0.38)
    return mix(accent, DANGER, (score - 0.5) / 0.4)


def stylesheet(accent: str) -> str:
    return f"""
    * {{ font-family: "{FAMILY}"; color: {TEXT}; }}
    QMainWindow, QWidget#page, QDialog {{ background: {BG}; }}
    QLabel {{ background: transparent; font-size: 14px; }}
    QLabel[role="muted"] {{ color: {MUTED}; font-size: 13px; }}
    QLabel[role="title"] {{ font-size: 24px; font-weight: 700; }}
    QLabel[role="section"] {{ color: {MUTED}; font-size: 12px; font-weight: 700;
                              letter-spacing: 2px; text-transform: uppercase; }}
    QPushButton {{ background: transparent; border: 1px solid {LINE}; border-radius: 6px;
                   padding: 8px 14px; font-size: 14px; font-weight: 600; }}
    QPushButton:hover {{ border-color: {MUTED}; }}
    QPushButton:pressed {{ background: {LINE}; }}
    QPushButton:disabled {{ color: {MUTED}; border-color: #292524; }}
    QPushButton:checked {{ border-color: {accent}; color: {accent}; }}
    QPushButton[role="primary"] {{ border-color: {accent}; color: {accent}; }}
    QPushButton[role="primary"]:disabled {{ border-color: #292524; color: {MUTED}; }}
    QPushButton[role="danger"] {{ color: {DANGER}; }}
    QPushButton[role="link"] {{ border: none; color: {MUTED}; padding: 4px 6px; }}
    QPushButton[role="link"]:hover {{ color: {TEXT}; }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background: transparent; border: none; border-bottom: 1px solid {LINE};
        padding: 6px 2px; font-size: 14px; selection-background-color: {accent}; }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
        border-bottom: 1px solid {accent}; }}
    QComboBox QAbstractItemView {{ background: {BG}; border: 1px solid {LINE};
        selection-background-color: {LINE}; }}
    QCheckBox {{ font-size: 14px; }}
    QFrame[role="banner"] {{ border: 1px solid {accent}; border-radius: 10px; }}
    QFrame[role="box"] {{ border: 1px solid {LINE}; border-radius: 10px; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QToolTip {{ background: {BG}; border: 1px solid {LINE}; color: {TEXT}; }}
    """
