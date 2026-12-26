"""The built-in plugin *Map animator2*: the 2nd NetCDF (precipitation, metres per day) on
the discharge file's cells and steps, the page and the menu. The river part is the Map
animator's (test_plugin_map_animator.py)."""

import importlib.util
import os
import sys

import numpy as np
import pytest

import test_plugin_map_animator as base
from src.gui.plugin_api import api as api_module
from test_plugin_map_animator import LATS, LONS, FakeApi, river, unpack, write_nc

MAIN = os.path.join(os.path.dirname(base.FOLDER), "map_animator2", "main.py")


def plugin_module():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location("map_animator2_under_test", MAIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def layer_mm(p, frame):
    """mm/day of one frame on the grid, as the page decodes it."""
    layer = p["layer"]
    cell = np.frombuffer(unpack(layer["cell"]).tobytes(), "<u4").reshape(p["ny"], p["nx"])
    values = unpack(layer["values"]).reshape(-1, layer["n"])
    out = np.full(cell.shape, np.nan)
    if layer["step"][frame] >= 0:
        codes = values[layer["step"][frame]].astype(float)
        mm = np.where(codes == 255, np.nan, (codes / 254) ** 2 * layer["max"])
        out[cell > 0] = mm[cell[cell > 0] - 1]
    return out


@pytest.fixture
def dis(tmp_path):
    path = str(tmp_path / "discharge_daily.nc")
    write_nc(path, river(), LATS, LONS)
    return path


def rain_file(tmp_path, data, lats=LATS, lons=LONS, daily=True):
    path = str(tmp_path / "precipitation_sn_daily.nc")
    write_nc(path, data, lats, lons, name="precipitation_sn", daily=daily)
    return path


def test_metres_become_mm_and_100_is_the_top(tmp_path, dis):
    m = plugin_module()
    data = np.zeros((40, 2, 3), np.float32)
    data[5] = [[0.010, 0.100, 0.250], [0.001, 0.0, 0.05]]
    data[6, 0, 0] = np.nan
    p = m.prepare(dis, layer_path=rain_file(tmp_path, data))
    got = layer_mm(p, 5)
    np.testing.assert_allclose(got[0], [10, 100, 100], atol=0.4)
    np.testing.assert_allclose(got[1, :2], [1, 0], atol=0.1)
    assert np.isnan(got[1, 2])                     # outside the basin of the discharge
    assert np.isnan(layer_mm(p, 6)[0, 0])          # no value is not "no rain"
    assert "precipitation_sn_daily.nc" in m.render_html(p)


def test_another_grid_south_first_and_a_shorter_period(tmp_path, dis):
    m = plugin_module()
    # one 1-degree cell row per 2 discharge rows, stored south first
    data = np.zeros((10, 2, 2), np.float32)
    data[3, 1] = [0.02, 0.04]                       # the northern row (50.5) covers the basin
    p = m.prepare(dis, layer_path=rain_file(tmp_path, data, [49.5, 50.5], [10.5, 11.5]))
    np.testing.assert_allclose(layer_mm(p, 3)[0], [20, 20, 40], atol=0.3)
    assert p["layer"]["step"][10:] == [-1] * 30     # the layer has only 10 days


def test_days_are_averaged_for_a_monthly_discharge(tmp_path):
    m = plugin_module()
    dis = str(tmp_path / "discharge_monthavg.nc")
    write_nc(dis, river(3), LATS, LONS, daily=False)
    data = np.zeros((60, 2, 3), np.float32)
    data[:31] = np.arange(31)[:, None, None] / 1000.0          # January: mean 15 mm
    p = m.prepare(dis, layer_path=rain_file(tmp_path, data))
    np.testing.assert_allclose(layer_mm(p, 0)[0], 15, atol=0.3)


def test_blocks_keep_the_page_within_its_budget(tmp_path, dis, monkeypatch):
    m = plugin_module()
    monkeypatch.setattr(m, "LAYER_VALUES", 80)                 # 2 values x 40 steps
    p = m.prepare(dis, layer_path=rain_file(tmp_path, np.full((40, 2, 3), 0.03, np.float32)))
    assert p["layer"]["block"] == 2 and p["layer"]["n"] == 2
    np.testing.assert_allclose(layer_mm(p, 0)[0], 30, atol=0.3)


def test_a_file_that_does_not_fit_is_refused(tmp_path, dis):
    m = plugin_module()
    data = np.zeros((40, 2, 3), np.float32)
    with pytest.raises(ValueError, match="does not cover"):
        m.prepare(dis, layer_path=rain_file(tmp_path, data, LATS - 30, LONS))


def test_without_a_2nd_file_it_is_the_plain_river_map(dis):
    p = plugin_module().prepare(dis)
    assert p["layer"] is None


def choosing(tmp_path, *answers):
    """A fake api whose file dialogs give `answers`; the menu item is clicked."""
    m = plugin_module()
    api = FakeApi(str(tmp_path), [])
    asked, left = [], list(answers)

    def choose_file(title=None, file_filter=None, folder=None):
        asked.append((title, folder))
        return left.pop(0)
    api.choose_file = choose_file
    api.save_address = lambda folder: "http://127.0.0.1:1/key"
    m.start(api)
    assert list(api.items) == ["animate"]
    api.items["animate"][1](api)
    return api, asked


def test_discharge_then_precipitation(tmp_path, dis):
    rain = rain_file(tmp_path, np.full((40, 2, 3), 0.01, np.float32))
    api, asked = choosing(tmp_path, dis, rain)
    page = str(tmp_path / "discharge_daily_animation2.html")
    assert api.opened == [("browser", page)] and not api.messages
    assert asked[1][1] == str(tmp_path)                       # opens where the discharge was
    with open(page, encoding="utf-8") as fh:
        assert '"file":"precipitation_sn_daily.nc"' in fh.read()


def test_skipping_the_precipitation_shows_the_rivers_only(tmp_path, dis):
    api, _ = choosing(tmp_path, dis, "")
    assert len(api.opened) == 1
    with open(api.opened[0][1], encoding="utf-8") as fh:
        assert '"layer":null' in fh.read()


def test_cancelling_the_discharge_does_nothing(tmp_path):
    api, asked = choosing(tmp_path, "")
    assert len(asked) == 1 and not api.opened and not api.messages


def test_title_and_ldd_come_from_the_discharge_file(tmp_path, dis):
    import contextlib
    import netCDF4
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "ldd.nc").write_bytes(b"x")
    m = plugin_module()
    assert m.run_info(dis, contextlib.nullcontext()) == ("", None)
    ds = netCDF4.Dataset(dis, "a")
    ds.title = "My run"
    ds.settingsfile = str(tmp_path / "settings.ini") + ": Thu Dec 24 11:40:10 2026"
    ds.version_settingsfile = ("[FILE_PATHS]\nPathRoot = .\nPathMaps = $(PathRoot)/maps\n"
                               "[TOPOP]\n# Ldd = old.nc\nLdd = $(FILE_PATHS:PathMaps)/ldd.nc\n")
    ds.close()
    assert m.run_info(dis, contextlib.nullcontext()) == \
        ("My run", str(tmp_path / "maps" / "ldd.nc"))


