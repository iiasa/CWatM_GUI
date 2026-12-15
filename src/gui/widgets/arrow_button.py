"""A small round "go" button: a filled circle in the theme's ``ok_color`` with a crisp
vector arrow (up and to the right) drawn on it - no font glyph, so it looks the same in
every language and theme. Colours are theme tokens read at paint time."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QToolButton

from src.gui.utils import theme


class ArrowButton(QToolButton):
    def __init__(self, parent=None, size=22):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        disc = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        base = QColor(theme.c('ok_color'))
        fill = base.lighter(125) if self.underMouse() else base
        if self.isDown():
            fill = base.darker(115)
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawEllipse(disc)
        # the arrow: shaft from lower left to upper right, a two-stroke head
        ink = QColor(theme.c('window_bg'))
        pen = QPen(ink, max(1.6, self.width() * 0.09))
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
