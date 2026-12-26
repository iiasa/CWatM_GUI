"""The colours of the CWatM Academy: those of the GUI's Mode (Normal / Dark / Mikhail).

``PALETTE`` is one dict shared by all the Academy's modules and changed in place, so whatever
is built or styled after ``apply()`` uses the current Mode.
"""

from src.gui.utils import theme

PALETTE = {}

# the sea on the Academy's maps: the window background, in Normal a pale blue
_SEA = {"normal": "#d6e4ef"}


def apply():
    """Load the palette of the GUI's Mode; returns the Mode."""
    name = theme.current_theme()
    PALETTE.update(theme.theme_colors(name))
    PALETTE["map_sea"] = _SEA.get(name, PALETTE["window_bg"])
    PALETTE["map_shadow"] = "0,0,0,.25" if name == "normal" else "0,0,0,.65"
    return name


apply()
