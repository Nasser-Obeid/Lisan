"""Dark (default) and light themes: a Fusion palette plus a QSS stylesheet."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#1d1f24", "surface": "#25282e", "surface2": "#2d3138", "input": "#1a1c20",
        "border": "#3a3e47", "border_strong": "#4b505b",
        "text": "#e7e8eb", "muted": "#9aa1ad", "disabled": "#6b717c",
        "accent": "#4f8cff", "accent_hover": "#6a9eff", "accent_pressed": "#3b74de",
        "accent_text": "#ffffff", "accent_soft": "#2a3a5c",
        "danger": "#ef5f57", "success": "#3fbf6b", "warning": "#e0a43a",
        "selection": "#33476e", "drop_bg": "#21252c", "drop_hover": "#263552",
    },
    "light": {
        "bg": "#f3f4f7", "surface": "#ffffff", "surface2": "#eceef2", "input": "#ffffff",
        "border": "#d3d7de", "border_strong": "#b9bec8",
        "text": "#1c1f25", "muted": "#5d6470", "disabled": "#9aa0aa",
        "accent": "#2f6fec", "accent_hover": "#4a82f0", "accent_pressed": "#2259c7",
        "accent_text": "#ffffff", "accent_soft": "#dce7fd",
        "danger": "#d93f37", "success": "#1f9d4c", "warning": "#b7791f",
        "selection": "#cfdcf8", "drop_bg": "#f8f9fb", "drop_hover": "#e6eefc",
    },
}

_current = "dark"


def current_theme() -> str:
    return _current


def colors(name: str | None = None) -> dict[str, str]:
    return THEMES.get(name or _current, THEMES["dark"])


def status_color(level: str) -> str:
    c = colors()
    return {"ok": c["success"], "done": c["success"], "warn": c["warning"], "warning": c["warning"],
            "fail": c["danger"], "error": c["danger"], "failed": c["danger"],
            "muted": c["muted"]}.get(level, c["text"])


def _palette(c: dict[str, str]) -> QPalette:
    p = QPalette()
    R = QPalette.ColorRole
    G = QPalette.ColorGroup
    p.setColor(R.Window, QColor(c["bg"]))
    p.setColor(R.WindowText, QColor(c["text"]))
    p.setColor(R.Base, QColor(c["input"]))
    p.setColor(R.AlternateBase, QColor(c["surface2"]))
    p.setColor(R.ToolTipBase, QColor(c["surface2"]))
    p.setColor(R.ToolTipText, QColor(c["text"]))
    p.setColor(R.PlaceholderText, QColor(c["disabled"]))
    p.setColor(R.Text, QColor(c["text"]))
    p.setColor(R.Button, QColor(c["surface2"]))
    p.setColor(R.ButtonText, QColor(c["text"]))
    p.setColor(R.BrightText, QColor(c["danger"]))
    p.setColor(R.Highlight, QColor(c["accent"]))
    p.setColor(R.HighlightedText, QColor(c["accent_text"]))
    p.setColor(R.Link, QColor(c["accent"]))
    p.setColor(R.Light, QColor(c["border_strong"]))
    p.setColor(R.Midlight, QColor(c["border"]))
    p.setColor(R.Mid, QColor(c["border"]))
    p.setColor(R.Dark, QColor(c["bg"]))
    p.setColor(R.Shadow, QColor("#000000"))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, role, QColor(c["disabled"]))
    p.setColor(G.Disabled, R.Highlight, QColor(c["border"]))
    return p


def stylesheet(c: dict[str, str]) -> str:
    return f"""
QWidget {{
    font-size: 10pt;
}}
QMainWindow, QDialog {{
    background: {c['bg']};
}}
QToolTip {{
    background: {c['surface2']}; color: {c['text']};
    border: 1px solid {c['border_strong']}; padding: 6px; border-radius: 6px;
}}
QMenuBar {{ background: {c['bg']}; padding: 2px; }}
QMenuBar::item {{ padding: 4px 10px; border-radius: 4px; }}
QMenuBar::item:selected {{ background: {c['surface2']}; }}
QMenu {{ background: {c['surface']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 20px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c['selection']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 4px 8px; }}

QGroupBox {{
    background: {c['surface']};
    border: 1px solid {c['border']};
    border-radius: 10px;
    margin-top: 14px;
    padding: 14px 12px 10px 12px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 12px; padding: 0 6px; color: {c['text']};
}}
QGroupBox QWidget {{ font-weight: normal; }}

QTabWidget::pane {{
    border: 1px solid {c['border']}; border-radius: 10px; top: -1px;
    background: {c['bg']};
}}
QTabBar::tab {{
    background: transparent; color: {c['muted']};
    padding: 8px 14px; margin-right: 2px;
    border: 1px solid transparent; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
}}
QTabBar::tab:selected {{
    background: {c['bg']}; color: {c['text']};
    border-color: {c['border']};
}}
QTabBar::tab:hover:!selected {{ color: {c['text']}; }}

QPushButton {{
    background: {c['surface2']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 7px;
    padding: 6px 14px; min-height: 18px;
}}
QPushButton:hover {{ border-color: {c['border_strong']}; background: {c['surface']}; }}
QPushButton:pressed {{ background: {c['bg']}; }}
QPushButton:disabled {{ color: {c['disabled']}; border-color: {c['border']}; }}
QPushButton:default {{ border-color: {c['accent']}; }}
QPushButton#primaryButton {{
    background: {c['accent']}; color: {c['accent_text']}; border: none;
    font-size: 12pt; font-weight: 600; padding: 9px 28px; border-radius: 9px;
}}
QPushButton#primaryButton:hover {{ background: {c['accent_hover']}; }}
QPushButton#primaryButton:pressed {{ background: {c['accent_pressed']}; }}
QPushButton#primaryButton:disabled {{ background: {c['border']}; color: {c['disabled']}; }}
QPushButton#dangerButton {{ padding: 9px 18px; border-radius: 9px; }}
QPushButton#dangerButton:enabled {{ color: {c['danger']}; border-color: {c['danger']}; }}
QPushButton#linkButton {{
    background: transparent; border: none; color: {c['accent']}; padding: 2px 4px;
}}
QPushButton#linkButton:hover {{ text-decoration: underline; }}

