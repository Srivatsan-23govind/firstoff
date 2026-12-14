"""Colours and type.

The window is a drawing sheet with a photograph of the part on it: one grey page, black text, and one colour. The colour
is the orange of a marked-up print, and it only ever means one thing: there is work left here.
"""
import re
import ctypes
from functools import lru_cache
from html import escape
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

HERE = Path(__file__).parent
LIGHT = dict(page="#E6E7E7", lit="#F8F8F7", ink="#17181A", mute="#5C5F62", faint="#C9CBCB", line="#A9ADAE", soft="#DADCDC", field="#F1F2F1", signal="#D33F08", on="#FFFFFF", sheet="#FFFFFF")
DARK = dict(page="#1F2022", lit="#3E3F41", ink="#F0F0EE", mute="#A3A6A8", faint="#4A4C4F", line="#6B6E71", soft="#2D2E31", field="#2A2B2D", signal="#E9530F", on="#17181A", sheet="#FFFFFF")
INK = "#17181A"                     # on the metal, which is pale in both themes
now = dict(LIGHT)


def use(dark):
    now.clear()
    now.update(DARK if dark else LIGHT)


def dark():
    return now["page"] == DARK["page"]


def colour(name):
    return QColor(now.get(name, name))


@lru_cache
def family():
    for f in ("Geist-Regular.ttf", "Geist-Medium.ttf"):
        QFontDatabase.addApplicationFont(str(HERE / "fonts" / f))
    return "Geist" if "Geist" in QFontDatabase.families() else "Segoe UI"


def font(size=15, medium=False):
    """Two weights. Figures all have the same width, so columns of numbers line up."""
    f = QFont(family())
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.Medium if medium else QFont.Weight.Normal)
    f.setFeature(QFont.Tag("tnum"), 1)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    if size >= 22:
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 97.8)
    return f


def rich(text, line):
    """Plain text with a set distance between lines."""
    text = re.sub(r"(?<=[\d.]) (mm|°C|g|kg|min|h|MPa|g/cm³|mm³|cm³)(?![\w³])", "\u00a0\\1", str(text)).replace(", mm", ",\u00a0mm")     # a number never loses its unit at the end of a line
    return f'<p style="margin:0; line-height:{line}px; -qt-line-height-type:fixed">{escape(str(text)).replace(chr(10), "<br>")}</p>'


def palette():
    p, R = QPalette(), QPalette.ColorRole
    for role, name in ((R.Window, "page"), (R.Base, "field"), (R.AlternateBase, "soft"), (R.Button, "page"), (R.Text, "ink"), (R.WindowText, "ink"), (R.ButtonText, "ink"), (R.Highlight, "ink"),
                       (R.HighlightedText, "on"), (R.Accent, "ink"), (R.PlaceholderText, "mute"), (R.ToolTipBase, "ink"), (R.ToolTipText, "on"), (R.Mid, "faint"), (R.Dark, "mute"), (R.Light, "field")):
        p.setColor(role, QColor(now[name]))
    return p


