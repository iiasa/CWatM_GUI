"""The readable layout of rendered Markdown (src/gui/utils/doc_style.py): headings get
space around them, paragraphs a taller line, code one shaded box, tables padding - and
the text itself never changes."""

import pytest

MD = """# Title

Intro text.

## Part

A paragraph with `code`.

- one
- two

```
line 1
line 2
```

After.

| a | b |
|---|---|
| 1 | 2 |
"""


@pytest.mark.qt
def test_prettify_spaces_headings_code_and_tables(qapp):
    from PySide6.QtGui import QTextDocument, QTextTable
    from src.gui.utils.doc_style import PARAGRAPH_GAP, prettify
    doc = QTextDocument()
    doc.setMarkdown(MD)
    before = doc.toPlainText()
    prettify(doc)
    assert doc.toPlainText() == before                          # formats only
    blocks, b = {}, doc.begin()
    while b.isValid():
        blocks.setdefault(b.text(), b)
        b = b.next()
    assert blocks["Title"].blockFormat().topMargin() == 0       # the first heading
    assert blocks["Part"].blockFormat().topMargin() >= 20       # room above a heading
    assert blocks["Part"].blockFormat().bottomMargin() >= 8
    assert blocks["Intro text."].blockFormat().bottomMargin() == PARAGRAPH_GAP
    assert blocks["Intro text."].blockFormat().lineHeight() > 100
    one, two = blocks["line 1"].blockFormat(), blocks["line 2"].blockFormat()
    assert one.bottomMargin() == 0 and two.topMargin() == 0      # one box, no stripes
    assert one.background().style() != 0
    tables = [f for f in doc.rootFrame().childFrames() if isinstance(f, QTextTable)]
    assert tables and tables[0].format().cellPadding() == 6
