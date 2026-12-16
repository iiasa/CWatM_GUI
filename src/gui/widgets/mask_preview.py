"""A small picture of the MaskMap (the basin) with the gauges as dots, shown beside the
PathOut / MaskMap / Gauges fields of the main window.

Custom-painted from theme tokens (no WebEngine, nothing heavy imported here); the data
comes from ``basin_viewer.mask_preview_image`` / ``mask_preview_points``. A click asks
the main window to open Show Basin."""
from PySide6.QtCore import QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QWidget

from src.gui.utils import i18n, theme


class MaskPreview(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(150, 104)
        self.setToolTip("The basin of the MaskMap with the gauges (click: Show Basin)")
        self._img = None            # QImage of the basin, accent coloured
        self._img_green = None      # the same basin in Show Basin's mask green (over a map)
        self._base = None           # QImage of sea / land / rivers (approximate basin)
        self._backdrop = None       # optional terrain picture
        self._shape = None          # (rows, cols)
        self._points = []           # [(fx, fy, inside)]

    def set_data(self, image, points, layers=None):
        """``image`` a 2D bool array (or None to clear), ``points`` [(fx, fy, inside)],
        ``layers`` optional ``{'land', 'river'}`` bool arrays of the same shape: the picture
        then also shows the sea, the land and the big rivers around the basin."""
        self._points = list(points or [])
        self._base = None
        if image is None:
            self._img, self._img_green, self._shape = None, None, None
            self._backdrop = None
        else:
            h, w = image.shape
            import numpy as np                  # already loaded when there is a mask

            def bgra(token):
                c = QColor(theme.c(token))
                return (c.blue(), c.green(), c.red(), 255)       # BGRA in memory

            def qimage(arr):
                return QImage(arr.tobytes(), w, h, 4 * w, QImage.Format_ARGB32).copy()

            if layers is not None and layers['land'].shape == image.shape:
                base = np.zeros((h, w, 4), dtype=np.uint8)
                base[:, :] = bgra('window_bg')                   # sea
                base[layers['land']] = bgra('border')            # land
                base[layers['river']] = bgra('text_gray')        # big rivers
                self._base = qimage(base)
            argb = np.zeros((h, w, 4), dtype=np.uint8)
            argb[np.asarray(image, dtype=bool)] = bgra('accent')
            self._img = qimage(argb)
            green = np.zeros((h, w, 4), dtype=np.uint8)
            green[np.asarray(image, dtype=bool)] = (0, 170, 0, 255)    # BGRA, as Show Basin's mask
            self._img_green = qimage(green)
            self.setCursor(Qt.PointingHandCursor)
            self._shape = (h, w)
        self.update()

    def set_backdrop(self, picture):
        """A background map picture (QImage) of the basin's area drawn under the basin, which
        then turns green and half transparent like Show Basin's mask so the map shows
        through; ``None`` removes it."""
        self._backdrop = picture
        self.update()

    def set_reason(self, reason):
        """Why there is no picture (a technical note for the tooltip), "" for none."""
        tip = i18n.tr("No map")
        self.setToolTip(f"{tip}: {reason}" if reason else tip)
        self.setCursor(Qt.ArrowCursor)

    def set_approximate(self, approximate):
        """True when the picture is the coarse Academy-grid basin, not the real mask."""
        self.setToolTip(i18n.tr(
            "An approximate basin from the outlet (30 arcmin grid; click: Show Basin)"
            if approximate else
            "The basin of the MaskMap with the gauges (click: Show Basin)"))

    def has_data(self):
        return self._img is not None

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.c('border')), 1))
        p.setBrush(QColor(theme.c('surface_bg')))
        p.drawRoundedRect(frame, 10, 10)
        if self._img is None:
            p.setPen(QColor(theme.c('text_gray')))
            p.drawText(frame, Qt.AlignCenter | Qt.TextWordWrap, i18n.tr("No map"))
            return
        inner = frame.adjusted(8, 8, -8, -8)
        h, w = self._shape
        scale = min(inner.width() / w, inner.height() / h)
        target = QRectF(0, 0, w * scale, h * scale)
        target.moveCenter(inner.center())
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        if self._backdrop is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(target, self._backdrop)
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
            p.setOpacity(0.45)                       # the map shows through the basin
            p.drawImage(target, self._img_green)
        else:
            if self._base is not None:
                p.drawImage(target, self._base)
            p.drawImage(target, self._img)
        p.setOpacity(1.0)
        for fx, fy, inside in self._points:
            colour = QColor("#e74c3c")               # the red gauge pins of Show Basin
            cx = target.left() + fx * target.width()
            cy = target.top() + fy * target.height()
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.setBrush(colour)
            p.drawEllipse(QRectF(cx - 3.5, cy - 3.5, 7, 7))

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or not self.rect().contains(event.position().toPoint()):
            return
        if self._img is not None:
            self.clicked.emit()
        else:
            self._show_details()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction(i18n.tr("Copy details")).triggered.connect(self._copy_details)
        menu.exec(event.globalPos())

    def _copy_details(self):
        QApplication.clipboard().setText(self.toolTip())

    def _show_details(self):
        """The reason there is no picture, as text the user can select and copy."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(i18n.tr("No map"))
        box.setText(self.toolTip())
        box.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        copy = box.addButton(i18n.tr("Copy details"), QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is copy:
            self._copy_details()


class PreviewImageLoader(QThread):
    """Loads the optional terrain picture off the GUI thread."""

    loaded = Signal(object, object)         # key, PNG bytes or None

    def __init__(self, key, extent, layer, parent=None):
        super().__init__(parent)
        self._key, self._extent, self._layer = key, extent, layer

    def run(self):
        from src.gui.widgets.basin_viewer import wms_picture
        self.loaded.emit(self._key, wms_picture(self._extent, layer=self._layer))
