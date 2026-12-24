"""Visual system: a graphite recording desk with enamel transit inks.

Four line inks carry all meaning and nothing else is coloured:
  scarlet  - the host's channel (and a stopped/failed state)
  cobalt   - the other participants' channel
  amber    - delayed: a warning that something needs a look
  green    - running / ready / finished

Graphite layers separate the rail, writing surface and raised controls; only
channel or interaction state introduces chroma. Geometry is based on 8-px cells.
"""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtGui import QColor, QFont, QFontDatabase

# ---- recording desk: shell, canvas, document, active surface ----
INK0 = "#0C111B"      # rail, title bar, deepest
INK1 = "#131A26"      # canvas
INK2 = "#1B2635"      # panels, transcript sheet
INK3 = "#26354A"      # raised, hover
RULE = "#3D5068"      # hairlines
RULE_SOFT = "#2D3C50"

# ---- porcelain (text) ----
PORCELAIN = "#F3F4EF"
MUTED = "#B4C0CE"     # secondary text, 7+:1 on INK1
DIM = "#97A9BF"       # tertiary, disabled-ish, 4.7:1 on INK1

# ---- line inks ----
SCARLET = "#FF796B"
COBALT = "#89B4FF"
AMBER = "#F5C571"
GREEN = "#65D8AA"

SCARLET_DEEP = "#B84B44"

UI_FAMILY = "Bahnschrift"
TEXT_FAMILY = "Segoe UI Variable Text"

SURFACE_EDGE = "#53667D"  # top edge on raised controls
CONTROL_EDGE = "#70849C"  # distinguish form fields from quiet dividers
ACTIVE_ROW = "#34485F"
GRID = 8


def qcolor(hex_: str, alpha: float = 1.0) -> QColor:
    c = QColor(hex_)
    c.setAlphaF(alpha)
    return c


def _first_available(*names: str) -> str:
    families = set(QFontDatabase.families())
    for n in names:
        if n in families:
            return n
    return names[-1]


def resolve_fonts():
    """Windows ships Bahnschrift (a DIN-style wayfinding sans) from 10 on and
    Segoe UI Variable from 11; older systems fall back to Segoe UI."""
    global UI_FAMILY, TEXT_FAMILY
    UI_FAMILY = _first_available("Bahnschrift", "Segoe UI")
    TEXT_FAMILY = _first_available("Segoe UI Variable Text", "Segoe UI")


