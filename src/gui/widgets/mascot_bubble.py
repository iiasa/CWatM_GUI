"""The mascot's speech bubble - a plugin's ``show_tip``: a random animal of assets/ani
(bought or not) with a short tip
beside it, floating in the main window above the live discharge trace.

It is a child of the main window (it moves and minimises with it), never takes the focus,
closes by itself after a while - later while the mouse is on it - and a new tip replaces
the one shown. The text is plain text, never rich text. Colours are theme tokens.
"""

import logging

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout

log = logging.getLogger("cwatm_gui.mascot")

SHOW_MS = 15000          # how long a tip stays
AFTER_HOVER_MS = 5000    # how long it stays after the mouse left it
PICTURE_PX = 64          # the images' own size (assets/ani are 64 x 64)


def mascot_name(mw=None):
    """The animal that speaks: a random one of all the images in assets/ani for every
    tip - bought in the Shop or not (the Shop only decides the sparkline's animal)."""
    import random
    from src.gui.widgets.discharge_sparkline import animal_names
    names = animal_names(use_images=True)
    # B311 accepted: picking a picture, not a security decision
    return random.choice(names) if names else ""  # nosec B311


def display_name(name):
    """The animal's name as the bubble says it: ``_`` becomes a blank, and nothing from a
    ``(`` or the first digit on ('Octopus (Carla)' -> 'Octopus', 'Mallard duck 64x64'
    -> 'Mallard duck', 'nile_crocodile_64x64' -> 'Nile crocodile')."""
    import re
    text = (name or "").replace("_", " ")
    text = re.split(r"[(\d]", text, maxsplit=1)[0]
    text = " ".join(text.split())
    return text[:1].upper() + text[1:]


def animal_picture(mw, device_ratio=1.0):
    """``(pixmap, name)`` of the mascot, drawn from the 64 px image straight at the
    screen's device pixels (no logical-size upscale, so it stays sharp at 125-200 %)."""
    from src.gui.widgets.discharge_sparkline import image_animals
    name = mascot_name(mw)
    pixmap = QPixmap(dict(image_animals()).get(name) or "")
    if pixmap.isNull():
        return pixmap, name
    ratio = max(1.0, float(device_ratio or 1.0))
    side = round(PICTURE_PX * ratio)
    if side != pixmap.width():
        pixmap = pixmap.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap, name


class MascotBubble(QFrame):
    def __init__(self, mw, text, sender=""):
        super().__init__(mw)
        from src.gui.utils import theme
        self.mw = mw
        self.setObjectName("mascotBubble")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet(
            f"#mascotBubble {{ background: {theme.c('surface_bg')};"
            f" border: 2px solid {theme.c('accent')}; border-radius: 14px; }}"
            f"#mascotBubble QLabel {{ color: {theme.c('text')}; background: transparent;"
            f" border: none; }}"
            f"#mascotBubble QLabel#mascotSender {{ color: {theme.c('accent')}; }}"
            f"#mascotBubble QToolButton {{ border: none; color: {theme.c('text')};"
            f" background: transparent; font-size: 11pt; }}")
        pixmap, name = animal_picture(mw, mw.devicePixelRatioF())
        picture = QLabel(self)
        picture.setPixmap(pixmap)
        picture.setFixedSize(PICTURE_PX, PICTURE_PX)
        picture.setAlignment(Qt.AlignTop)
        who = QLabel(f"{display_name(name) or 'CWatM'} says", self)
        if sender:                       # which plugin sent the tip: on hover only
            self.setToolTip(f"Tip from the plugin {sender}")
        who.setObjectName("mascotSender")
        who.setTextFormat(Qt.PlainText)
        body = QLabel(text, self)
        body.setTextFormat(Qt.PlainText)       # a plugin's text is never rich text
        body.setWordWrap(True)
        body.setMinimumWidth(240)
        body.setMaximumWidth(340)
        close = QToolButton(self)
        close.setText("×")
        close.setToolTip("Close the tip")
        close.clicked.connect(self.close)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        texts.addWidget(who)
        texts.addWidget(body)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 6, 10)
        row.addWidget(picture, 0, Qt.AlignTop)
        row.addLayout(texts, 1)
        row.addWidget(close, 0, Qt.AlignTop)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)

    def popup(self):
        self.adjustSize()
        self.move(self._place())
        self.show()
        self.raise_()
        self._timer.start(SHOW_MS)

    def _place(self):
        """Above the live discharge trace when it is shown, else bottom left."""
        mw, size = self.mw, self.sizeHint()
        spark = getattr(mw, "discharge_sparkline", None)
        try:
            if spark is not None and spark.isVisible():
                top_left = spark.mapTo(mw, QPoint(0, 0))
                x, y = top_left.x(), top_left.y() - size.height() - 6
            else:
                x, y = 16, mw.height() - size.height() - 40
        except RuntimeError:            # the trace was deleted
            x, y = 16, mw.height() - size.height() - 40
        x = max(8, min(x, mw.width() - size.width() - 8))
        y = max(8, min(y, mw.height() - size.height() - 8))
        return QPoint(x, y)

    def enterEvent(self, event):
        self._timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._timer.start(AFTER_HOVER_MS)
        super().leaveEvent(event)
