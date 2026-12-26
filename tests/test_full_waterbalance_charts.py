"""Analyse > Full Waterbalance: the sunbursts chosen in the gear window."""
import re

import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QCheckBox, QDialog, QPushButton

from src.gui.widgets import analysis_full_waterbalance as win

pytestmark = [pytest.mark.qt,
              pytest.mark.skipif(not win._FWB_AVAILABLE, reason="plotly stack not available")]

COLUMNS = ["cellArea", "Rain", "Snow", "SnowMelt", "SnowCover", "sum_soil", "sum_interceptStor",
           "sum_actTransTotal", "totalET", "runoff", "avgdischarge", "sum_gwRecharge", "baseflow",
           "storGroundwater"]


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    path = str(tmp_path / "settings.ini")
    monkeypatch.setattr(win, "_settings", lambda: QSettings(path, QSettings.IniFormat))


def _data(extra=()):
    short = COLUMNS + list(extra)
    dates = pd.date_range("2001-01-01", "2001-03-31", freq="D")
    values = {i + 1: np.linspace(1e6, 2e6, len(dates)) * (i + 1) for i in range(len(short))}
    values[1] = np.full(len(dates), 1e9)
    full = pd.DataFrame({0: dates.strftime("%d/%m/%Y"), **values})
    return dict(csv_file="x.csv", short=short, block=len(short), full=full,
                stations=[(1.0, 2.0, 1000.0)], settings_file="")


def _charts(res):
    return {k: ok for _g, charts in res["charts"] for k, _label, ok in charts}


def _groups(res):
    return [k for k, fig, _n in res["figures"] if fig is not None]


def test_keys_are_unique_and_storable():
    keys = [k for _c, rows in win.fwb.CHAPTERS for _r, ks in rows for k in ks]
    assert len(keys) == len(set(keys))
    assert "|" not in "".join(keys)


def test_impossible_sunbursts_are_listed_but_not_possible():
    charts = _charts(win.fwb.compute(_data()))
    assert charts["Total"] and charts["Snow"] and charts["Groundwater"]
    assert not charts["Glacier"] and not charts["Aquifer layer 1"]


def test_every_modflow_layer_of_the_csv_is_listed():
    charts = _charts(win.fwb.compute(_data(["gwlayer1_storage", "gwlayer2_storage"])))
    assert charts["Aquifer layer 1"] and charts["Aquifer layer 2"]


def test_hidden_sunbursts_are_not_drawn():
    data = _data()
    assert {"Total", "Snow and glacier"} <= set(_groups(win.fwb.compute(data)))
    res = win.fwb.compute(data, hidden={"Total", "Snow", "Lakes/reservoirs"})
    names = [k for k, _f, _n in res["figures"]]
    assert "Total" not in names and "Snow and glacier" not in names
    assert _charts(res)["Total"]                 # still offered in the gear window


def test_one_hidden_in_a_row_leaves_the_others():
    data = _data()
    def traces(res):
        return next(len(f.data) for k, f, _n in res["figures"] if k == "Lakes, channels and routing")
    both = traces(win.fwb.compute(data))
    assert traces(win.fwb.compute(data, hidden={"Channels (+small lakes)"})) == both - 1


def _mm(res, circle):
    return res["summary"].loc[circle, ["In mm/yr", "Out mm/yr", "dS mm/yr"]].to_numpy(dtype=float)


def test_half_years_add_up_to_the_total():
    data = _data()
    dates = pd.date_range("2001-01-01", periods=730, freq="D")
    rng = np.random.default_rng(1)
    data["full"] = pd.DataFrame({0: dates.strftime("%d/%m/%Y"), **{
        i + 1: rng.uniform(1e6, 2e6, 730) for i in range(len(COLUMNS))}})
    data["full"][1] = 1e9
    res = win.fwb.compute(data)
    summer, winter = "Summer half-year (Apr - Sep)", "Winter half-year (Oct - Mar)"
    assert _mm(res, summer) + _mm(res, winter) == pytest.approx(_mm(res, "Total"))
    data["stations"] = [(1.0, -2.0, 1000.0)]             # south of the equator
    south = win.fwb.compute(data)
    assert _mm(south, "Summer half-year (Oct - Mar)") == pytest.approx(_mm(res, winter))