def ui_font(size: float = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(UI_FAMILY, 10)
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


def text_font(size: float = 11.5) -> QFont:
    f = QFont(TEXT_FAMILY, 10)
    f.setPointSizeF(size)
    return f


def tint_window_chrome(widget) -> None:
    """Dark, ground-coloured title bar on Windows 11 (silently skipped where
    the attributes do not exist)."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi

        def attr(code, value):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, code, ctypes.byref(v), ctypes.sizeof(v))

        def colorref(hex_):
            c = QColor(hex_)
            return c.red() | (c.green() << 8) | (c.blue() << 16)

        attr(20, 1)                      # immersive dark mode
        attr(35, colorref(INK0))         # caption colour
        attr(36, colorref(PORCELAIN))    # caption text
        attr(34, colorref(INK0))         # border
    except Exception:
        pass


def stylesheet() -> str:
    ui = f'"{UI_FAMILY}", "Segoe UI"'
    txt = f'"{TEXT_FAMILY}", "Segoe UI"'
    return f"""
* {{ outline: none; }}
QWidget {{
    background: transparent;
    color: {PORCELAIN};
    font-family: {ui};
    font-size: 10.5pt;
}}
QMainWindow, QDialog, QMessageBox {{ background: {INK1}; }}
QWidget#Canvas, QWidget#Page {{ background: {INK1}; }}
QWidget#Rail {{ background: {INK0}; }}
QToolTip {{
    background: {INK3}; color: {PORCELAIN};
    border: 1px solid {RULE}; padding: 6px 8px;
}}

/* ---- type ---- */
QLabel#H1 {{ font-family: {txt}; font-size: 22pt; font-weight: 600; }}
QLabel#H2 {{ font-size: 13.5pt; font-weight: 600; }}
QLabel#H3 {{ font-size: 11pt; font-weight: 600; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Hint {{ color: {MUTED}; font-family: {txt}; font-size: 10pt; }}
QLabel#Dim {{ color: {DIM}; }}
QLabel#Ok {{ color: {GREEN}; }}
QLabel#Warn {{ color: {AMBER}; }}
QLabel#Bad {{ color: {SCARLET}; }}
QLabel#Timer {{ font-family: "Consolas", monospace; font-size: 24pt; font-weight: 500; }}
QLabel#Status {{ color: {MUTED}; font-size: 10.5pt; }}

/* ---- buttons ---- */
QPushButton {{
    background: {INK2}; color: {PORCELAIN};
    border: 1px solid {RULE}; border-top-color: {SURFACE_EDGE}; border-radius: 7px;
    padding: 8px 16px; font-weight: 500;
}}
QPushButton:hover {{ background: {INK3}; border-color: {DIM}; }}
QPushButton:pressed {{ background: {INK0}; }}
QPushButton:focus {{ border-color: {COBALT}; }}
QPushButton:disabled {{ color: {DIM}; background: {INK1}; border-color: {RULE_SOFT}; }}

QPushButton#Primary {{
    background: {PORCELAIN}; color: {INK0};
    border: 1px solid {PORCELAIN}; font-weight: 600;
    padding: 10px 20px;
}}
QPushButton#Primary:hover {{ background: #FFFFFF; border-color: #FFFFFF; }}
QPushButton#Primary:pressed {{ background: #DCE5ED; }}
QPushButton#Primary:disabled {{
    background: {INK3}; color: {DIM}; border-color: {INK3};
}}
QPushButton#Record {{
    background: {PORCELAIN}; color: {INK0};
    border: 1px solid {PORCELAIN}; font-weight: 600;
    padding: 11px 24px 11px 48px; font-size: 12pt;
}}
QPushButton#Record:hover {{ background: #FFFFFF; border-color: #FFFFFF; }}
QPushButton#Record:pressed {{ background: #DCE5ED; }}
QPushButton#Record:focus {{ border-color: {COBALT}; }}
QPushButton#Record:disabled {{
    background: {INK3}; color: {DIM}; border-color: {INK3};
}}
QPushButton#Stop {{ padding: 11px 20px 11px 44px; font-size: 11.5pt; }}

QMenu {{
    background: {INK2}; color: {PORCELAIN};
    border: 1px solid {RULE}; border-radius: 7px; padding: 6px;
}}
QMenu::item {{ padding: 8px 24px; border-radius: 7px; }}
QMenu::item:selected {{ background: {ACTIVE_ROW}; color: {PORCELAIN}; }}

QPushButton#Quiet {{
    background: transparent; border-color: transparent; color: {MUTED};
    padding: 6px 10px;
}}
QPushButton#Quiet:hover {{ background: {INK2}; color: {PORCELAIN}; }}
QPushButton#Quiet:disabled {{ color: {DIM}; background: transparent; }}
QPushButton#Quiet:enabled:focus, QPushButton#Primary:enabled:focus {{ border-color: {COBALT}; }}

/* ---- inputs ---- */
QLineEdit {{
    background: {INK0}; color: {PORCELAIN};
    border: 1px solid {CONTROL_EDGE}; border-radius: 7px;
    padding: 8px 12px; selection-background-color: {COBALT};
    selection-color: {INK0};
}}
QLineEdit:hover {{ border-color: {DIM}; }}
QLineEdit:focus {{ border-color: {COBALT}; }}
QLineEdit:disabled {{ color: {DIM}; }}

