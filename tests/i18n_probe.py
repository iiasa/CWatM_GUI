"""Helper for the translation-coverage tests: which visible texts of a window have no
translation in the table."""

import re

from src.gui.utils import i18n

# words that read the same in every language (names, product words)
_SAME = {"Shop", "CWatM", "Academy", "Accelerator", "Glacier OGGM", "MoleFlow",
         "pySnowClim", "Field Test"}


def visible_texts(widget):
    """Every text the translation filter reaches in ``widget``: labels, buttons, check
    boxes, placeholders, the window title, and the tooltips of buttons."""
    from PySide6.QtWidgets import (QAbstractButton, QLabel, QLineEdit, QPlainTextEdit,
                                   QTextEdit)
    texts = set()
    for w in [widget] + widget.findChildren(object):
        if isinstance(w, QAbstractButton):
            texts.add(w.text().replace("&", ""))
            texts.add(w.toolTip())
        elif isinstance(w, QLabel):
            texts.add(w.text())
        elif isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit)):
            texts.add(w.placeholderText())
    texts.add(widget.windowTitle())
    return {t.strip() for t in texts if t and t.strip()}


def untranslated(widget, code="de"):
    """The static English texts of ``widget`` that the table does not translate. Texts
    holding data (digits, e-mail addresses, rich text) and one-word names are skipped."""
    catalog = i18n.load_catalog(code)
    missing = []
    for text in sorted(visible_texts(widget)):
        if re.search(r"\d|@|<[a-z]", text) or text in _SAME or len(text) < 3:
            continue
        if not re.search(r"[A-Za-z]{3}", text):
            continue
        if not catalog.knows(text):
            missing.append(text)
    return missing