def test_a_period_without_summer_has_no_summer_half_year():
    data = _data()                                        # January to March
    charts = _charts(win.fwb.compute(data))
    assert charts["Winter half-year"] and not charts["Summer half-year"]


def test_origin_sector_and_wastewater():
    new = ("Origin of river water", "Withdrawal by sector", "Wastewater")
    assert not any(_charts(win.fwb.compute(_data()))[k] for k in new)
    res = win.fwb.compute(_data(["sum_directRunoff", "sum_interflow", "gridcell_storage",
                                 "act_irrWithdrawal", "act_totalIrrConsumption", "act_domWithdrawal",
                                 "act_domConsumption", "wwtSewerCollection", "wwtOverflowOut",
                                 "wwtInTreatment"]))
    assert all(_charts(res)[k] for k in new)
    assert set(new) <= set(res["summary"].index)
    traces = {t.labels[0]: t for _k, f, _n in res["figures"] if f is not None for t in f.data}
    assert {"Direct runoff", "Interflow", "Baseflow"} <= set(traces["<b>Origin of river water</b>"].labels)
    assert {"Irrigation", "Domestic"} <= set(traces["<b>Withdrawal by sector</b>"].labels)


COVER_COLUMNS = ["sum_actBareSoilEvap", "sum_openWaterEvap", "sum_perc3toGW", "sum_directRunoff",
                 "act_totalIrrConsumption"] + [
    f"{c}_{t}" for c in ("forest", "grassland", "irrPaddy", "irrNonPaddy")
    for t in ("transp", "bareSoilEvap", "openWaterEvap", "perc3toGW", "prefFlow", "directRunoff",
              "inWater", "irrigation", "capRise", "soilStor")]


def _sunburst(res, name):
    trace = next(t for _k, f, _n in res["figures"] if f is not None for t in f.data
                 if t.labels[0] == f"<b>{name}</b>")
    return dict(zip([i.split("/", 1)[-1] for i in trace.ids], trace.values))


def _cover_data():
    """Constant daily fluxes (m3) on 1e9 m2: 1e6 m3 = 1 mm."""
    data = _data(COVER_COLUMNS)
    value = dict.fromkeys(data["short"], 0.)
    value.update(cellArea=1e9, sum_actTransTotal=4e6, sum_actBareSoilEvap=1e6, sum_openWaterEvap=1e6,
                 totalET=6e6, forest_transp=2e6, grassland_bareSoilEvap=1e6, irrPaddy_transp=2e6,
                 irrPaddy_inWater=3e6, irrPaddy_irrigation=1e6, act_totalIrrConsumption=1e6,
                 sum_perc3toGW=1e6, forest_perc3toGW=1e6, sum_directRunoff=3e6, grassland_directRunoff=2e6)
    for i, name in enumerate(data["short"]):
        data["full"][i + 1] = value[name]
    data["full"][data["short"].index("storGroundwater") + 1] = 5e6
    return data


def test_by_land_cover():
    res = win.fwb.compute(_cover_data())
    n = 89                                                # flux days
    et = _sunburst(res, "ET by land cover")
    assert et["Forest"] == pytest.approx(2 * n) and et["Paddy"] == pytest.approx(2 * n)
    assert et["Sealed areas and open water"] == pytest.approx(n)
    assert _sunburst(res, "Recharge by land cover")["Forest"] == pytest.approx(n)
    runoff = _sunburst(res, "Direct runoff by land cover")
    assert runoff["Grassland"] == pytest.approx(2 * n)
    assert runoff["Sealed areas and open water"] == pytest.approx(n)
    errors = res["summary"]["error mm/yr"].astype(float)
    for name in ("ET by land cover", "Recharge by land cover", "Direct runoff by land cover"):
        assert abs(errors[name]) < 1e-6


