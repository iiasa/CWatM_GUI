"""Vector icons for the settings editor's button row (new design): Save, Save As, Fold All,
Unfold All, Top, Down, Font+, Font-.

Drawn with QPainter from a theme colour (no font glyphs, no image files), so they look the
same in every language and theme and stay crisp on scaled screens. The buttons keep their
English texts as tooltips (translated by the app-wide filter)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

KINDS = ("save", "save_as", "fold", "unfold", "top", "down", "font_plus", "font_minus")


def _chevron(p, cx, cy, half, up):
    """A '^' (up) or 'v' (down) centred on (cx, cy)."""
    d = half * (1 if up else -1)
    p.drawLine(QPointF(cx - half, cy + d * 0.5), QPointF(cx, cy - d * 0.5))
    p.drawLine(QPointF(cx, cy - d * 0.5), QPointF(cx + half, cy + d * 0.5))


def _floppy(p, s):
    p.drawRoundedRect(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), s * 0.08, s * 0.08)
    p.drawRect(QRectF(s * 0.32, s * 0.16, s * 0.32, s * 0.22))            # shutter
    p.drawRoundedRect(QRectF(s * 0.30, s * 0.54, s * 0.40, s * 0.30), s * 0.04, s * 0.04)  # label


def paint_icon(p, kind, size, colour):
    """Draw icon ``kind`` into a ``size`` x ``size`` square with painter ``p``."""
    s = float(size)
    pen = QPen(QColor(colour), max(1.4, s * 0.085))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    c = s / 2
    if kind == "save":
        _floppy(p, s)
    elif kind == "save_as":
        _floppy(p, s * 0.86)
        # a small plus at the lower right: "to a new file"
        p.drawLine(QPointF(s * 0.80, s * 0.58), QPointF(s * 0.80, s * 0.92))
        p.drawLine(QPointF(s * 0.63, s * 0.75), QPointF(s * 0.97, s * 0.75))
    elif kind in ("fold", "unfold"):
        inward = kind == "fold"
        # two chevrons, pointing at each other (fold) or away from each other (unfold)
        _chevron(p, c, s * 0.27, s * 0.26, up=not inward)
        _chevron(p, c, s * 0.73, s * 0.26, up=inward)
    elif kind in ("top", "down"):
        up = kind == "top"
        y_bar = s * 0.20 if up else s * 0.80
        p.drawLine(QPointF(s * 0.22, y_bar), QPointF(s * 0.78, y_bar))
        p.drawLine(QPointF(c, s * 0.34 if up else s * 0.66), QPointF(c, s * 0.80 if up else s * 0.20))
        _chevron(p, c, s * 0.50, s * 0.24, up=up)
    elif kind in ("font_plus", "font_minus"):
        font = QFont()
        font.setPixelSize(int(s * 0.72))
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(0, s * 0.02, s * 0.74, s * 0.96), Qt.AlignCenter, "A")
        mid = QPointF(s * 0.84, s * 0.30)
        p.drawLine(QPointF(mid.x() - s * 0.12, mid.y()), QPointF(mid.x() + s * 0.12, mid.y()))
        if kind == "font_plus":
            p.drawLine(QPointF(mid.x(), mid.y() - s * 0.12), QPointF(mid.x(), mid.y() + s * 0.12))


def toolbar_icon(kind, colour, size=18):
    """The icon as a QIcon (drawn at twice the size for crisp scaled screens)."""
    scale = 2
    pix = QPixmap(size * scale, size * scale)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    paint_icon(p, kind, size * scale, colour)
    p.end()
    pix.setDevicePixelRatio(scale)
    return QIcon(pix)
