"""One place for the GUI's type: the UI family, the six size/weight roles and the
helpers the stylesheet builders call.

Roles (px / weight): title 24/600 · heading 16/600 · subheading 14/600 · body 13/400 ·
small 12/400 · caption 11/400. Only weights 400 and 600 are used.

**Test phase**: the new type applies only in the themes of ``theme.NEW_DESIGN_THEMES``
(Mikhail for now); every helper returns its ``fallback`` elsewhere, so the other themes
render exactly as before.

Inter ships in ``assets/fonts/`` (OFL, variable font) and is registered once at start;
without it the chain falls back to Segoe UI / the system sans."""
import logging

log = logging.getLogger(__name__)

FAMILY = "Inter"
FALLBACKS = ("Segoe UI", "sans-serif")

ROLES = {                      # role: (px, weight)
    "title": (24, 600),
    "heading": (16, 600),
    "subheading": (14, 600),
    "body": (13, 400),
    "small": (12, 400),
    "caption": (11, 400),
}

_loaded = None                 # True / False once load_fonts() has run
_orig_font = None              # the application font before we changed it


def enabled():
    from src.gui.utils import theme
    return theme.new_design()


def load_fonts():
    """Register the bundled Inter once; True when it is available."""
    global _loaded
    if _loaded is not None:
        return _loaded
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        return False          # the font database needs an application; try again later
    _loaded = False
    try:
        from PySide6.QtGui import QFontDatabase
        from src.gui.utils.assets import asset_path
        font_id = QFontDatabase.addApplicationFont(asset_path("fonts/Inter-Variable.ttf"))
        _loaded = font_id >= 0
    except Exception:
        log.debug("typography: Inter not loaded", exc_info=True)
    return _loaded


def family_css(fallback="'Segoe UI', sans-serif"):
    """The ``font-family`` value for a stylesheet."""
    if not enabled():
        return fallback
    names = ([FAMILY] if load_fonts() else []) + list(FALLBACKS[:-1])
    return ", ".join(f"'{n}'" for n in names) + f", {FALLBACKS[-1]}"


def px(role, fallback):
    return ROLES[role][0] if enabled() else fallback


def weight(role, fallback):
    return ROLES[role][1] if enabled() else fallback


def font_css(role, fallback_px, fallback_weight):
    """``font-size: …px; font-weight: …;`` for a role (the fallbacks outside the
    enabled themes)."""
    return (f"font-size: {px(role, fallback_px)}px; "
            f"font-weight: {weight(role, fallback_weight)};")


def apply_app_font(app):
    """Set (or restore) the application font for the active theme."""
    global _orig_font
    from PySide6.QtGui import QFont
    if _orig_font is None:
        _orig_font = QFont(app.font())
    if enabled() and load_fonts():
        font = QFont(FAMILY)
        # Given in points (= the body px at the screen's logical dpi), never with
        # setPixelSize: a pixel-sized app font has pointSize() == -1, and Qt's
        # Windows style then calls setPointSize(-1) on it (QDateEdit's
        # setCalendarPopup), which prints "QFont::setPointSize: Point size <= 0".
        screen = app.primaryScreen() if hasattr(app, "primaryScreen") else None
        dpi = screen.logicalDotsPerInchY() if screen is not None else 96.0
        font.setPointSizeF(ROLES["body"][0] * 72.0 / (dpi or 96.0))
        font.setStyleHint(QFont.SansSerif)
        app.setFont(font)
    else:
        app.setFont(_orig_font)


def outlined_button_css(colour):
    """The flat outlined, rounded button of the new design (Show Basin, the gear window of
    Full Waterbalance), outlined in ``colour``."""
    from src.gui.utils import theme
    return (f"QPushButton {{ {font_css('small', 12, 600)} "
            f"color: {theme.c('text')}; background: transparent; "
            f"border: 1px solid {colour}; border-radius: 12px; "
            "padding: 6px 14px; min-width: 70px; min-height: 26px; }"
            f"QPushButton:hover {{ color: {colour}; background: {theme.c('surface_bg')}; }}"
            f"QPushButton:checked {{ background: {colour}; color: {theme.c('window_bg')}; }}"
            f"QPushButton:disabled {{ color: {theme.c('text_gray')}; "
            f"border-color: {theme.c('border')}; }}")