def _set(data, **values):
    for name, v in values.items():
        data["full"][data["short"].index(name) + 1] = v


def test_green_and_blue_water_split_the_precipitation():
    """IWMI: precipitation = green (back to the air) + blue (rivers, lakes, aquifers)."""
    data, n = _cover_data(), 89
    # rain 8 + irrigation 1 = ET 6 + direct runoff 3 mm/day; a quarter of the paddy water is irrigation
    _set(data, Rain=8e6, runoff=3e6, irrPaddy_directRunoff=2e6, grassland_directRunoff=1e6, storGroundwater=0.)
    res = win.fwb.compute(data)
    gb = _sunburst(res, "Green and blue water")
    assert gb["Green water"] == pytest.approx(5.5 * n)           # without 1/4 of the paddy's 2 mm
    assert gb["Blue water"] == pytest.approx(2.5 * n)
    assert gb["Green water"] + gb["Blue water"] == pytest.approx(8 * n)
    assert abs(res["summary"].loc["Green and blue water", "error mm/yr"]) < 1e-6


def test_evaporated_groundwater_is_not_green_water():
    data = _data(["sum_actBareSoilEvap", "capillarUsed", "Pumping_daily", "modflow_buffer"])
    data["full"].loc[:, 2:] = 0.
    # rain 5 + capillary rise 2 = transpiration 6 + runoff 1 mm/day
    _set(data, Rain=5e6, capillarUsed=2e6, sum_actTransTotal=6e6, totalET=6e6, runoff=1e6)
    gb = _sunburst(win.fwb.compute(data), "Green and blue water")
    assert gb["Green water"] == pytest.approx(4 * 89) and gb["Blue water"] == pytest.approx(89)


def test_irrigation_without_land_covers_gives_no_green_and_blue_water():
    assert _charts(win.fwb.compute(_data()))["Green and blue water"]
    assert not _charts(win.fwb.compute(_data(["act_totalIrrConsumption"])))["Green and blue water"]


def test_stored_water_is_the_mean_not_a_sum():
    stored = _sunburst(win.fwb.compute(_cover_data()), "Where the water is stored")
    assert stored["Groundwater"] == pytest.approx(5.)


def test_default_off_and_an_older_stored_choice():
    off = set(win.fwb.DEFAULT_OFF)
    keys = {k for _c, rows in win.fwb.CHAPTERS for _r, ks in rows for k in ks}
    assert off and off <= keys and win.hidden_charts() == off
    win._settings().setValue(win.HIDDEN_KEY, "Total")     # stored before there were charts off by default
    assert win.hidden_charts() == off | {"Total"}
    win.set_hidden_charts({"Total"})                      # all of them ticked
    assert win.hidden_charts() == {"Total"}
    win.set_hidden_charts(off)
    assert not win._settings().allKeys()


def test_gear_window_scrolls_on_a_small_screen(qapp, monkeypatch):
    monkeypatch.setattr(win.FullWaterbalanceWindow, "_load_temp_page", lambda *a: None)
    w = win.FullWaterbalanceWindow("x.csv", data=_data())
    seen = []

    def use(dlg):
        dlg.resize(dlg.width(), 300)
        dlg.show()
        qapp.processEvents()
        area = dlg.findChild(win._ChartsArea)
        assert dlg.height() == 300 and area.verticalScrollBar().maximum() > 0
        assert all(b.geometry().bottom() < 300 for b in dlg.findChildren(QPushButton) if b.isVisible())
        seen.append(True)
        dlg.hide()
        return 0

    monkeypatch.setattr(QDialog, "exec", use)
    w.charts_button.click()
    assert seen
    w.deleteLater()


