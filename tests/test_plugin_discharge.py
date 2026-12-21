"""The built-in plugin *Discharge at a station* (src/gui/plugins/discharge_stations) -
plan_plugins.md, step 8: its parsing alone, then the plugin running in the real GUI."""

import importlib.util
import json
import os
import sys

import pytest

from src.gui.plugin_api import api as api_module
from src.gui.plugin_api import protocol as P
from test_gui_commands import _wait_for_mask_builds, loaded, window  # noqa: F401
from test_plugin_host import host, pump, start  # noqa: F401

FOLDER = os.path.join(os.path.dirname(__file__), os.pardir, "src", "gui", "plugins",
                      "discharge_stations")


def plugin_module():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location("discharge_stations_under_test",
                                                  os.path.join(FOLDER, "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tss(days, stations=("Raabs_Thaya", "Vranov")):
    head = ["Timeseries,extracted from discharge_daily.nc (out)",
            "xloc," + ",".join("15.5083" for _ in stations),
            "yloc," + ",".join("48.8250" for _ in stations),
            "Date," + ",".join(stations)]
    body = [f"{d + 1:02d}/01/2000," + ",".join(f"  {d + 1 + 10 * i:.4f}"
                                               for i in range(len(stations)))
            for d in range(days)]
    return head + body


# --------------------------------------------------------------------------- pure

def test_parse_and_statistics():
    m = plugin_module()
    lines = tss(3) + ["04/01/2000,nan,", ""]
    table = m.parse_tss(lines)
    assert table["stations"] == ["Raabs_Thaya", "Vranov"]
    assert table["dates"] == ["01/01/2000", "02/01/2000", "03/01/2000", "04/01/2000"]
    assert table["values"][0] == [1.0, 2.0, 3.0, None]
    assert table["values"][1] == [11.0, 12.0, 13.0, None]
    raabs, vranov = m.station_stats(table)
    assert (raabs["mean"], raabs["min"], raabs["max"]) == (2.0, 1.0, 3.0)
    assert raabs["first"] == "01/01/2000" and raabs["last"] == "04/01/2000"
    assert vranov["lon"] == "15.5083" and vranov["mean"] == 12.0


def test_what_is_not_a_station_file():
    m = plugin_module()
    assert m.parse_tss(["a", "b", "c"]) is None
    assert m.parse_tss([]) is None
    empty = m.station_stats(m.parse_tss(tss(0)))
    assert empty[0]["mean"] is None and m._num(None) == ""


def test_the_manifest_asks_only_to_read_results():
    with open(os.path.join(FOLDER, "plugin.json"), encoding="utf-8") as handle:
        manifest = P.check_manifest(json.load(handle))
    assert manifest["permissions"] == ["read_outputs"]


# --------------------------------------------------------------------------- in the GUI

@pytest.fixture
def running(qapp, host, loaded):
    window, _settings, out = loaded
    (out / "discharge_daily.csv").write_text("\n".join(tss(2500)) + "\n", encoding="utf-8")
    (out / "discharge_monthavg.csv").write_text("\n".join(tss(2, ("G1",))) + "\n",
                                                encoding="utf-8")
    (out / "other.csv").write_text("not,a,station\n", encoding="utf-8")
    with open(os.path.join(FOLDER, "plugin.json"), encoding="utf-8") as handle:
        manifest = P.check_manifest(json.load(handle))
    session = start(host, manifest, os.path.abspath(FOLDER))
    assert pump(qapp, lambda: len(host.items("discharge_stations")) == 2)
    notes = []
    real = window.append_to_cwatminfo
    window.append_to_cwatminfo = lambda text, is_error=False: (notes.append(text),
                                                               real(text, is_error))
    return window, out, session, notes


@pytest.mark.qt
def test_the_discharge_table(qapp, host, running):
    from PySide6.QtWidgets import QDialog, QTableWidget
    window, out, session, notes = running
    host.click("discharge_stations", "table")
    assert pump(qapp, lambda: window.findChildren(QTableWidget), 30)
    table = window.findChildren(QTableWidget)[0]
    cells = [[table.item(r, c).text() for c in range(table.columnCount())]
             for r in range(table.rowCount())]
    assert [row[:2] for row in cells] == [["discharge_daily.csv", "Raabs_Thaya"],
                                          ["discharge_daily.csv", "Vranov"],
                                          ["discharge_monthavg.csv", "G1"]]
    # 2500 days read over two pages: mean of 1..2500, last date of the last page
    assert cells[0][5] == "2500/01/2000" and cells[0][6] == "1250.500"
    assert cells[0][7] == "1.000" and cells[0][8] == "2500.000"
    assert session.status == "running" and session.errors == 0 and not session.last_error
    for w in window.findChildren(QDialog):
        w.close()


@pytest.mark.qt
def test_open_newest_and_the_summary_after_a_run(qapp, host, running, monkeypatch):
    window, out, session, notes = running
    import src.gui.widgets.analysis_timeseries as T
    opened = []

    class FakeViewer:
        def __init__(self, path, parent):
            opened.append(path)

        def setAttribute(self, *a):
            pass

        def exec(self):
            return 0
    monkeypatch.setattr(T, "TimeseriesWindow", FakeViewer)
    os.utime(out / "discharge_monthavg.csv", (2_000_000_000, 2_000_000_000))
    host.click("discharge_stations", "open")
    assert pump(qapp, lambda: opened, 30)
    assert os.path.basename(opened[0]) == "discharge_monthavg.csv"

    host._on_run_recorded({"success": True, "pathout": str(tmp_other(out))})
    host._on_run_recorded({"success": False, "pathout": str(out)})
    host._on_run_recorded({"success": True, "pathout": str(out)})
    assert pump(qapp, lambda: len([n for n in notes if "mean" in n]) == 3, 30)
    lines = [n for n in notes if "mean" in n]
    assert lines[0].startswith("[Discharge at a station] Raabs_Thaya (discharge_daily.csv)"
                               ": mean 1250.500 m³/s")


def tmp_other(out):
    return out.parent / "another_run"


@pytest.mark.qt
def test_a_plugin_opens_only_results_and_reads_them_page_by_page(qapp, host, loaded,
                                                                 tmp_path):
    from test_plugin_host import click_and_wait, start_capture
    window, _settings, out = loaded
    (out / "long.txt").write_text("\n".join(str(n) for n in range(5)) + "\n",
                                  encoding="utf-8")
    outside = tmp_path / "secret.csv"
    outside.write_text("x\n", encoding="utf-8")
    s = start_capture(host, tmp_path,
                      f'(api.read_output("long.txt", max_rows=2, start=3), '
                      f'api.open_viewer("timeseries", {str(outside)!r}))',
                      permissions=("read_outputs",))
    result = click_and_wait(qapp, host, s)
    assert "result" not in result and "inside PathOut" in result["message"]
    host.stop_plugin("demo")
    assert pump(qapp, lambda: s.status == "stopped")
    s2 = start_capture(host, tmp_path / "b", 'api.read_output("long.txt", max_rows=2, '
                       'start=3)', permissions=("read_outputs",))
    page = click_and_wait(qapp, host, s2)["result"]
    assert page["lines"] == ["3", "4"] and page["start"] == 3 and page["lines_total"] == 5
