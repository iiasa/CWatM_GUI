"""A small round "go" button: a filled circle in the theme's ``ok_color`` with a crisp
vector arrow (up and to the right) drawn on it - no font glyph, so it looks the same in
every language and theme. Colours are theme tokens read at paint time."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QToolButton

from src.gui.utils import theme


def paint_arrow(p, rect, hover=False, down=False):
    """Draw the round arrow disc into ``rect`` (a QRectF) with painter ``p``."""
    disc = QRectF(rect).adjusted(1, 1, -1, -1)
    base = QColor(theme.c('ok_color'))
    fill = base.lighter(125) if hover else base
    if down:
        fill = base.darker(115)
    p.setPen(Qt.NoPen)
    p.setBrush(fill)
    p.drawEllipse(disc)
    # the arrow: shaft from lower left to upper right, a two-stroke head
    pen = QPen(QColor(theme.c('window_bg')), max(1.6, disc.width() * 0.09))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    c = disc.center()
    r = disc.width() * 0.22
    tip = QPointF(c.x() + r, c.y() - r)
    tail = QPointF(c.x() - r, c.y() + r)
    head = r * 1.05
    p.drawLine(tail, tip)
    p.drawLine(tip, QPointF(tip.x() - head, tip.y()))
    p.drawLine(tip, QPointF(tip.x(), tip.y() + head))


def arrow_icon(size=18):
    """The arrow disc as a QIcon (e.g. for a line edit's leading action)."""
    from PySide6.QtGui import QIcon, QPixmap
    scale = 2                                   # crisp on scaled screens
    pix = QPixmap(size * scale, size * scale)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    paint_arrow(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pix.setDevicePixelRatio(scale)
    return QIcon(pix)


class ArrowButton(QToolButton):
    def __init__(self, parent=None, size=22):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_arrow(p, QRectF(self.rect()), self.underMouse(), self.isDown())