def spells(p):
    layer = p["layer"]
    return unpack(layer["spell"]).reshape(-1, layer["n"])[layer["step"]]


def test_dry_days_in_a_row_are_counted_from_before_the_first_frame(tmp_path, monkeypatch):
    m = plugin_module()
    dis = str(tmp_path / "discharge_daily.nc")
    write_nc(dis, river(40), LATS, LONS)
    data = np.full((40, 2, 3), 0.0004, np.float32)              # 0.4 mm: dry
    data[20, 0, 0] = 0.0006                                     # 0.6 mm ends the spell
    data[30, 0, 1] = np.nan
    rain = rain_file(tmp_path, data)
    s = spells(m.prepare(dis, layer_path=rain))
    assert s[:, 0].tolist() == list(range(1, 21)) + [0] + list(range(1, 20))
    assert s[30, 1] == 0 and s[39, 2] == 40
    monkeypatch.setattr(m, "MAX_FRAMES", 10)                    # every 4th day shown
    assert spells(m.prepare(dis, layer_path=rain))[:, 2].tolist() == list(range(1, 41, 4))


def test_two_monthly_average_files(tmp_path):
    m = plugin_module()
    dis = str(tmp_path / "discharge_monthavg.nc")
    write_nc(dis, river(12), LATS, LONS, daily=False)
    data = np.full((12, 2, 3), 0.0002, np.float32)              # 0.2 mm/day: a dry month
    data[4] = 0.003
    data[6, 0, 0] = np.nan
    p = m.prepare(dis, layer_path=rain_file(tmp_path, data, daily=False))
    assert p["monthly"] and p["layer"]["period"] == "month"
    assert p["layer"]["step"] == list(range(12))
    np.testing.assert_allclose(layer_mm(p, 4)[0], 3, atol=0.1)
    s = spells(p)
    assert s[:, 1].tolist() == [1, 2, 3, 4, 0, 1, 2, 3, 4, 5, 6, 7]
    assert s[5:8, 0].tolist() == [1, 0, 1]                      # no value starts again


