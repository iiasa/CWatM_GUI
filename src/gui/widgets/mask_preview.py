"""A small picture of the MaskMap (the basin) with the gauges as dots, shown beside the
PathOut / MaskMap / Gauges fields of the main window.

Custom-painted from theme tokens (no WebEngine, nothing heavy imported here); the data
comes from ``basin_viewer.mask_preview_image`` / ``mask_preview_points``. A click asks
the main window to open Show Basin."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSizePolicy, QWidget

from src.gui.utils import i18n, theme


class MaskPreview(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # as tall as the card beside it (the row stretches it): the map gets the room the
        # dates and fields need anyway, so a tall basin is big enough
        self.setMinimumSize(270, 120)          # = what the left side reserves for the map
        self.setMaximumWidth(360)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self._approximate = False
        self._stats = None          # (area_km2, length_km)
        self._days = None
        self._refresh_tip()
        self._img = None            # QImage of the basin, accent coloured
        self._img_green = None      # the same basin in the theme's basin colour (over a map)
        self._img_green_colour = None
        self._mask = None           # bool array of the basin
        self._basin_box = None      # (row0, row1, col0, col1) of the basin in the picture
        self._base = None           # QImage of sea / land / rivers (approximate basin)
        self._backdrop = None       # optional terrain picture
        self._shape = None          # (rows, cols)
        self._points = []           # [(fx, fy, inside)]

    def sizeHint(self):
        return QSize(290, 190)

    def set_stats(self, stats):
        """``(area_km2, length_km)`` of the basin shown, or ``None``: written under the
        picture and in the tooltip."""
        self._stats = stats
        self._refresh_tip()
        self.update()

    @staticmethod
    def _number(value):
        """A number with spaces as thousands separators, no decimals."""
        return f"{value:,.0f}".replace(",", " ")

    def set_days(self, days):
        """Length of the run in days (``None``/0 = unknown): the second line of the strip."""
        self._days = int(days) if days and days > 0 else None
        self.update()

    def _caption(self):
        """``(area text, days text)`` for the strip under the picture; an entry is ``None``
        when it is unknown, the whole result ``None`` when both are."""
        area = None
        if self._stats is not None:
            area = f"{i18n.tr('Area')} {self._number(self._stats[0])} km\u00b2"
        days = i18n.tr(f"Days: {self._days}") if self._days else None
        return None if area is None and days is None else (area, days)

    def _refresh_tip(self):
        if self._stats is None:
            self.setToolTip(
                "An approximate basin from the outlet (30 arcmin grid; click: Show Basin)"
                if self._approximate else
                "The basin of the MaskMap (green) with the gauges (red dots) - click: Show Basin")
            return
        area, length = self._stats
        sign = "~" if self._approximate else ""
        self.setToolTip(
            "Basin area {area} km\u00b2, length {length} km (the longest distance across it). "
            "Green: the basin, red dots: the gauges. Click: Show Basin"
            .format(area=sign + self._number(area), length=sign + self._number(length)))

    def set_data(self, image, points, layers=None):
        """``image`` a 2D bool array (or None to clear), ``points`` [(fx, fy, inside)],
        ``layers`` optional ``{'land', 'river'}`` bool arrays of the same shape: the picture
        then also shows the sea, the land and the big rivers around the basin."""
        self._points = list(points or [])
        self._base = None
        if image is None:
            self._img, self._img_green, self._shape = None, None, None
            self._stats = None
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
            # the basin over a map: coloured per theme at paint time (_basin_overlay)
            self._mask = np.asarray(image, dtype=bool)
            self._basin_box = basin_box(self._mask)
            self._img_green = None
            self._img_green_colour = None
            self.setCursor(Qt.PointingHandCursor)
            self._shape = (h, w)
        self.update()

    # the basin colour over the map and in the legend, per theme
    BASIN_COLOURS = {"normal": "#1f6fd1", "dark": "#7fbfff", "mikhail": "#ff9f1a"}

    @classmethod
    def basin_colour(cls):
        return QColor(cls.BASIN_COLOURS.get(theme.current_theme(), "#1f6fd1"))

    def _basin_overlay(self):
        """The basin as an opaque image in the theme's basin colour (rebuilt when the
        theme - and with it the colour - changes)."""
        colour = self.basin_colour()
        if self._img_green is None or self._img_green_colour != colour.name():
            import numpy as np
            h, w = self._shape
            arr = np.zeros((h, w, 4), dtype=np.uint8)
            arr[self._mask] = (colour.blue(), colour.green(), colour.red(), 255)   # BGRA
            self._img_green = QImage(arr.tobytes(), w, h, 4 * w,
                                     QImage.Format_ARGB32).copy()
            self._img_green_colour = colour.name()
        return self._img_green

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
        self._approximate = bool(approximate)
        self._refresh_tip()
        self.update()                          # the caption shows a ~ for an approximate basin

    def has_data(self):
        return self._img is not None

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # the one rounded frame of the date / field block: around the map and its Area / Days
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.c('border')), 1))
        p.setBrush(QColor(theme.c('surface_bg')))
        p.drawRoundedRect(frame, 14, 14)
        if self._img is None:
            p.setPen(QColor(theme.c('text_gray')))
            caption = self._caption()
            if caption is not None:
                p.drawText(frame.adjusted(0, 0, 0, -34), Qt.AlignCenter | Qt.TextWordWrap,
                           i18n.tr("No map"))
                self._paint_caption(p, frame, 34.0, caption, legend=False)
            else:
                p.drawText(frame, Qt.AlignCenter | Qt.TextWordWrap, i18n.tr("No map"))
            return
        inner = frame.adjusted(8, 8, -8, -8)
        caption = self._caption()
        strip = 0.0
        if caption is not None:
            strip = 34.0
            inner = inner.adjusted(0, 0, 0, -strip)
        target = picture_rect(self._shape, self._basin_box, inner)
        p.setClipRect(inner)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        if self._backdrop is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(target, self._backdrop)
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
            p.setOpacity(0.45)                       # the map shows through the basin
            p.drawImage(target, self._basin_overlay())
        else:
            if self._base is not None:
                p.drawImage(target, self._base)
            p.drawImage(target, self._img)
        p.setOpacity(1.0)
        p.setClipping(False)
        for fx, fy, inside in self._points:
            colour = QColor("#e74c3c")               # the red gauge pins of Show Basin
            cx = target.left() + fx * target.width()
            cy = target.top() + fy * target.height()
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.setBrush(colour)
            p.drawEllipse(QRectF(cx - 4, cy - 4, 8, 8))
        if caption is not None:
            self._paint_caption(p, frame, strip, caption)

    def _paint_caption(self, p, frame, strip, caption, legend=True):
        """Area and days under the picture, with the legend dots (basin / gauge)."""
        p.setOpacity(1.0)
        font = QFont(self.font())
        font.setPixelSize(12)
        p.setFont(font)
        top = frame.bottom() - strip - 2
        p.setPen(QPen(QColor(theme.c('border')), 1))
        p.drawLine(int(frame.left() + 10), int(top), int(frame.right() - 10), int(top))
        p.setPen(QColor(theme.c('text')))
        left = frame.left() + 12
        row = 3
        for line in caption:
            if line is None:
                continue
            p.drawText(QRectF(left, top + row, frame.width() - 24, 15),
                       Qt.AlignLeft | Qt.AlignVCenter, line)
            row += 14
        if not legend:
            return
        # legend: square in the basin colour = basin, red dot = gauge
        p.setPen(Qt.NoPen)
        p.setBrush(self.basin_colour())
        p.drawRect(QRectF(frame.right() - 40, top + 8, 9, 9))
        p.setBrush(QColor("#e74c3c"))
        p.drawEllipse(QRectF(frame.right() - 24, top + 8, 9, 9))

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


def basin_box(mask):
    """``(row0, row1, col0, col1)`` (end exclusive) of the True cells of a 2D bool array,
    or ``None`` when there is none."""
    import numpy as np
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0 or cols.size == 0:
        return None
    return int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1


def picture_rect(shape, box, area):
    """Where the picture (``shape`` = rows, cols) is drawn in ``area`` (a QRectF, the
    picture is clipped to it): as large as possible so the area is filled, but **never so
    large that a part of the basin** (``box``, see ``basin_box``) **is cut off**; centred
    on the basin, and moved so no blank strip is left at an edge where the picture
    reaches past the area."""
    h, w = shape
    fit = min(area.width() / w, area.height() / h)           # the whole picture fits
    fill = max(area.width() / w, area.height() / h)          # the area is covered
    scale = fill
    if box is not None:
        r0, r1, c0, c1 = box
        scale = min(fill, area.width() / max(c1 - c0, 1), area.height() / max(r1 - r0, 1))
        cx, cy = (c0 + c1) / 2.0, (r0 + r1) / 2.0
    else:
        cx, cy = w / 2.0, h / 2.0
    scale = max(scale, fit)
    pw, ph = w * scale, h * scale

    def place(start, size, extent, centre):
        if size <= extent:                                   # smaller: centred
            return start + (extent - size) / 2.0
        pos = start + extent / 2.0 - centre * scale          # basin in the middle ...
        return min(start, max(pos, start + extent - size))  # ... without a blank edge
    return QRectF(place(area.left(), pw, area.width(), cx),
                  place(area.top(), ph, area.height(), cy), pw, ph)


def darken_terrain(image):
    """The "Terrain dark" look for a picture: colours inverted and the hue turned back (CSS
    ``invert(1) hue-rotate(180deg) brightness(.9)``, the filter Show Basin puts on the Terrain
    layer), so the bright sea and low land go dark and the relief keeps its colours."""
    import numpy as np
    img = image.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    raw = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(h, img.bytesPerLine() // 4, 4)
    arr = raw[:, :w].astype(np.float32) / 255.0
    rgb = 1.0 - arr[..., :3]
    hue180 = np.array([[-0.574, 1.43, 0.144],
                       [0.426, 0.430, 0.144],
                       [0.426, 1.43, -0.856]], dtype=np.float32)       # CSS hue-rotate(180deg)
    arr[..., :3] = np.clip(rgb @ hue180.T, 0.0, 1.0) * 0.9
    data = np.ascontiguousarray((arr * 255.0 + 0.5).astype(np.uint8))
    return QImage(data.tobytes(), w, h, 4 * w, QImage.Format_RGBA8888).copy()


class PreviewImageLoader(QThread):
    """Loads the optional terrain picture off the GUI thread."""

    loaded = Signal(object, object)         # key, PNG bytes or None

    def __init__(self, key, extent, layer, parent=None):
        super().__init__(parent)
        self._key, self._extent, self._layer = key, extent, layer

    def run(self):
        from src.gui.widgets.basin_viewer import wms_picture
        self.loaded.emit(self._key, wms_picture(self._extent, layer=self._layer))
