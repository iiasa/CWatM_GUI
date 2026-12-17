"""Line-number gutter for the settings editor.

A slim sibling widget placed left of the SettingsEditor (QPlainTextEdit) that
paints the **file line number** of each visible block - numbers jump across a
folded section, showing how many lines are hidden - plus a ▾ / ▸ fold marker on
section header lines and an orange dot on bookmarked lines. Clicking a header's
row in the gutter toggles that section's fold; clicking any other row toggles a
bookmark on that line.
"""

from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt, QPoint, QSettings
from PySide6.QtGui import QPainter, QColor, QFont, QFontMetrics

from src.gui.utils.gui_log import get_logger
from src.gui.utils import theme
from src.gui.widgets.settings_editor import is_section_header

log = get_logger("line_number_gutter")


class LineNumberGutter(QWidget):
    """Paints block numbers + fold markers next to a SettingsEditor."""

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self._editor = editor
        self._show_numbers = self.numbers_default()
        self.setCursor(Qt.PointingHandCursor)
        self._apply_width()
        # Repaint whenever the editor scrolls, edits, folds or bookmarks change
        editor.verticalScrollBar().valueChanged.connect(lambda *_: self.update())
        editor.textChanged.connect(self._on_text_changed)
        editor.cursorPositionChanged.connect(self.update)
        editor.foldingChanged.connect(self.update)
        editor.bookmarksChanged.connect(self.update)

    # the marker column (bookmark dot + fold arrow) on the left
    MARKER_W = 26

    @staticmethod
    def numbers_default():
        """The persisted "line numbers" choice (``editor/line_numbers``, default shown)."""
        try:
            return QSettings("IIASA", "CWatM_GUI").value("editor/line_numbers", True, type=bool)
        except Exception:
            log.debug("line_numbers setting not read", exc_info=True)
            return True

    def numbers_visible(self):
        return self._show_numbers

    def set_numbers_visible(self, visible):
        """Show or hide the line numbers (the dot / fold-arrow column stays)."""
        self._show_numbers = bool(visible)
        self._apply_width()
        self.update()

    def _apply_width(self):
        """As wide as the marker column plus the digits of the last line number - not more."""
        width = self.MARKER_W
        if self._show_numbers:
            digits = max(3, len(str(max(1, self._editor.blockCount()))))
            fm = QFontMetrics(self._gutter_font())
            width += fm.horizontalAdvance("0") * digits + 8
        if self.width() != width:
            self.setFixedWidth(width)

    def _on_text_changed(self):
        self._apply_width()
        self.update()

    def _top_offset(self):
        """Vertical offset of the editor's viewport (frame + stylesheet padding),
        so the numbers line up with the text."""
        return self._editor.viewport().mapTo(self._editor, QPoint(0, 0)).y()

    def _visible_blocks(self):
        """Yield (block, top_y, height) for the blocks visible in the viewport,
        in this widget's coordinates."""
        editor = self._editor
        top = self._top_offset()
        block = editor.firstVisibleBlock()
        offset = editor.contentOffset()
        height = self.height()
        while block.isValid():
            if not block.isVisible():
                # A folded block has ZERO bounding height, so it never advances y and
                # the "y > height" break below can never fire on it - after Fold All
                # that made every paint (i.e. every keystroke and cursor move) query
                # the layout geometry of every hidden block to the end of the document.
                # Hidden blocks were never yielded anyway, so skip them before paying
                # for blockBoundingGeometry (report §4.1).
                block = block.next()
                continue
            geo = editor.blockBoundingGeometry(block).translated(offset)
            y = geo.top() + top
            if y > height:
                break
            if geo.bottom() + top >= 0:
                yield block, y, geo.height()
            block = block.next()

    def _gutter_font(self):
        """The editor's font, one step smaller - so the numbers follow the editor's
        '+' / '-' font buttons.

        The editor's font comes from a stylesheet in PIXELS (main_window
        ``_editor_style``: ``font-size: <n>px``), so its ``pointSizeF()`` is -1 and
        scaling *that* would have pinned the gutter to a fixed 7 pt for every editor
        size. Shrink whichever size the font actually carries, and cap the pixel
        size: a very large font would otherwise make the gutter wide.
        """
        font = QFont(self._editor.font())
        px = font.pixelSize()
        if px > 0:
            font.setPixelSize(max(8, min(px - 1, 16)))
        else:
            font.setPointSizeF(max(7.0, font.pointSizeF() - 1))
        return font

    def paintEvent(self, event):
        self._apply_width()                       # the editor font may have changed
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), theme.qcolor("gutter_bg"))
            painter.setFont(self._gutter_font())
            for block, y, h in self._visible_blocks():
                text = block.text()
                # Bookmark: filled orange dot at the far left
                if self._editor.is_bookmarked(block):
                    d = 8
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(theme.qcolor("bookmark"))
                    painter.drawEllipse(3, int(y + (h - d) / 2), d, d)
                    painter.setBrush(Qt.NoBrush)
                if is_section_header(text):
                    # Fold marker: ▾ expanded, ▸ folded (hidden lines follow)
                    folded = self._editor.is_folded(text.strip())
                    painter.setPen(theme.qcolor("fold_marker"))
                    painter.drawText(14, int(y), 12, int(h),
                                     Qt.AlignLeft | Qt.AlignTop,
                                     "▸" if folded else "▾")
                if self._show_numbers:
                    painter.setPen(theme.qcolor("gutter_num"))
                    painter.drawText(0, int(y), self.width() - 6, int(h),
                                     Qt.AlignRight | Qt.AlignTop,
                                     str(block.blockNumber() + 1))
            if theme.new_design():
                # the on / off switch of the numbers sits right above the first line
                painter.setPen(theme.qcolor("gutter_num" if self._show_numbers else "fold_marker"))
                painter.drawText(0, 0, self.width() - 6, max(12, self._top_offset()),
                                 Qt.AlignRight | Qt.AlignVCenter, "#")
        except Exception:
            log.debug("gutter paint failed", exc_info=True)
        finally:
            painter.end()

    def _broadcast_numbers(self):
        """Every tab's gutter follows the switch (one setting for all)."""
        try:
            win = self.window()
            for tab in getattr(win, "_tabs", []):
                if tab.gutter is not self:
                    tab.gutter.set_numbers_visible(self._show_numbers)
        except Exception:
            log.debug("line_numbers not broadcast", exc_info=True)

    def mousePressEvent(self, event):
        """Clicking a section header's gutter row toggles its fold; clicking any
        other row (on the line number) toggles a bookmark on that line."""
        try:
            y = event.position().toPoint().y()
            if theme.new_design() and y < self._top_offset():
                self.set_numbers_visible(not self._show_numbers)
                try:
                    QSettings("IIASA", "CWatM_GUI").setValue("editor/line_numbers",
                                                              self._show_numbers)
                except Exception:
                    log.debug("line_numbers not saved", exc_info=True)
                self._broadcast_numbers()
                return
            for block, top, h in self._visible_blocks():
                if top <= y <= top + h:
                    if is_section_header(block.text()):
                        self._editor.toggle_block_section(block)
                    else:
                        self._editor.toggle_bookmark_block(block)
                    break
        except Exception:
            log.debug("gutter click failed", exc_info=True)
        super().mousePressEvent(event)