def test_everything_hidden_still_gives_the_table():
    data = _data()
    keys = {k for _c, rows in win.fwb.CHAPTERS for _r, ks in rows for k in ks}
    res = win.fwb.compute(data, hidden=keys)
    assert _groups(res) == [] and len(res["summary"])


def test_gear_window_ticks_and_reset(qapp, monkeypatch):
    monkeypatch.setattr(win.FullWaterbalanceWindow, "_load_temp_page", lambda *a: None)
    w = win.FullWaterbalanceWindow("x.csv", data=_data())
    monkeypatch.setattr(w._rebuild_timer, "start", lambda *a: None)
    seen, off = {}, set(win.fwb.DEFAULT_OFF)

    def button(dlg, text):
        return next(b for b in dlg.findChildren(QPushButton) if b.text() == text)

    def use(dlg):
        boxes = {c.text(): c for c in dlg.findChildren(QCheckBox)}
        assert not boxes["Glacier"].isEnabled() and not boxes["Glacier"].isChecked()
        assert {t for t, c in boxes.items() if c.isEnabled() and not c.isChecked()} <= off
        boxes["Total"].setChecked(False)
        seen["draft"] = win.hidden_charts()
        button(dlg, "Apply").click()
        seen["applied"] = win.hidden_charts()
        button(dlg, "Reset").click()
        seen["ticked"] = boxes["Total"].isChecked()
        seen["reset, window closed"] = win.hidden_charts()
        dlg.reject()
        button(dlg, "Done").click()
        seen["done"] = win.hidden_charts(), dlg.result() == QDialog.Accepted
        return 0

    monkeypatch.setattr(QDialog, "exec", use)
    w.charts_button.click()
    assert seen == {"draft": off, "applied": off | {"Total"}, "ticked": True,
                    "reset, window closed": off | {"Total"}, "done": (off, True)}
    w.deleteLater()


def test_arrow_keys_move_the_handle_used_last(qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QVBoxLayout
    from src.gui.widgets.analysis_watercycle import RangeSlider
    dlg = QDialog()
    box = QVBoxLayout(dlg)
    slider, other = RangeSlider(0, 20, 0, 20), QPushButton("x")
    box.addWidget(slider)
    box.addWidget(other)
    dlg.resize(400, 100)
    dlg.show()
    dlg.activateWindow()
    QTest.qWaitForWindowActive(dlg)
    other.setFocus()                                   # the focus need not be on the slider
    QTest.keyClick(other, Qt.Key_Left)
    assert (slider.low(), slider.high()) == (0, 19)
    QTest.keyClick(other, Qt.Key_Right)
    QTest.keyClick(other, Qt.Key_Right)                # stops at the end
    assert (slider.low(), slider.high()) == (0, 20)
    QTest.mouseClick(slider, Qt.LeftButton, pos=QPoint(int(slider._val_to_x(0)), 17))
    QTest.keyClick(other, Qt.Key_Right)
    assert (slider.low(), slider.high()) == (1, 20)
    slider.hide()
    QTest.keyClick(other, Qt.Key_Right)
    assert slider.low() == 1
    dlg.close()


def test_page_has_the_table_last_and_a_line_below_every_chapter(qapp, monkeypatch):
    pages = []
    monkeypatch.setattr(win.FullWaterbalanceWindow, "_load_temp_page",
                        lambda self, page, prefix: pages.append(page))
    w = win.FullWaterbalanceWindow("x.csv", data=_data())
    body = pages[0].split("</head>")[1]
    table = body.index("<h2>Water balance of all circles")
    assert body.index("<h2>Water cycle of the parts") < table < body.index("<h2>Circles not in")
    assert body.count("<hr") == body[:table].count("<hr") == len(w._result["figures"])
    chapters = [c for c, _rows in win.fwb.CHAPTERS]
    assert re.findall("<h1>(.*?)</h1>", body) == chapters
    assert body.count("<hr class='chapter'>") == len(chapters)
    w.deleteLater()
