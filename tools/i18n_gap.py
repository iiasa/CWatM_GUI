"""Which user-visible English texts of the GUI are not in the translation table.

    python tools/i18n_gap.py                  # list the gaps by file
    python tools/i18n_gap.py --write-baseline # accept the current gaps (shrinks only)

Walks ``src/`` with ``ast`` and collects the string literals handed to the calls that put
text on screen (``QLabel(...)``, ``setToolTip``, ``QMessageBox.warning`` ...). It is a
heuristic - a text built from several pieces at run time is not seen - but it is what the
test ``tests/test_i18n_backlog.py`` uses to stop **new** untranslated texts: every English
text found must be a row of ``translations/ui_strings_languages.csv`` (a ``{name}`` template
row for an f-string) or be on the shrinking backlog ``translations/untranslated_baseline.txt``.
No dependencies beyond the standard library.
"""

import ast
import csv
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE = os.path.join(ROOT, "translations", "ui_strings_languages.csv")
BASELINE = os.path.join(ROOT, "translations", "untranslated_baseline.txt")

CALLS = {
    "QLabel", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "QAction", "QToolButton",
    "QMenu", "addAction", "addMenu", "setText", "setToolTip", "setWindowTitle",
    "setPlaceholderText", "setTitle", "setStatusTip", "setWhatsThis", "addItem", "addItems",
    "setHorizontalHeaderLabels", "setVerticalHeaderLabels", "setHeaderLabels", "showMessage",
    "information", "warning", "critical", "question", "about", "getText", "setInformativeText",
    "setLabelText", "addTab", "setTabText", "setItemText", "setFormat", "_note", "_check",
    "_button",
}


LOGGERS = {"log", "logger", "logging", "_log"}
MSGBOX = {"information", "warning", "critical", "question", "about", "getText"}


def _text(node):
    """The string a literal / f-string / ``"a" + "b"`` argument evaluates to; a value that
    is only known at run time becomes ``{}``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _text(node.left), _text(node.right)
        if a is not None and b is not None:
            return a + b
    return None


def _looks_like_ui_text(t):
    if t.lstrip().startswith("<a "):          # a link wrapper whose words go through i18n.tr()
        return False
    if not re.search(r"[A-Za-z]{3}", t):
        return False
    if " " in t.strip():
        return True
    return t[:1].isupper() and len(t) > 2 and t.isascii() and "_" not in t


def found_texts():
    """{text: first file it appears in} for every candidate text under ``src/``."""
    found = {}
    for base, _dirs, files in os.walk(os.path.join(ROOT, "src")):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            with open(path, encoding="utf-8") as fh:
                try:
                    tree = ast.parse(fh.read())
                except SyntaxError:
                    continue
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                called = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
                if called not in CALLS:
                    continue
                if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) \
                        and fn.value.id in LOGGERS:
                    continue                      # log.warning(...) is not on screen
                args = node.args[:4]
                if called in MSGBOX:
                    # QMessageBox.warning(parent, title, text): the parent is not a string;
                    # log.warning("text", ...) starts with one and is not on screen
                    if not node.args or _text(node.args[0]) is not None:
                        continue
                    args = node.args[1:4]
                for arg in args:
                    t = _text(arg)
                    if t and _looks_like_ui_text(t):
                        found.setdefault(t, rel)
    return found


def table_keys():
    with open(TABLE, encoding="utf-8-sig", newline="") as fh:
        # a checkout with CRLF line endings (git autocrlf on Windows) leaves "\r\n" inside the
        # multi-line fields; the loader in src/gui/utils/i18n.py normalises it, so does this
        return {row["English"].replace("\r\n", "\n") for row in csv.DictReader(fh)}


def template_matches(text, keys):
    """True when ``text`` (with ``{}`` holes) is covered by a ``{name}`` template row."""
    shape = re.sub(r"\{[^}]*\}", "{}", text)
    templates = [k for k in keys if "{" in k]
    if any(re.sub(r"\{[^}]*\}", "{}", k) == shape for k in templates):
        return True
    # a literal text ("Points: 0") that a template row ("Points: {points}") fills in at run time
    for k in templates:
        rx = "".join("(.+?)" if part.startswith("{") else re.escape(part)
                     for part in re.split(r"(\{[^}]*\})", k) if part)
        if re.fullmatch(rx, text, re.S):
            return True
    return False


# product names, settings-file key names and the like: the same in every language
NO_TRANSLATION = {"CWatM GUI", "CWatM Version", "CWatM Academy", "IIASA", "PathOut:", "MaskMap:",
                  "Gauges:", "CWatM - Community Water Model", "Community Water Model by IIASA"}


def gaps():
    keys = table_keys() | NO_TRANSLATION
    return {t: f for t, f in found_texts().items()
            if t not in keys and not (t.endswith(":") and t[:-1] in keys)
            and not template_matches(t, keys)}


def read_baseline():
    if not os.path.exists(BASELINE):
        return set()
    with open(BASELINE, encoding="utf-8") as fh:
        return {line.rstrip("\n").replace("\\n", "\n") for line in fh if line.strip()}


def write_baseline(texts):
    with open(BASELINE, "w", encoding="utf-8", newline="\n") as fh:
        for t in sorted(texts):
            fh.write(t.replace("\n", "\\n") + "\n")


def main(argv):
    missing = gaps()
    if "--write-baseline" in argv:
        old = read_baseline()
        if old:                          # a baseline only ever shrinks
            missing = {t: f for t, f in missing.items() if t in old}
        write_baseline(missing)
        print(f"baseline: {len(missing)} texts")
        return 0
    by_file = {}
    for t, f in missing.items():
        by_file.setdefault(f, []).append(t)
    for f in sorted(by_file, key=lambda k: -len(by_file[k])):
        print(f"{len(by_file[f]):4d}  {f}")
        if "-v" in argv:
            for t in sorted(by_file[f]):
                print("        ", t.replace("\n", "\\n")[:110])
    print(f"{len(missing)} untranslated texts ({len(read_baseline())} on the baseline)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
