"""One place for the GUI's type: the UI family, the six size/weight roles and the
helpers the stylesheet builders call.

Roles (px / weight): title 24/600 · heading 16/600 · subheading 14/600 · body 13/400 ·
small 12/400 · caption 11/400. Only weights 400 and 600 are used.

**Test phase**: the new type applies only in the themes listed in ``ENABLED_THEMES``
(Mikhail for now); every helper returns its ``fallback`` elsewhere, so the other themes
render exactly as before. Adding a theme to ``ENABLED_THEMES`` is the whole rollout.

Inter ships in ``assets/fonts/`` (OFL, variable font) and is registered once at start;
without it the chain falls back to Segoe UI / the system sans."""
import logging

log = logging.getLogger(__name__)

ENABLED_THEMES = ("mikhail",)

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
    return theme.current_theme() in ENABLED_THEMES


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
        font.setPixelSize(ROLES["body"][0])
        font.setStyleHint(QFont.SansSerif)
        app.setFont(font)
    else:
        app.setFont(_orig_font)
