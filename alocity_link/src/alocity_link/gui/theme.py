"""The application's look: one palette, one stylesheet, two themes."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPixmap

from ..branding import icon_path, palette

FONT_STACK = "Segoe UI, Inter, SF Pro Text, Ubuntu, Helvetica Neue, Arial, sans-serif"
MONO_STACK = "Cascadia Mono, Consolas, SF Mono, DejaVu Sans Mono, Menlo, monospace"


def colours(theme: str = "dark") -> dict:
    return palette(theme)


def app_icon() -> QIcon:
    icon = QIcon(str(icon_path()))
    if icon.isNull():  # pragma: no cover - defensive
        return QIcon()
    return icon


def logo_pixmap(size: int = 40) -> QPixmap:
    return QPixmap(str(icon_path())).scaled(
        size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


def base_font(point_size: int = 10) -> QFont:
    for family in ("Segoe UI", "Inter", "DejaVu Sans", "Helvetica Neue", "Arial"):
        if family in QFontDatabase.families():
            font = QFont(family, point_size)
            font.setHintingPreference(QFont.PreferDefaultHinting)
            return font
    return QFont()


def mono_font(point_size: int = 9) -> QFont:
    for family in ("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Menlo", "Courier New"):
        if family in QFontDatabase.families():
            return QFont(family, point_size)
    font = QFont()
    font.setStyleHint(QFont.Monospace)
    font.setPointSize(point_size)
    return font


def qcolor(theme: str, key: str) -> QColor:
    return QColor(colours(theme)[key])


def stylesheet(theme: str = "dark") -> str:
    c = colours(theme)
    return f"""
    * {{
        font-family: {FONT_STACK};
    }}

    QWidget {{
        background-color: {c['bg']};
        color: {c['text']};
        font-size: 13px;
    }}

    /* Labels and checkboxes inherit the window colour otherwise, which paints dark
       rectangles across the surface panels they sit on. */
    QLabel, QCheckBox, QRadioButton {{
        background: transparent;
    }}

    /* Plain container widgets used for layout inside a card must not paint the window
       colour over the card surface. */
    QWidget#Transparent {{
        background: transparent;
    }}

    QToolTip {{
        background-color: {c['surface_alt']};
        color: {c['text']};
        border: 1px solid {c['border']};
        padding: 6px 8px;
    }}

    /* ------------------------------------------------------------ sidebar */
    #Sidebar {{
        background-color: {c['surface']};
        border-right: 1px solid {c['border']};
    }}
    #SidebarTitle {{
        font-size: 15px;
        font-weight: 600;
        color: {c['text']};
    }}
    #SidebarSubtitle {{
        font-size: 11px;
        color: {c['text_muted']};
    }}
    #LightLabel {{
        font-size: 12px;
        color: {c['text']};
    }}
    QLabel#NavHeading {{
        color: {c['text_muted']};
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 1.4px;
        padding: 4px 17px 2px 17px;
    }}
    QPushButton#NavButton {{
        background: transparent;
        border: none;
        border-left: 3px solid transparent;
        padding: 10px 14px;
        text-align: left;
        font-size: 13px;
        color: {c['text_muted']};
        border-radius: 0px;
    }}
    QPushButton#NavButton:hover {{
        background-color: {c['surface_alt']};
        color: {c['text']};
    }}
    QPushButton#NavButton:checked {{
        background-color: {c['surface_alt']};
        border-left: 3px solid {c['accent']};
        color: {c['text']};
        font-weight: 600;
    }}

    /* -------------------------------------------------------------- header */
    #Header {{
        background-color: {c['surface']};
        border-bottom: 1px solid {c['border']};
    }}
    #PageTitle {{
        font-size: 19px;
        font-weight: 600;
    }}
    #PageSubtitle {{
        font-size: 12px;
        color: {c['text_muted']};
    }}

    /* --------------------------------------------------------------- cards */
    #Card, QFrame#Card {{
        background-color: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 10px;
    }}
    #CardTitle {{
        font-size: 11px;
        font-weight: 600;
        color: {c['text_muted']};
        letter-spacing: 1px;
    }}
    #CardValue {{
        font-size: 26px;
        font-weight: 600;
        color: {c['text']};
    }}
    #CardCaption {{
        font-size: 11px;
        color: {c['text_muted']};
    }}
    #SectionTitle {{
        font-size: 15px;
        font-weight: 600;
        padding-top: 4px;
    }}
    #SectionHelp {{
        color: {c['text_muted']};
        font-size: 12px;
    }}
    #FieldHelp {{
        color: {c['text_muted']};
        font-size: 11px;
    }}
    #Muted {{
        color: {c['text_muted']};
    }}
    #Mono {{
        font-family: {MONO_STACK};
        font-size: 12px;
    }}

    /* ------------------------------------------------------------- buttons */
    QPushButton {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['border']};
        border-radius: 6px;
        padding: 7px 14px;
        color: {c['text']};
    }}
    QPushButton:hover {{ border-color: {c['accent']}; }}
    QPushButton:pressed {{ background-color: {c['border']}; }}
    QPushButton:disabled {{ color: {c['text_muted']}; border-color: {c['border']}; }}

    QPushButton#Primary {{
        background-color: {c['accent']};
        color: {c['accent_text']};
        border: 1px solid {c['accent']};
        font-weight: 600;
    }}
    QPushButton#Primary:hover {{ background-color: {c['accent_dim']}; color: {c['text']}; }}
    QPushButton#Danger {{
        background-color: transparent;
        border: 1px solid {c['danger']};
        color: {c['danger']};
    }}
    QPushButton#Danger:hover {{ background-color: {c['danger']}; color: #FFFFFF; }}

    /* --------------------------------------------------------------- pills */
    #PillLive {{
        background-color: {c['live']};
        color: #FFFFFF;
        border-radius: 10px;
        padding: 3px 12px;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    #PillDryRun {{
        background-color: {c['dry_run']};
        color: #04140C;
        border-radius: 10px;
        padding: 3px 12px;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    #PillNeutral {{
        background-color: {c['surface_alt']};
        color: {c['text_muted']};
        border: 1px solid {c['border']};
        border-radius: 10px;
        padding: 3px 12px;
        font-size: 11px;
    }}

    /* -------------------------------------------------------------- inputs */
    QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QComboBox, QTimeEdit, QListWidget, QTableWidget {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['border']};
        border-radius: 6px;
        padding: 6px 8px;
        selection-background-color: {c['accent']};
        selection-color: {c['accent_text']};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus,
    QComboBox:focus, QTimeEdit:focus {{
        border-color: {c['accent']};
    }}
    QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled, QTimeEdit:disabled {{
        color: {c['text_muted']};
        background-color: {c['surface']};
    }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['border']};
        selection-background-color: {c['accent']};
        selection-color: {c['accent_text']};
    }}

    QCheckBox {{ spacing: 8px; }}
    QCheckBox::indicator {{
        width: 17px; height: 17px;
        border: 1px solid {c['border']};
        border-radius: 4px;
        background-color: {c['surface_alt']};
    }}
    QCheckBox::indicator:checked {{
        background-color: {c['accent']};
        border-color: {c['accent']};
        image: none;
    }}
    QCheckBox::indicator:disabled {{ background-color: {c['surface']}; }}

    /* -------------------------------------------------------------- tables */
    QTableWidget {{
        gridline-color: {c['border']};
        alternate-background-color: {c['surface']};
    }}
    QHeaderView::section {{
        background-color: {c['surface']};
        color: {c['text_muted']};
        border: none;
        border-bottom: 1px solid {c['border']};
        padding: 8px 6px;
        font-size: 11px;
        font-weight: 600;
    }}
    QTableWidget::item:selected {{
        background-color: {c['accent_dim']};
        color: {c['text']};
    }}

    /* --------------------------------------------------------------- lists */
    QListWidget::item {{ padding: 7px 8px; border-radius: 5px; }}
    QListWidget::item:selected {{ background-color: {c['accent_dim']}; color: {c['text']}; }}

    /* ------------------------------------------------------------ scrollbar */
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {c['accent_dim']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0px; width: 0px; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {c['border']}; border-radius: 5px; min-width: 30px; }}

    /* ----------------------------------------------------------- scrollarea */
    QScrollArea {{ border: none; background: transparent; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}

    /* ----------------------------------------------------------------- tabs */
    QTabWidget::pane {{ border: 1px solid {c['border']}; border-radius: 8px; top: -1px; }}
    QTabBar::tab {{
        background: transparent;
        color: {c['text_muted']};
        padding: 8px 16px;
        border-bottom: 2px solid transparent;
    }}
    QTabBar::tab:selected {{ color: {c['text']}; border-bottom: 2px solid {c['accent']}; }}

    /* -------------------------------------------------------------- banners */
    #BannerInfo {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['accent_dim']};
        border-radius: 8px;
        padding: 10px 12px;
    }}
    #BannerWarning {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['warning']};
        border-radius: 8px;
        padding: 10px 12px;
    }}
    #BannerDanger {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['danger']};
        border-radius: 8px;
        padding: 10px 12px;
    }}
    #BannerSuccess {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['success']};
        border-radius: 8px;
        padding: 10px 12px;
    }}

    QStatusBar {{
        background-color: {c['surface']};
        border-top: 1px solid {c['border']};
        color: {c['text_muted']};
    }}
    QStatusBar::item {{ border: none; }}

    QSplitter::handle {{ background-color: {c['border']}; }}
    QProgressBar {{
        border: 1px solid {c['border']};
        border-radius: 6px;
        text-align: center;
        background-color: {c['surface_alt']};
    }}
    QProgressBar::chunk {{ background-color: {c['accent']}; border-radius: 5px; }}
    """
