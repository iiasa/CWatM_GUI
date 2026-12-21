"""Readable layout for Markdown rendered in a QTextBrowser (Help ▸ … documents and a
plugin's ``show_text``).

``QTextDocument.setMarkdown`` lays a document out tightly: a heading sits right on its
text, paragraphs have single line spacing, tables have no cell padding. ``prettify(doc)``
walks the rendered blocks once and sets

- space **above** a heading (more for higher levels) and a little below it, the heading in
  the theme's accent colour;
- a line height of 135 % and space between paragraphs and list items;
- code blocks on the surface colour with an indent;
- cell padding and a thin border in tables.

Only formats change - the text stays exactly what the Markdown said. Colours are theme
tokens (``theme.c``), so it follows Normal / Dark / Mikhail.
"""

from PySide6.QtGui import (QBrush, QColor, QTextBlockFormat, QTextCharFormat, QTextCursor,
                           QTextFormat, QTextFrameFormat, QTextTable)

# heading level -> (space above, space below, size in pt)
HEADINGS = {1: (26, 12, 20), 2: (24, 10, 16), 3: (18, 8, 13.5), 4: (14, 6, 12),
            5: (12, 4, 11), 6: (12, 4, 11)}
LINE_HEIGHT = 135          # % of the font height
PARAGRAPH_GAP = 9          # px below a paragraph
LIST_GAP = 4               # px below a list item
DOC_MARGIN = 26            # px around the whole document


def _colour(token, fallback):
    try:
        from src.gui.utils import theme
        return QColor(theme.c(token))
    except Exception:          # no theme (a test without the GUI): the fallback
        return QColor(fallback)


CODE_FAMILIES = ["Consolas", "Cascadia Mono", "DejaVu Sans Mono", "Menlo", "monospace"]


def _is_code(block):
    """A line of a fenced or indented code block."""
    if not block.isValid():
        return False
    fmt = block.blockFormat()
    return fmt.hasProperty(QTextFormat.BlockCodeFence) or fmt.nonBreakableLines()


def _code_font(cursor, block):
    """`code` spans and code blocks in a clear monospaced face (Qt's default fixed font
    is a thin Courier) at 92 % of the text around them."""
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid() and frag.charFormat().fontFixedPitch():
            fmt = QTextCharFormat()
            fmt.setFontFamilies(CODE_FAMILIES)
            size = frag.charFormat().fontPointSize()
            if size > 0:
                fmt.setFontPointSize(size * 0.92)
            cursor.setPosition(frag.position())
            cursor.setPosition(frag.position() + frag.length(), QTextCursor.KeepAnchor)
            cursor.mergeCharFormat(fmt)
        it += 1


def prettify(doc, base_pt=None):
    """Re-space ``doc`` (a QTextDocument filled by setMarkdown) in place."""
    accent = _colour("accent", "#0066CC")
    surface = _colour("surface_bg", "#f8f9fa")
    border = _colour("border", "#e1e5e9")
    doc.setDocumentMargin(DOC_MARGIN)
    if base_pt:
        font = doc.defaultFont()
        font.setPointSizeF(base_pt)
        doc.setDefaultFont(font)
    cursor = QTextCursor(doc)
    cursor.beginEditBlock()
    first = True
    block = doc.begin()
    while block.isValid():
        fmt = block.blockFormat()
        level = fmt.headingLevel()
        cursor.setPosition(block.position())
        if level:
            above, below, size = HEADINGS.get(level, HEADINGS[6])
            fmt.setTopMargin(0 if first else above)
            fmt.setBottomMargin(below)
            fmt.setLineHeight(115, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            cursor.setBlockFormat(fmt)
            cursor.setPosition(block.position() + max(0, block.length() - 1),
                               QTextCursor.KeepAnchor)
            char = QTextCharFormat()
            char.setForeground(QBrush(accent))
            char.setFontPointSize(size)
            char.setFontWeight(600)
            cursor.mergeCharFormat(char)
        elif _is_code(block):
            # one shaded box: no gap between its lines, space before and after it
            fmt.setBackground(QBrush(surface))
            fmt.setLeftMargin(max(fmt.leftMargin(), 12))
            fmt.setTopMargin(0 if _is_code(block.previous()) else 6)
            fmt.setBottomMargin(0 if _is_code(block.next()) else 12)
            # single line height: the extra of a proportional height is not painted
            # with the background and would stripe the box
            fmt.setLineHeight(0, QTextBlockFormat.LineHeightTypes.SingleHeight.value)
            cursor.setBlockFormat(fmt)
            cursor.setPosition(block.position() + max(0, block.length() - 1),
                               QTextCursor.KeepAnchor)
            code = QTextCharFormat()
            code.setFontFamilies(CODE_FAMILIES)
            cursor.mergeCharFormat(code)
        else:
            fmt.setLineHeight(LINE_HEIGHT,
                              QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            fmt.setBottomMargin(LIST_GAP if block.textList() is not None else PARAGRAPH_GAP)
            cursor.setBlockFormat(fmt)
        _code_font(cursor, block)
        if block.text().strip():
            first = False
        block = block.next()
    for frame in doc.rootFrame().childFrames():
        if isinstance(frame, QTextTable):
            tf = frame.format()
            tf.setCellPadding(6)
            tf.setCellSpacing(0)
            tf.setBorder(1)
            tf.setBorderBrush(QBrush(border))
            tf.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
            tf.setBorderCollapse(True)
            tf.setTopMargin(6)
            tf.setBottomMargin(12)
            frame.setFormat(tf)
    cursor.endEditBlock()
    return doc
