"""Pure settings-text helpers (src/gui/utils/settings_text.py) - no Qt."""

import pytest

from src.gui.utils import settings_text as st

TEXT = """[FILE_PATHS]
PathRoot = C:/data
[OPTIONS]
includeGlaciers = False   # no OGGM data yet
  indented = 1
[INITITIAL CONDITIONS]
load_initial = False
initLoad = $(FILE_PATHS:PathRoot)/init.nc

[OUTPUT]
OUT_Dir = out

"""


def test_key_line():
    assert st.key_line("a = 1 # c") == ("a", "1 # c")
    assert st.key_line("# a = 1") == (None, None)
    assert st.key_line("[OPTIONS]") == (None, None)
    assert st.key_line("no equals") == (None, None)


def test_find_key_is_case_insensitive_and_per_section():
    lines = TEXT.split("\n")
    assert st.find_key(lines, "INCLUDEGLACIERS") == [3]
    assert st.find_key(lines, "load_initial", "OPTIONS") == []
    assert st.find_key(lines, "load_initial", "inititial conditions") == [6]


def test_section_range_and_section_of():
    lines = TEXT.split("\n")
    first, end = st.section_range(lines, "OPTIONS")
    assert lines[first - 1] == "[OPTIONS]" and lines[end] == "[INITITIAL CONDITIONS]"
    assert st.section_range(lines, "NOPE") is None
    assert st.section_of(lines, 7) == "INITITIAL CONDITIONS"
    assert st.section_of(["a = 1"], 0) == ""


def test_strip_comment():
    assert st.strip_comment("False   # no data") == "False"
    assert st.strip_comment("a;b") == "a;b"                   # ; inside a value stays
    assert st.strip_comment("1 ; note") == "1"


def test_rewrite_keeps_indentation_and_comment():
    assert st.rewrite_value("includeGlaciers = False   # no OGGM data yet",
                            "includeGlaciers", "True") == \
        "includeGlaciers = True   # no OGGM data yet"
    assert st.rewrite_value("  indented = 1", "indented", "2") == "  indented = 2"
    assert st.rewrite_value("a = 1#c", "a", "2") == "a = 2   #c"


def test_set_existing_key():
    text, line = st.set_key_in_text(TEXT, "includeglaciers", "True", "OPTIONS")
    assert line == 4
    assert "includeGlaciers = True   # no OGGM data yet" in text


def test_a_missing_key_goes_to_the_end_of_its_section():
    text, line = st.set_key_in_text(TEXT, "StepInit", "31/12/1999", "INITITIAL CONDITIONS")
    lines = text.split("\n")
    assert lines[line - 1] == "StepInit = 31/12/1999"
    assert lines[line - 2].startswith("initLoad")              # before the blank lines


@pytest.mark.parametrize("key,section", [("Missing", None), ("Missing", "NOSECTION")])
def test_refusals(key, section):
    with pytest.raises(st.SettingsTextError):
        st.set_key_in_text(TEXT, key, "1", section)


def test_a_duplicate_key_needs_the_section():
    doubled = TEXT + "[MORE]\nPathRoot = D:/\n"
    with pytest.raises(st.SettingsTextError, match="appears 2 times"):
        st.set_key_in_text(doubled, "PathRoot", "E:/")
    text, _ = st.set_key_in_text(doubled, "PathRoot", "E:/", "MORE")
    assert "PathRoot = C:/data" in text and "PathRoot = E:/" in text


def test_the_options_window_uses_the_same_rewrite():
    from src.gui.widgets.options_window import OptionsWindow
    line = "includeGlaciers = False   # no data"
    assert OptionsWindow._rewrite_value(line, "includeGlaciers", "True") == \
        st.rewrite_value(line, "includeGlaciers", "True")


def test_settings_text_is_light():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(st))
    mods = {n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)}
    mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert mods <= {"re"}, mods
