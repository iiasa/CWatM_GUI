"""Minimal text-based banner logo for Dark Mode: ``CW`` + a raindrop that stands for
the ``a`` (a drop outline with a crossbar reads as an *A*) + ``tM``.

Custom-painted, every colour a theme token read at paint time, so a Mode switch only
needs ``update()``. No image file, so it is sharp at any scale."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from src.gui.utils import theme


class WordmarkLogo(QWidget):
    def __init__(self, parent=None, pixel_size=36):
        super().__init__(parent)
        self._px = pixel_size
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(),
                           self.sizePolicy().verticalPolicy())

    def set_pixel_size(self, px):
        self._px = px
        self.updateGeometry()
        self.update()

    # a "computer language" look: the first of these the system has
    _FAMILIES = ["JetBrains Mono", "Cascadia Mono", "Cascadia Code", "Consolas",
                 "DejaVu Sans Mono", "Courier New"]
    _MARGIN = 16.0                 # space to the left edge of the banner

    def _font(self):
        font = QFont()
        font.setFamilies(self._FAMILIES)
        font.setStyleHint(QFont.Monospace)
        font.setFixedPitch(True)
        font.setWeight(QFont.Normal)
        font.setPixelSize(self._px)
        return font

    def _parts(self):
        fm = QFontMetricsF(self._font())
        gap = self._px * 0.02
        drop_w = fm.horizontalAdvance("a") * 1.05          # one character cell wide
        return fm, gap, drop_w, fm.horizontalAdvance("CW"), fm.horizontalAdvance("tM")

    def sizeHint(self):
        fm, gap, drop_w, left, right = self._parts()
        return QSize(int(left + drop_w + right + 2 * gap + 2 * self._MARGIN),
                     int(self._px * 1.5))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        fm, gap, drop_w, left, _right = self._parts()
        font = self._font()
        p.setFont(font)
        text_col = QColor(theme.c('text'))
        accent = QColor(theme.c('accent'))
        base = (self.height() + fm.ascent() - fm.descent()) / 2.0   # text baseline
        p.setPen(text_col)
        x = self._MARGIN
        p.drawText(QPointF(x, base), "CW")
        x += left + gap
        # the drop: apex up, round belly - the cap height of the letters
        cap = fm.capHeight()
        top = base - cap
        w = drop_w * 0.86
        cx = x + drop_w / 2.0
        r = w / 2.0
        cy = base - r
        path = QPainterPath()
        path.moveTo(cx, top)
        path.cubicTo(cx + r * 0.25, top + (cy - top) * 0.45, cx + r, cy - r * 0.55, cx + r, cy)
        path.arcTo(QRectF(cx - r, cy - r, w, w), 0, -180)
        path.cubicTo(cx - r, cy - r * 0.55, cx - r * 0.25, top + (cy - top) * 0.45, cx, top)
        pen = QPen(accent, max(1.6, self._px * 0.065))
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        bar_y = cy + r * 0.12      # the crossbar that turns the drop into an A
        half = r * 0.55
        p.drawLine(QPointF(cx - half, bar_y), QPointF(cx + half, bar_y))
        x += drop_w + gap
        p.setPen(text_col)
        p.setFont(font)
        p.drawText(QPointF(x, base), "tM")
