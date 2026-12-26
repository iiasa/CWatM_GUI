"""Annual bars: every shown component is told apart. Check Data: asks before it
overwrites the results of an earlier run in PathOut."""
import pytest

pytestmark = pytest.mark.qt


def test_bar_styles_are_different_for_any_choice():
    from src.gui.widgets.analysis_annual_bars import (BAR_COLORS, PANELS, bar_styles)
    names = [p[0] for p in PANELS]
    assert [bar_styles(["Surface Runoff", "Interflow", "Baseflow"])[n]
            for n in ("Surface Runoff", "Interflow", "Baseflow")] == \
        [(c, "") for c in BAR_COLORS[:3]]
    for n in range(1, len(names) - 2):
        assert len({c for c, _ in bar_styles(names[n:n + 6]).values()}) == \
            len(names[n:n + 6])                      # up to six: plain colours only
    for n in range(1, len(BAR_COLORS) * 8 + 1):
        styles = bar_styles(names[:n])
        assert len(set(styles.values())) == len(names[:n])
    assert set(bar_styles(names)) == set(names)      # all ticked: no crash


@pytest.fixture
def ask(qapp, tmp_path, monkeypatch):
    from src.gui.widgets import check_data_window as cdw
    asked = []

    def run(files, answer, pathout="out"):
        out = tmp_path / "out"
        out.mkdir(exist_ok=True)
        for name in files:
            (out / name).write_text("x")
        ini = tmp_path / "s.ini"
        ini.write_text(f"[FILE_PATHS]\nPathOut = {tmp_path / pathout}\n")
        monkeypatch.setattr(cdw.QMessageBox, "warning",
                            lambda *a: asked.append(a) or answer)
        return cdw.CheckDataWindow._confirm_overwrite(None, str(ini)), asked
    return run


def test_check_asks_when_pathout_holds_results(ask):
    from PySide6.QtWidgets import QMessageBox
    ok, asked = ask(["discharge_daily.nc"], QMessageBox.Cancel)
    assert ok is False and len(asked) == 1 and "out" in asked[0][2]
    assert asked[0][4] == QMessageBox.Cancel          # Enter must not overwrite
    assert ask([], QMessageBox.Yes)[0] is True


def test_check_does_not_ask_when_nothing_can_be_lost(ask):
    assert ask(["check_cwatm1.csv"], None) == (True, [])
    assert ask([], None, pathout="not_there") == (True, [])


def test_the_question_is_translated(ask):
    import csv
    import os
    import re
    from PySide6.QtWidgets import QMessageBox
    text = ask(["dis.nc"], QMessageBox.Cancel)[1][0][2]
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "translations", "ui_strings_languages.csv")
    with open(path, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.reader(f) if "{path}" in r[1] and re.fullmatch(
            re.escape(r[1].replace("\r\n", "\n")).replace(r"\{path\}", ".+"), text)]
    assert len(rows) == 1 and all("{path}" in t for t in rows[0][1:])