def sheet():
    t = now
    return f"""
    QMainWindow, QDialog, #page {{ background: {t['page']}; }}
    QScrollArea, #scrolled {{ background: transparent; border: 0; }}
    QToolTip {{ background: {t['ink']}; color: {t['on']}; border: 0; padding: 6px 9px; }}
    QPushButton#go {{ background: {t['ink']}; color: {t['on']}; border: 2px solid {t['ink']}; border-radius: 6px; }}
    QPushButton#go:hover {{ background: {'#33363A' if t['page'] == LIGHT['page'] else '#FFFFFF'}; }}
    QPushButton#go:focus {{ border: 2px solid {t['mute']}; }}
    QPushButton#go:disabled {{ background: {t['soft']}; border-color: {t['soft']}; color: {t['mute']}; }}
    QPushButton#plain {{ background: transparent; border: 1px solid {t['faint']}; border-radius: 6px; padding: 0 16px; color: {t['ink']}; }}
    QPushButton#plain:hover, QPushButton#plain:focus {{ border-color: {t['ink']}; }}
    QPushButton#plain:disabled {{ color: {t['mute']}; }}
    QLineEdit, QPlainTextEdit {{ background: transparent; color: {t['ink']}; border: 0; border-bottom: 1px solid {t['faint']}; border-radius: 0; padding: 5px 0; selection-background-color: {t['ink']}; selection-color: {t['on']}; }}
    QLineEdit:hover, QPlainTextEdit:hover {{ border-bottom-color: {t['mute']}; }}
    QLineEdit:focus, QPlainTextEdit:focus {{ border-bottom: 1px solid {t['ink']}; }}
    QLineEdit[bad="true"] {{ border-bottom: 1px solid {t['signal']}; }}
    QLineEdit#value {{ border-bottom: 1px solid {t['faint']}; }}
    QLineEdit#value:hover {{ border-bottom-color: {t['mute']}; }}
    QLineEdit#value:focus {{ border-bottom-color: {t['ink']}; }}
    QLineEdit#value[bad="true"] {{ border-bottom-color: {t['signal']}; }}
    QMenu {{ background: {t['lit'] if t['page'] == LIGHT['page'] else t['field']}; border: 1px solid {t['faint']}; padding: 6px; }}
    QMenu::item {{ padding: 8px 30px 8px 12px; border-radius: 4px; color: {t['ink']}; }}
    QMenu::item:selected {{ background: {t['soft']}; }}
    QMenu::item:disabled {{ color: {t['mute']}; }}
    QMenu::separator {{ height: 1px; background: {t['faint']}; margin: 6px 12px; }}
    QMenu::indicator {{ width: 0; }}
    QSlider::groove:horizontal {{ height: 1px; background: {t['mute']}; }}
    QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -7px 0; border-radius: 7px; background: {t['ink']}; }}
    QTableWidget {{ background: transparent; border: 0; gridline-color: transparent; outline: 0; color: {t['ink']}; selection-background-color: {t['soft']}; selection-color: {t['ink']}; }}
    QTableWidget::item {{ border-bottom: 1px solid {t['faint']}; padding: 0 10px 0 0; }}
    QHeaderView, QHeaderView::section {{ background: transparent; color: {t['mute']}; border: 0; border-bottom: 1px solid {t['mute']}; padding: 6px 10px 6px 0; font-weight: 400; }}
    QComboBox {{ background: transparent; border: 0; border-bottom: 1px solid {t['faint']}; padding: 5px 0; color: {t['ink']}; }}
    QComboBox:hover {{ border-bottom-color: {t['mute']}; }} QComboBox:focus {{ border-bottom-color: {t['ink']}; }}
    QComboBox::drop-down {{ border: 0; width: 18px; }} QComboBox::down-arrow {{ image: url("{(HERE / ('chevron_dark.svg' if dark() else 'chevron.svg')).as_posix()}"); width: 10px; }}
    QComboBox QAbstractItemView {{ background: {t['lit'] if t['page'] == LIGHT['page'] else t['field']}; border: 1px solid {t['faint']}; selection-background-color: {t['soft']}; selection-color: {t['ink']}; outline: 0; padding: 6px; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {t['faint']}; border-radius: 4px; min-height: 36px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['mute']}; }}
    QScrollBar:horizontal {{ background: transparent; height: 8px; }}
    QScrollBar::handle:horizontal {{ background: {t['faint']}; border-radius: 4px; min-width: 36px; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; width: 0; height: 0; }}
    """


def frame_colour(window):
    """Windows 11 paints the title bar in the page colour, so the window reads as one sheet."""
    c = lambda h: ctypes.c_int(int(h[5:7] + h[3:5] + h[1:3], 16))
    try:
        w = int(window.winId())
        for what, value in ((20, ctypes.c_int(dark())), (35, c(now["page"])), (36, c(now["mute"])), (34, c(now["faint"]))):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(w, what, ctypes.byref(value), 4)
    except (AttributeError, OSError):
        pass                        # an older Windows keeps its own title bar


def moving():
    """False when Windows is set to show no animations."""
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)
