"""The built-in plugin *Low flow analysis* (src/gui/plugins/low_flow): the statistics, the
figures (plain Plotly dicts), the Word package, and the clicks with a fake api."""

import datetime
import importlib.util
import json
import os
import sys
import zipfile
from xml.etree import ElementTree

import pytest

from src.gui.plugin_api import api as api_module

PLUGINS = os.path.join(os.path.dirname(__file__), os.pardir, "src", "gui", "plugins")
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x01"
       b"\x08\x02\x00\x00\x00")


@pytest.fixture(scope="module")
def m():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location(
        "low_flow_under_test", os.path.join(PLUGINS, "low_flow", "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def series(years=12, start=2001):
    """100 m3/s, in September 10 + a yearly step; the highest flow in April."""
    dates, values = [], []
    d = datetime.date(start, 1, 1)
    while d.year < start + years:
        dates.append(d)
        values.append(10.0 + d.year - start if d.month == 9 else 150.0 if d.month == 4 else 100.0)
        d += datetime.timedelta(days=1)
    return dates, values


def csv_lines(dates, *columns):
    n = len(columns)
    return ["Timeseries,settingsfile: x.ini", "xloc" + ",16.9" * n, "yloc" + ",48.1" * n,
            "Date," + ",".join(f"G{k + 1}" for k in range(n))] + [
        f"{d:%d/%m/%Y}," + ",".join(str(c[i]) for c in columns) for i, d in enumerate(dates)]


def test_low_flow_years_and_annual_minima(m):
    s = m.analyse(*series())
    assert s["start_month"] == 4                       # the year starts in the wettest month
    assert [y["label"] for y in s["years"]][:2] == ["2001/02", "2002/03"]
    assert len(s["years"]) == 11                       # Jan-Mar 2001 and Apr-Dec 2012 left out
    assert [y["min"][7] for y in s["years"]][:3] == [10.0, 11.0, 12.0]
    assert all(y["date"].month == 9 for y in s["years"])
    assert s["mam"][7] == pytest.approx(15.0)
    assert s["trend"]["slope"] == pytest.approx(1.0) and s["trend"]["p"] < 0.01
    assert m.main_months(s) == ["September"]
    winter = {"low_days": [30, 25, 10, 0, 0, 0, 0, 2, 0, 0, 0, 15]}
    assert m.main_months(winter) == ["January", "February"]
    winter["low_days"][11] = 28
    winter["low_days"][2] = 20
    assert m.main_months(winter) == ["December", "January", "February"]


def test_a_gap_is_never_a_low_flow(m):
    dates, values = series()
    keep = [k for k, d in enumerate(dates) if d != datetime.date(2003, 6, 10)]
    s = m.analyse([dates[k] for k in keep], [values[k] for k in keep])
    assert len(s["dates"]) == len(dates) and None in s["values"]
    assert [y["min"][7] for y in s["years"]][:3] == [10.0, 11.0, 12.0]


MINIMA = [41.2, 55.0, 38.7, 62.3, 47.9, 29.8, 51.4, 70.1, 44.4, 36.5, 58.2, 49.0, 33.3, 45.6, 53.7]
SKEWED = [3.1, 0.9, 14.0, 2.2, 1.1, 1.4, 0.8, 6.5, 1.0, 2.9, 1.7, 1.2]


@pytest.mark.parametrize("minima, reference", [       # scipy.stats.pearson3 of the logs
    (MINIMA, {2: 47.0275, 5: 38.2919, 10: 34.2089, 20: 31.0802}),          # skew -0.24
    (SKEWED, {2: 1.6879, 5: 0.9630, 10: 0.7809, 20: 0.6817})])             # skew 1.20
def test_return_periods_against_scipy(m, minima, reference):
    found = m.low_flow_frequency(minima)
    for period, flow in reference.items():
        assert found[period][0] == pytest.approx(flow, rel=0.02)
        assert found[period][1] <= found[period][0] <= found[period][2]
    assert m.low_flow_frequency(minima[:5]) == {}


def test_trend_against_scipy(m):
    values = [v - 1.5 * k for k, v in enumerate(MINIMA)]
    t = m.trend(list(range(2001, 2016)), values)
    assert t["slope"] == pytest.approx(-1.6)                     # scipy.stats.theilslopes
    assert t["p"] == pytest.approx(0.16586, abs=1e-4)            # S = -29, continuity corrected


def test_years_without_flow(m):
    minima = [0.0] * 4 + [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]       # 40 % of the years are dry
    assert m.low_flow_quantile(minima, 5) == 0.0
    assert m.low_flow_quantile(minima, 2) > 0
    assert m.low_flow_quantile([3.0] * 9, 10) == pytest.approx(3.0)
    assert m.analyse(*[list(x) for x in zip(*[(datetime.date(2001, 1, k), 0.0)
                                              for k in range(1, 20)])]) is None


def test_droughts_are_pooled_and_small_ones_left_out(m):
    d0 = datetime.date(2001, 1, 1)
    values = [10.0] * 60
    for k in list(range(5, 11)) + list(range(14, 20)) + [40, 41]:
        values[k] = 4.0
    dates = [d0 + datetime.timedelta(days=k) for k in range(60)]
    events = m.drought_events(dates, values, 9.0)
    assert len(events) == 1                            # two pooled over 3 days, the 2-day one out
    assert events[0]["days"] == 15 and events[0]["start"] == dates[5]
    assert events[0]["deficit"] == pytest.approx(12 * 5.0 * 86400)


def test_baseflow_index(m):
    assert m.baseflow_index([5.0] * 100) == pytest.approx(1.0)
    flashy = [5.0 if k % 10 else 100.0 for k in range(200)]
    assert m.baseflow_index(flashy) == pytest.approx(5 / 14.5, rel=0.05)
    assert m.baseflow_index([1.0, 2.0]) is None


class FakeApi:
    def __init__(self, folder, lines, running=False):
        self.folder, self.lines, self.running = folder, lines, running
        self.opened, self.messages, self.figures, self.tables = [], [], [], []

    def get_state(self):
        return {"settings_file": "x.ini", "title": "Test <1> & co", "working_dir": "",
                "run": {"running": self.running}}

    def list_pathout(self, pattern=None, subfolder=None):
        names = ["discharge_daily.csv"] if self.lines else []
        return {"folder": self.folder, "files": [{"name": n, "folder": False} for n in names]}

    def read_output(self, path, max_rows=None, start=0):
        return {"lines": self.lines[start:start + max_rows], "lines_total": len(self.lines)}

    def render_figure(self, figure, width=800, height=400, dpi=192, timeout=90):
        json.dumps(figure, allow_nan=False)            # what is sent to the GUI
        self.figures.append(figure)
        return PNG

    def show_table(self, title, columns, rows):
        assert all(len(r) == len(columns) for r in rows)
        self.tables.append((columns, rows))

    def show_message(self, text, title=None, level=None):
        self.messages.append(text)

    def open_viewer(self, viewer, path=None):
        self.opened.append((viewer, path))

    def log(self, text):
        pass


def test_the_table(m, tmp_path):
    dates, values = series()
    api = FakeApi(str(tmp_path), csv_lines(dates, values, [v / 2 for v in values]))
    m.show_table(api)
    (columns, rows), = api.tables
    assert not api.messages and [r[0] for r in rows] == ["G1", "G2"]
    assert rows[0][columns.index("MAM7")] == "15.0"


def test_the_report(m, tmp_path):
    dates, values = series()
    dry = [0.0 if d.month == 9 else v for d, v in zip(dates, values)]
    api = FakeApi(str(tmp_path), csv_lines(dates, values, dry))
    m.write_report(api)
    assert not api.messages and api.opened == [("document", "low_flow_report.docx")]
    with zipfile.ZipFile(tmp_path / "low_flow_report.docx") as z:
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                ElementTree.fromstring(z.read(name))
        body = z.read("word/document.xml").decode("utf-8")
        assert "low flow analysis" in z.read("word/footer1.xml").decode("utf-8")
    assert "Test &lt;1&gt; &amp; co" in body and "7Q10" in body
    assert "The river is dry on" in body
    assert len(api.figures) == 3 + 3


def test_a_short_series_still_gives_a_report(m, tmp_path):
    dates, values = series(years=1)
    api = FakeApi(str(tmp_path), csv_lines(dates, values))
    m.write_report(api)
    assert not api.messages and api.opened


def test_what_cannot_be_analysed_is_explained(m, tmp_path):
    dates, values = series()
    cases = [(FakeApi(str(tmp_path), []), "OUT_TSS_Daily"),
             (FakeApi(str(tmp_path), csv_lines(dates[::30], values[::30])), "no daily values"),
             (FakeApi(str(tmp_path), csv_lines(dates, values), running=True), "running")]
    for api, text in cases:
        m.show_table(api)
        assert text in api.messages[0] and not api.tables
