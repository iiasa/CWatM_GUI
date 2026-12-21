"""The shared command layer (src/gui/components/gui_commands.py) with a plugin caller,
on the real main window - and Claude's wording kept apart from the neutral one."""

import pytest

from src.gui.components.gui_commands import CommandError, GuiCommands, activity_line

SETTINGS = """[FILE_PATHS]
PathRoot = {root}
PathOut = $(FILE_PATHS:PathRoot)/out
[OPTIONS]
includeGlaciers = False   # no data
[TIME-RELATED_CONSTANTS]
StepStart = 1/1/2000
SpinUp = 1/1/2000
StepEnd = 31/12/2000
[MASK_OUTLET]
MaskMap = $(FILE_PATHS:PathRoot)/mask.map
Gauges = 16.9 48.2
[OUTPUT]
OUT_Dir = $(FILE_PATHS:PathOut)
"""


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    from qt_dispose import dispose
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QMessageBox
    from src.gui.components import main_window as M
    ini = str(tmp_path / "cwatm_gui.ini")
    monkeypatch.setattr(M, "QSettings", lambda *a, **k: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    for name in ("question", "information", "warning"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.No))
    monkeypatch.chdir(tmp_path)
    w = M.CWatMMainWindow()
    yield w
    _wait_for_mask_builds(qapp, w)
    dispose(qapp, w)


def _wait_for_mask_builds(qapp, w, timeout=180):
    """A loaded file starts the gauge-check mask build in a daemon thread (the first one
    also imports the map stack). Closing the window while it still runs left a thread
    that crashed the NEXT test module (0xC0000005) - so wait for it, as a real call does."""
    import time
    end = time.time() + timeout
    while time.time() < end:
        running = [b for b in getattr(w, "_mask_builders", []) if not b.finished.is_set()]
        if not running:
            break
        qapp.processEvents()
        time.sleep(0.02)
    qapp.processEvents()


@pytest.fixture
def loaded(window, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "discharge_daily.csv").write_text("a\nb\nc\n", encoding="utf-8")
    settings = tmp_path / "run.ini"
    settings.write_text(SETTINGS.format(root=str(tmp_path).replace("\\", "/")),
                        encoding="utf-8")
    window.load_recent_file(str(settings))
    assert window.file_manager.has_file_loaded()
    return window, settings, out


def test_activity_line():
    assert activity_line("Claude", "set_value", {"key": "a", "value": "1"}, True) == \
        "Claude: set_value(key=a, value=1)"
    assert activity_line("Plugin X", "set_value", {"text": "long"}, False) == \
        "Plugin X: set_value()  - refused"


@pytest.mark.qt
def test_no_file_gives_the_neutral_text_to_a_plugin_and_claudes_to_claude(window):
    cmds = GuiCommands(window, "Plugin Demo")
    try:
        with pytest.raises(CommandError) as info:
            cmds.cmd_get_value("StepStart")
        assert str(info.value) == "No settings file is loaded."
    finally:
        cmds.close()
    from src.gui.components.control_commands import ControlCommands
    claude = ControlCommands(window)
    try:
        with pytest.raises(CommandError, match="use load_settings first"):
            claude.handle("get_value", {"key": "StepStart"})
    finally:
        claude.close()


@pytest.mark.qt
def test_a_plugin_edit_names_the_plugin(qapp, loaded):
    window, _settings, _out = loaded
    cmds = GuiCommands(window, "Plugin Demo")
    try:
        res = cmds.cmd_set_value("StepEnd", "31/12/2001")
        assert res["changed"] and not res["saved"]
        assert window.status_bar.currentMessage().startswith("Plugin Demo: StepEnd")
        assert cmds.cmd_get_value("StepEnd")["value"] == "31/12/2001"
    finally:
        cmds.close()


@pytest.mark.qt
def test_a_plugin_run_never_saves_on_its_own(qapp, loaded):
    window, settings, _out = loaded
    before = settings.read_text(encoding="utf-8")
    cmds = GuiCommands(window, "Plugin Demo")
    try:
        cmds.cmd_set_value("StepEnd", "31/12/2001")
        with pytest.raises(CommandError) as info:
            cmds.cmd_run_cwatm(save_first=False)
        assert "unsaved changes" in str(info.value) and "save_first" not in str(info.value)
        assert settings.read_text(encoding="utf-8") == before       # nothing written
        assert not window.cwatm_running
    finally:
        cmds.close()


@pytest.mark.qt
def test_read_output_stays_inside_pathout(qapp, loaded, tmp_path):
    window, _settings, out = loaded
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    cmds = GuiCommands(window, "Plugin Demo")
    try:
        res = cmds.cmd_read_output("discharge_daily.csv", max_rows=2)
        assert res["kind"] == "text" and res["lines"] == ["a", "b"] and res["lines_total"] == 3
        for bad in ("../secret.txt", str(tmp_path / "secret.txt")):
            with pytest.raises(CommandError, match="inside PathOut"):
                cmds.cmd_read_output(bad)
        (out / "x.exe").write_text("", encoding="utf-8")
        with pytest.raises(CommandError, match="Only text and NetCDF"):
            cmds.cmd_read_output("x.exe")
    finally:
        cmds.close()


@pytest.mark.qt
def test_read_output_summarises_a_netcdf(qapp, loaded):
    netCDF4 = pytest.importorskip("netCDF4")
    window, _settings, out = loaded
    path = out / "discharge_daily.nc"
    with netCDF4.Dataset(path, "w") as ds:
        ds.createDimension("time", 3)
        ds.createDimension("lat", 2)
        t = ds.createVariable("time", "f8", ("time",))
        t.units = "days since 2000-01-01"
        t[:] = [0, 1, 2]
        q = ds.createVariable("discharge", "f4", ("time", "lat"))
        q.units = "m3/s"
        q[:] = 1.0
    cmds = GuiCommands(window, "Plugin Demo")
    try:
        res = cmds.cmd_read_output("discharge_daily.nc")
        assert res["kind"] == "netcdf"
        assert res["variables"]["discharge"] == {"dims": ["time", "lat"], "shape": [3, 2],
                                                 "units": "m3/s", "long_name": ""}
        assert res["time_range"][0].startswith("2000-01-01")
        assert res["time_range"][1].startswith("2000-01-03")
    finally:
        cmds.close()
