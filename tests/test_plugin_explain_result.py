"""The built-in plugin *Explain the result* (src/gui/plugins/explain_result): the numeric
summary of station and basin tables, and the click with a fake api (no real Claude call)."""

import importlib.util
import os
import sys

from src.gui.plugin_api import api as api_module

FOLDER = os.path.join(os.path.dirname(__file__), os.pardir, "src", "gui", "plugins",
                      "explain_result")


def plugin_module():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location("explain_result_under_test",
                                                  os.path.join(FOLDER, "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def days(start_year=2001, years=2):
    import datetime
    d, end = datetime.date(start_year, 1, 1), datetime.date(start_year + years, 1, 1)
    while d < end:
        yield d
        d += datetime.timedelta(days=1)


def station_csv():
    rows = [f"{d:%d/%m/%Y},{(1.0 if d.month == 8 else 10.0) + (d.year - 2001):.4f}"
            for d in days()]
    return ["Timeseries,settingsfile: x.ini", "xloc,16.9750", "yloc,48.1916",
            "Date,G1"] + rows


AREA = 1e9                                    # 1000 km2: 1 mm = 1e6 m3


def basin_csv():
    cols = ["precipitation_sn_areasum_m3", "totalET_areasum_m3", "runoff_areasum_m3",
            "act_irrWithdrawal_areasum_m3", "act_nonIrrWithdrawal_areasum_m3",
            "sum_soil_areasum_m3", "discharge_m3s-1", "cellArea_sum_m3"]
    rows = []
    for d in days():
        irr = 2e6 if d.month == 8 else 0.0   # 2 mm a day in August only
        rows.append(f"{d:%d/%m/%Y},3e6,1e6,5e5,{irr},0,4e8,10,{AREA}")
    n = len(cols)
    return (["Timeseries,settingsfile: x.ini", "xloc," + ",".join(["16.9750"] * n),
             "yloc," + ",".join(["48.1916"] * n), "Date," + ",".join(cols) + ","] + rows)


def test_parse_options():
    m = plugin_module()
    on, off = m.parse_options("[OPTIONS]\nincludeWaterDemand = True  # x\n"
                              "modflow_coupling = False\n# irrigation = True\nPath = x\n")
    assert on == ["includeWaterDemand"] and off == ["modflow_coupling"]


def test_discharge_summary_months_and_years():
    m = plugin_module()
    text = m.discharge_summary(station_csv(), "discharge_daily.csv")
    assert "daily values, 2001-01-01 to 2002-12-31, 730 steps" in text
    assert "Aug 1.5 " in text and "Jul 10.5" in text            # mean over both years
    assert "2001 9.24" in text and "2002 10.2" in text          # (334*10 + 31*1) / 365
    assert "lowest 1 on 2001-08-01" in text


def test_balance_summary_in_mm():
    m = plugin_module()
    text = m.balance_summary(basin_csv(), "WaterBalance_areasum_daily.csv")
    assert "1,000 km2" in text
    line = next(l for l in text.split("\n") if l.startswith("precipitation |"))
    assert line.split(" | ")[1].split()[0] == "93.0"            # 3 mm x 31 days
    assert line.endswith("| 1,095")                             # mm per year
    irr = next(l for l in text.split("\n") if l.startswith("irrigation withdrawal |"))
    assert irr.split(" | ")[1].split()[7] == "62.0" and irr.split(" | ")[1].split()[6] == "0"
    soil = next(l for l in text.split("\n") if l.startswith("soil moisture storage |"))
    assert soil.endswith("| 400.0")                             # a storage: the mean
    assert "Zero during the whole run: domestic+industry+livestock withdrawal" in text
    assert "2001: P 1095, ET 365, runoff 182" in text


def test_pick_basin_table_prefers_a_daily_waterbalance():
    m = plugin_module()
    names = ["WaterCycle_areasum_daily.csv", "WaterBalance_areasum_monthtot.csv",
             "WaterBalance_areasum_daily.csv"]
    assert m.pick_basin_table(names) == "WaterBalance_areasum_daily.csv"
    assert m.pick_basin_table(["WaterCycle_areasum_monthtot.csv"]) == \
        "WaterCycle_areasum_monthtot.csv"
    assert m.pick_basin_table(["discharge_daily.csv"]) is None


class FakeApi:
    def __init__(self, folder, files):
        self.folder, self.files = folder, files
        self.texts, self.messages, self.logs = [], [], []

    def list_pathout(self, pattern=None, subfolder=None):
        import fnmatch
        return {"folder": self.folder,
                "files": [{"name": n, "folder": False} for n in self.files
                          if not pattern or fnmatch.fnmatch(n, pattern)]}

    def read_output(self, path, max_rows=None, start=None):
        lines = self.files[path]
        start = start or 0
        return {"lines": lines[start:start + max_rows], "lines_total": len(lines),
                "start": start}

    def get_state(self):
        return {"title": "Test run", "working_dir": self.folder, "StepStart": "01/01/2001",
                "StepEnd": "31/12/2002", "SpinUp": "01/01/2001", "MaskMap": "m",
                "Gauges": "16.97 48.19"}

    def get_settings(self, section=None):
        return "[OPTIONS]\nincludeWaterDemand = True\n"

    def show_text(self, title, text, markdown=False):
        self.texts.append(text)

    def show_message(self, text, title=None, level=None):
        self.messages.append(text)

    def log(self, text):
        self.logs.append(text)


def test_click_sends_only_the_summary_and_saves(tmp_path, monkeypatch):
    m = plugin_module()
    seen = {}
    monkeypatch.setattr(m, "find_claude", lambda: "claude")
    monkeypatch.setattr(m, "ask_claude",
                        lambda c, prompt: (seen.update(prompt=prompt), (True, "### In short\nOK"))[1])
    api = FakeApi(str(tmp_path), {"discharge_daily.csv": station_csv(),
                                  "WaterBalance_areasum_daily.csv": basin_csv(),
                                  "notes.csv": ["a,b"]})
    m.explain(api)
    assert "Options switched on: includeWaterDemand" in seen["prompt"]
    assert "DISCHARGE (discharge_daily.csv" in seen["prompt"]
    assert "BASIN WATER BALANCE (WaterBalance_areasum_daily.csv" in seen["prompt"]
    assert "notes.csv" not in seen["prompt"] and "x.ini" not in seen["prompt"]
    doc = api.texts[-1]
    assert "### In short\nOK" in doc and "summary Claude was given" not in doc
    assert "DISCHARGE (" not in doc                             # the numbers are not shown
    assert (tmp_path / "result_explanation.md").read_text(encoding="utf-8") == doc


def test_nothing_to_explain(tmp_path, monkeypatch):
    m = plugin_module()
    monkeypatch.setattr(m, "ask_claude", lambda *a: (_ for _ in ()).throw(AssertionError))
    api = FakeApi(str(tmp_path), {"notes.csv": ["a,b"]})
    m.explain(api)
    assert "no results to explain" in api.messages[-1]
