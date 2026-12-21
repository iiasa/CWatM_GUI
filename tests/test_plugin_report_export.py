"""The built-in plugin *Report export* (src/gui/plugins/report_export): the statistics, the
figures (plain Plotly dicts), the Word package, and the click with a fake api (no real
drawing - the GUI's plotly.js renderer is tested in test_plugin_host)."""

import datetime
import importlib.util
import io
import json
import os
import sys
import zipfile
from xml.etree import ElementTree

from src.gui.plugin_api import api as api_module

FOLDER = os.path.join(os.path.dirname(__file__), os.pardir, "src", "gui", "plugins",
                      "report_export")
# the smallest PNG header png_size() reads: 2 x 1 pixels
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x01"
       b"\x08\x02\x00\x00\x00")


def plugin_module():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location("report_export_under_test",
                                                  os.path.join(FOLDER, "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def days(start_year=2001, years=2):
    d, end = datetime.date(start_year, 1, 1), datetime.date(start_year + years, 1, 1)
    while d < end:
        yield d
        d += datetime.timedelta(days=1)


def station_csv():
    rows = [f"{d:%d/%m/%Y},{(1.0 if d.month == 8 else 10.0) + (d.year - 2001):.4f},5.0"
            for d in days()]
    return ["Timeseries,settingsfile: x.ini", "xloc,16.9750,17.1", "yloc,48.1916,48.5",
            "Date,G1,G2"] + rows


AREA = 1e9                                    # 1000 km2: 1 mm = 1e6 m3


def balance_csv():
    rows = []
    for d in days():
        rows.append(f"{d:%d/%m/%Y},{AREA},{2e6},{1e6},{0.5e6},{400e6 + d.month * 1e6}")
    head = "Date,cellArea_sum_m3,precipitation_sn_sum,totalET_sum,runoff_areasum,sum_soil"
    return ["WaterBalance", "xloc" + ",16.9" * 5, "yloc" + ",48.1" * 5, head] + rows


def test_station_statistics():
    m = plugin_module()
    table = m.parse_table(station_csv())
    part = m.discharge_part(table, "discharge_daily.csv")
    assert [s["name"] for s in part["stations"]] == ["G1", "G2"]
    assert part["points"] == [("G1", 16.975, 48.1916), ("G2", 17.1, 48.5)]
    s = part["stations"][0]["stats"]
    assert s["step"] == "daily" and s["n"] == 730
    assert s["min"] == 1.0 and s["min_date"].month == 8
    assert s["max"] == 11.0 and s["max_date"].year == 2002
    assert round(s["regime"][7][0], 6) == 1.5                  # August: 1 and 2
    assert [(y, round(v, 3), full) for y, v, full in s["annual"]][0][0] == 2001
    assert all(full for _y, _v, full in s["annual"])
    assert s["duration"][0][1] == 11.0 and s["duration"][-1][1] == 1.0
    assert not s["cold_start"]


def test_balance_in_mm():
    m = plugin_module()
    bal = m.balance_part(m.parse_table(balance_csv()), "WaterBalance_areasum_daily.csv")
    assert bal["area_km2"] == 1000 and bal["full_years"] == [2001, 2002]
    precip = m.term(bal, "Precipitation")
    assert round(precip["year"]) == 730                         # 2 mm a day
    assert round(precip["monthly"][0]) == 62                    # 31 days of January
    soil = m.term(bal, "Soil moisture storage")
    assert soil["kind"] == "store" and round(soil["monthly"][0]) == 401


def test_figures_are_plain_json_plotly_dicts():
    m = plugin_module()
    part = m.discharge_part(m.parse_table(station_csv()), "d.csv")
    bal = m.balance_part(m.parse_table(balance_csv()), "b.csv")
    import numpy as np
    grid = {"mean": np.array([[1.0, 10.0], [np.nan, 100.0]]), "x": np.array([16.0, 16.5]),
            "y": np.array([48.5, 48.0]), "unit": "m3/s", "latlon": True, "steps": 3}
    figures = [m.fig_series(part["dates"], part["stations"][0]),
               m.fig_regime_duration(part["stations"][0]),
               m.fig_balance_years(bal), m.fig_balance_months(bal),
               m.fig_map(grid, [("G1", 16.0, 48.5), ("far", 30.0, 10.0)])]
    for fig in figures:
        json.dumps(fig, allow_nan=False)                         # what render_figure sends
        assert fig["data"] and fig["layout"]["width"] == m.FIG_W
    shown = figures[-1]["data"][-1]
    assert shown["text"] == ["G1"]                               # only the station inside
    assert figures[2]["data"][0]["y"] == [730.0, 730.0]


def test_the_docx_is_a_valid_word_package():
    m = plugin_module()
    report = {"state": {"title": "Morava <test> & co", "settings_file": "x.ini",
                        "StepStart": "01/01/2001", "StepEnd": "31/12/2002",
                        "gui_version": "1.0", "warnings": ["Gauge is not inside"],
                        "unsaved_changes": True},
              "created": datetime.datetime(2026, 12, 21, 10, 0),
              "files": [{"name": "discharge_daily.csv", "folder": False, "size": 2048,
                         "modified": "2026-12-21 10:00"},
                        {"name": "cwatm_report.docx", "folder": False, "size": 9,
                         "modified": "2026-12-21 10:00"}],
              "notes": [], "options": (["includeRouting"], ["includeWaterDemand"]),
              "inputs": [("Precipitation", "PrecipitationMaps", "$(P)/pr_*")],
              "discharge": None, "balance": None, "map": None}
    report["discharge"] = m.discharge_part(m.parse_table(station_csv()), "d.csv")
    report["balance"] = m.balance_part(m.parse_table(balance_csv()), "b.csv")
    drawn = []
    data = m.build_docx(report, lambda fig: drawn.append(fig) or PNG)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        for name in names:
            if name.endswith((".xml", ".rels")):
                ElementTree.fromstring(z.read(name))              # well-formed
        body = z.read("word/document.xml").decode("utf-8")
        rels = z.read("word/_rels/document.xml.rels").decode("utf-8")
    assert {"[Content_Types].xml", "word/document.xml", "word/styles.xml",
            "word/footer1.xml", "docProps/core.xml"} <= names
    n = len(drawn)
    assert n == 2 * 2 + 2                                        # 2 stations + 2 balance
    assert all(f"word/media/image{k}.png" in names for k in range(1, n + 1))
    assert rels.count('Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                      'relationships/image"') == n
    assert "Morava &lt;test&gt; &amp; co" in body                 # escaped
    assert "includeRouting" in body and "Gauge is not inside" in body
    assert "cwatm_report.docx" not in body                       # not listed as a result
    assert "Mean discharge map" not in body                      # no NetCDF: left out


def test_missing_outputs_say_what_to_add():
    m = plugin_module()
    report = {"state": {"settings_file": "x.ini"}, "created": datetime.datetime.now(),
              "files": [], "notes": [], "options": ([], []), "inputs": [],
              "discharge": None, "balance": None, "map": None}
    with zipfile.ZipFile(io.BytesIO(m.build_docx(report, lambda fig: PNG))) as z:
        body = z.read("word/document.xml").decode("utf-8")
    assert "OUT_TSS_Daily = discharge" in body
    assert "OUT_TSS_AreaSum_Daily = WaterBalance" in body


def test_save_takes_the_next_name_when_the_report_is_open(tmp_path, monkeypatch):
    m = plugin_module()
    real_open = open

    def locked(path, mode="r", *a, **k):
        if os.path.basename(path) == "cwatm_report.docx" and "w" in mode:
            raise PermissionError("open in Word")
        return real_open(path, mode, *a, **k)
    monkeypatch.setattr("builtins.open", locked)
    assert m.save_docx(str(tmp_path), b"doc") == "cwatm_report_2.docx"
    assert (tmp_path / "cwatm_report_2.docx").read_bytes() == b"doc"


class FakeApi:
    def __init__(self, folder):
        self.folder = folder
        self.opened, self.messages, self.figures = [], [], []
        self.files = {"discharge_daily.csv": station_csv(),
                      "WaterBalance_areasum_daily.csv": balance_csv()}

    def get_state(self):
        return {"settings_file": "x.ini", "title": "Test", "working_dir": "",
                "StepStart": "01/01/2001", "StepEnd": "31/12/2002", "run": {}}

    def get_settings(self, section=None):
        return "[OPTIONS]\nincludeRouting = True\n"

    def get_value(self, key, section=None):
        raise api_module.PluginError("failed", "no key")

    def list_pathout(self, pattern=None, subfolder=None):
        return {"folder": self.folder,
                "files": [{"name": n, "folder": False, "size": 10, "modified": "-"}
                          for n in self.files]}

    def read_output(self, path, max_rows=None, start=None):
        lines = self.files[path]
        s = start or 0
        return {"lines": lines[s:s + max_rows], "lines_total": len(lines)}

    def render_figure(self, figure, width=800, height=400, dpi=192, timeout=90):
        self.figures.append((width, height, dpi))
        return PNG

    def plugin_running(self, plugin_id):
        return {"running": False}          # Explain the result off: no Claude call

    def log(self, text):
        pass

    def show_message(self, text, title=None, level=None):
        self.messages.append(text)

    def open_viewer(self, viewer, path=None):
        self.opened.append((viewer, path))


def test_the_click_writes_and_opens_the_report(tmp_path):
    m = plugin_module()
    api = FakeApi(str(tmp_path))
    m.write_report(api)
    assert api.messages == []
    assert api.opened == [("document", "cwatm_report.docx")]
    assert zipfile.is_zipfile(tmp_path / "cwatm_report.docx")
    assert len(api.figures) == 6 and all(d == m.DPI for _w, _h, d in api.figures)


def test_a_running_model_is_not_reported(tmp_path):
    m = plugin_module()
    api = FakeApi(str(tmp_path))
    api.get_state = lambda: {"settings_file": "x.ini", "run": {"running": True}}
    m.write_report(api)
    assert "running" in api.messages[0] and not api.opened