QToolButton {{
    background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 3px 6px;
    color: {c['text']};
}}
QToolButton:hover {{ background: {c['surface2']}; border-color: {c['border']}; }}
QToolButton#chip {{
    background: {c['accent_soft']}; color: {c['text']};
    border: 1px solid {c['accent']}; border-radius: 11px; padding: 2px 9px;
}}
QToolButton#chip:hover {{ background: {c['selection']}; }}
QToolButton#sectionToggle {{
    font-weight: 600; border: none; padding: 4px 2px; color: {c['muted']};
}}
QToolButton#sectionToggle:hover {{ color: {c['text']}; background: transparent; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QFontComboBox {{
    background: {c['input']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 6px;
    padding: 4px 7px; selection-background-color: {c['accent']};
    selection-color: {c['accent_text']};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {c['accent']};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: {c['disabled']}; background: {c['surface2']};
}}
QComboBox QAbstractItemView {{
    background: {c['surface']}; border: 1px solid {c['border']};
    selection-background-color: {c['selection']}; selection-color: {c['text']};
    outline: none;
}}

QListWidget, QTreeWidget, QTableWidget {{
    background: {c['input']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 8px;
    alternate-background-color: {c['surface']};
    selection-background-color: {c['selection']}; selection-color: {c['text']};
    outline: none;
}}
QListWidget::item, QTreeWidget::item {{ padding: 4px 4px; }}
QHeaderView::section {{
    background: {c['surface2']}; color: {c['muted']};
    border: none; border-bottom: 1px solid {c['border']};
    padding: 5px 8px; font-weight: 600;
}}
QTableCornerButton::section {{ background: {c['surface2']}; border: none; }}

QProgressBar {{
    background: {c['surface2']}; border: 1px solid {c['border']}; border-radius: 7px;
    text-align: center; color: {c['text']}; min-height: 14px; max-height: 14px;
    font-size: 8pt;
}}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 6px; }}

QSlider::groove:horizontal {{
    height: 4px; background: {c['border']}; border-radius: 2px;
}}
QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {c['accent_text']}; border: 2px solid {c['accent']};
    width: 12px; height: 12px; margin: -6px 0; border-radius: 8px;
}}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border_strong']}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['border_strong']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {c['border']}; }}

QFrame#dropZone {{
    background: {c['drop_bg']};
    border: 2px dashed {c['border_strong']};
    border-radius: 14px;
}}
QFrame#dropZone[hover="true"] {{
    background: {c['drop_hover']}; border-color: {c['accent']};
}}
QFrame#bottomBar {{
    background: {c['surface']}; border-top: 1px solid {c['border']};
}}
QFrame#card {{
    background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px;
}}
QLabel#hint {{ color: {c['muted']}; font-size: 9pt; }}
QLabel#title {{ font-size: 13pt; font-weight: 600; }}
QLabel#panelTitle {{ font-size: 11pt; font-weight: 600; }}
QLabel#dropTitle {{ font-size: 12pt; font-weight: 600; color: {c['text']}; }}
QLabel#dropIcon {{ font-size: 28pt; color: {c['accent']}; }}
QLabel#stageLabel {{ color: {c['muted']}; }}
QLabel#warning {{ color: {c['warning']}; }}
QLabel#error {{ color: {c['danger']}; }}
QCheckBox#small, QLabel#small {{ font-size: 9pt; }}
QCheckBox {{ spacing: 8px; }}
QRadioButton {{ spacing: 8px; }}
"""


def apply_theme(app: QApplication, name: str = "dark") -> None:
    """Switch the whole application to ``name`` ("dark" or "light")."""
    global _current
    _current = name if name in THEMES else "dark"
    c = THEMES[_current]
    try:
        app.setStyle("Fusion")
    except Exception:
        pass
    app.setPalette(_palette(c))
    app.setStyleSheet(stylesheet(c))