QComboBox {{
    background: {INK0}; color: {PORCELAIN};
    border: 1px solid {CONTROL_EDGE}; border-radius: 7px;
    padding: 7px 12px; min-height: 20px;
}}
QComboBox:hover {{ border-color: {DIM}; }}
QComboBox:focus {{ border-color: {COBALT}; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox QAbstractItemView {{
    background: {INK2}; color: {PORCELAIN};
    border: 1px solid {RULE}; padding: 4px; outline: none;
    selection-background-color: {INK3}; selection-color: {PORCELAIN};
}}

/* ---- lists and tables ---- */
QListWidget {{
    background: {INK0}; border: 1px solid {RULE}; border-radius: 7px;
    padding: 4px; outline: none;
}}
QListWidget::item {{ padding: 8px 10px 8px 28px; border-radius: 7px; color: {MUTED}; }}
QListWidget::item:hover {{ background: {INK2}; color: {PORCELAIN}; }}
QListWidget::item:selected {{ background: {ACTIVE_ROW}; color: {PORCELAIN}; }}
QListWidget:focus, QTableWidget:focus {{ border-color: {COBALT}; }}

QTableWidget {{
    background: {INK2}; alternate-background-color: {INK2};
    border: 1px solid {RULE}; border-radius: 7px;
    gridline-color: transparent; outline: none;
    selection-background-color: {INK3}; selection-color: {PORCELAIN};
}}
QTableWidget::item {{ padding: 0 12px; border-bottom: 1px solid {RULE_SOFT}; }}
QTableWidget::item:hover {{ background: {INK3}; }}
QTableWidget::item:selected {{ background: {ACTIVE_ROW}; color: {PORCELAIN}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {INK1}; color: {MUTED};
    border: none; border-bottom: 1px solid {RULE};
    padding: 10px 12px; font-weight: 500;
}}
QTableCornerButton::section {{ background: {INK2}; border: none; }}

/* ---- scroll bars ---- */
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {RULE}; border-radius: 7px; min-height: 40px; margin: 0 2px;
}}
QScrollBar::handle:vertical:hover {{ background: {DIM}; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {RULE}; border-radius: 7px; min-width: 40px; margin: 2px 0;
}}
QScrollBar::handle:horizontal:hover {{ background: {DIM}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QAbstractScrollArea#Plain {{ border: none; background: transparent; }}

/* ---- sliders ---- */
QSlider::groove:horizontal {{ height: 4px; background: {RULE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {COBALT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
    background: {PORCELAIN}; border: none;
}}
QSlider::handle:horizontal:hover {{ background: #FFFFFF; }}
QSlider::handle:horizontal:focus {{ background: {COBALT}; }}
QSpinBox {{
    background: {INK0}; color: {PORCELAIN};
    border: 1px solid {RULE}; border-radius: 7px; padding: 6px 8px;
    min-width: 64px;
}}
QSpinBox:focus {{ border-color: {COBALT}; }}

/* ---- progress: a line being laid ---- */
QProgressBar {{
    background: {RULE_SOFT}; border: none; border-radius: 2px;
    max-height: 4px; min-height: 4px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {GREEN}; border-radius: 2px; }}

/* ---- transcript sheet ---- */
QFrame#Sheet {{ background: {INK2}; border: 1px solid {RULE}; border-top-color: {SURFACE_EDGE}; border-radius: 10px; }}
QLabel#Draft {{
    background: {INK1}; color: {MUTED}; font-style: italic;
    font-family: {txt}; font-size: 12pt;
    padding: 10px 28px 18px 28px; border-top: 1px solid {RULE_SOFT};
}}
QTextEdit#Transcript {{
    background: {INK2}; color: {PORCELAIN};
    border: 1px solid transparent; border-radius: 9px;
    padding: 20px 28px;
    font-family: {txt}; font-size: 12pt;
    selection-background-color: {COBALT}; selection-color: {INK0};
}}
QTextEdit#Transcript:focus {{ border-color: {COBALT}; }}

/* ---- banners ---- */
QFrame#BannerWarn {{
    background: #302A20; border: 1px solid #725C38; border-left: 3px solid {AMBER}; border-radius: 7px;
}}
QFrame#BannerOk {{
    background: #18302A; border: 1px solid #3F6659; border-left: 3px solid {GREEN}; border-radius: 7px;
}}
QPlainTextEdit {{
    background: {INK0}; color: {PORCELAIN};
    border: 1px solid {RULE}; border-radius: 7px; padding: 10px 12px;
    font-family: "{TEXT_FAMILY}"; font-size: 10.5pt;
    selection-background-color: {COBALT}; selection-color: {INK0};
}}
QPlainTextEdit:hover {{ border-color: {DIM}; }}
QPlainTextEdit:focus {{ border-color: {COBALT}; }}
QFrame#BannerBad {{
    background: #322427; border: 1px solid #774A4B; border-left: 3px solid {SCARLET}; border-radius: 7px;
}}

QFrame#Rule {{ background: {RULE}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#RuleV {{ background: {RULE}; max-width: 1px; min-width: 1px; border: none; }}

QMessageBox QLabel {{ font-family: {txt}; font-size: 10.5pt; color: {PORCELAIN}; }}
QMessageBox QPushButton {{ min-width: 88px; }}
"""