def test_a_monthly_layer_under_a_daily_discharge(tmp_path, dis):
    data = np.zeros((3, 2, 3), np.float32)
    data[1] = 0.004                                             # February
    p = plugin_module().prepare(dis, layer_path=rain_file(tmp_path, data, daily=False))
    assert p["layer"]["period"] == "month" and not p["monthly"]
    assert p["layer"]["step"] == [0] * 31 + [1] * 9
    np.testing.assert_allclose(layer_mm(p, 35)[0], 4, atol=0.1)


def test_monthly_totals_are_refused(tmp_path, dis):
    path = str(tmp_path / "precipitation_sn_monthtot.nc")
    write_nc(path, np.zeros((3, 2, 3), np.float32), LATS, LONS, name="rain", daily=False)
    with pytest.raises(ValueError, match="monthavg"):
        plugin_module().prepare(dis, layer_path=path)


def test_the_page_and_the_plugin_agree_on_what_is_dry():
    m = plugin_module()
    with open(os.path.join(os.path.dirname(MAIN), "animator.html"), encoding="utf-8") as fh:
        page = fh.read()
    assert f"RAIN_BOUNDS = MONTHLY ? [{m.DRY_MM}," in page and f": [{m.DRY_MM}, 1, 2, 5" in page
    assert ((m.DRY_CODE - 1) / 254) ** 2 * 100 < m.DRY_MM <= (m.DRY_CODE / 254) ** 2 * 100


def test_the_bars_are_the_basin_mean(tmp_path, dis):
    data = np.zeros((40, 2, 3), np.float32)
    data[4, 0] = 0.010                                  # the 3 northern of 5 basin cells
    data[4, 1, 2] = 0.9                                 # outside the basin: not counted
    data[7] = np.nan
    mean = plugin_module().prepare(dis, layer_path=rain_file(tmp_path, data))["layer"]["mean"]
    n, s = np.cos(np.radians(LATS))
    assert mean[4] == pytest.approx(10 * 3 * n / (3 * n + 2 * s), abs=0.01)
    assert mean[0] == 0 and mean[7] is None and len(mean) == 40


def test_the_page_makes_its_mp4_without_any_library():
    with open(os.path.join(os.path.dirname(MAIN), "animator.html"), encoding="utf-8") as fh:
        page = fh.read()
    assert 'id="mp4"' in page and "new VideoEncoder(" in page
    assert '["prefer-software", "no-preference"]' in page       # hardware: black blocks
    assert "<script src" not in page and "import(" not in page and "http" not in page


def test_the_chart_shows_a_fixed_span_and_scrolls(qapp):
    from PySide6.QtQml import QJSEngine
    with open(os.path.join(os.path.dirname(MAIN), "animator.html"), encoding="utf-8") as fh:
        page = fh.read()
    code = page[page.index("function sparkWindow("):page.index("const CHART_STEPS")]
    engine = QJSEngine()
    assert not engine.evaluate(code).isError()

    def window(t, frames, year=366):
        return engine.evaluate(f"sparkWindow({t}, {frames}, {year})").toVariant()

    assert window(0, 1096) == window(182.5, 1096) == [0, 365]       # the marker runs to the middle
    assert window(500, 1096) == [317.5, 365]                        # and stays there
    assert window(1095, 1096) == [730, 365]                         # the end: no empty space
    assert window(100, 200) == window(0, 200) == [0, 199]           # shorter than the span: all of it
    assert window(20, 48, 12) == [14.5, 11]                         # monthly steps


def test_the_chart_keeps_every_day_when_the_map_is_thinned(tmp_path, dis, monkeypatch):
    m = plugin_module()
    data = np.random.default_rng(3).random((40, 2, 3)).astype(np.float32) * 0.02
    path = rain_file(tmp_path, data)
    full = m.prepare(dis, layer_path=path)
    monkeypatch.setattr(m, "MAX_FRAMES", 10)
    thin = m.prepare(dis, layer_path=path)
    assert thin["stride"] == 4 and thin["n_frames"] == len(thin["layer"]["step"]) == 10
    assert len(thin["outlet_q"]) == len(thin["layer"]["mean"]) == 40
    assert thin["outlet_q"] == full["outlet_q"] and thin["layer"]["mean"] == full["layer"]["mean"]
    np.testing.assert_allclose(layer_mm(thin, 2), layer_mm(full, 8))
