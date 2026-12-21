"""The built-in plugin *Map animator* (src/gui/plugins/map_animator): the numbers on a
small synthetic NetCDF, the page, and the menu with a fake api."""

import base64
import importlib.util
import json
import os
import sys
import zlib

import numpy as np
import pytest

from src.gui.plugin_api import api as api_module

FOLDER = os.path.join(os.path.dirname(__file__), os.pardir, "src", "gui", "plugins",
                      "map_animator")


def plugin_module():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location("map_animator_under_test",
                                                  os.path.join(FOLDER, "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_nc(path, data, lats, lons, name="discharge", daily=True):
    import netCDF4
    ds = netCDF4.Dataset(path, "w")
    ds.createDimension("time", data.shape[0])
    ds.createDimension("lat", len(lats))
    ds.createDimension("lon", len(lons))
    t = ds.createVariable("time", "f8", ("time",))
    t.units = "days since 2000-01-01" if daily else "days since 2000-01-15"
    t.calendar = "standard"
    t[:] = np.arange(data.shape[0]) * (1 if daily else 30.4)
    ds.createVariable("lat", "f8", ("lat",))[:] = lats
    ds.createVariable("lon", "f8", ("lon",))[:] = lons
    v = ds.createVariable(name, "f4", ("time", "lat", "lon"), fill_value=1e20)
    v.units = "m3/s"
    v[:] = data
    ds.close()


def write_ldd(path, codes, lats, lons):
    import netCDF4
    ds = netCDF4.Dataset(path, "w")
    ds.createDimension("lat", len(lats))
    ds.createDimension("lon", len(lons))
    ds.createVariable("lat", "f8", ("lat",))[:] = lats
    ds.createVariable("lon", "f8", ("lon",))[:] = lons
    ds.createVariable("ldd", "f4", ("lat", "lon"))[:] = codes
    ds.close()


LATS = np.array([50.75, 50.25])            # north first
LONS = np.array([10.25, 10.75, 11.25])


def river(T=40):
    """Water flows west -> east along the north row; the south row is one tributary
    into the middle cell and one masked cell."""
    rng = np.random.default_rng(1)
    base = np.array([[1.0, 3.0, 6.0], [1.5, 0.5, np.nan]])
    wave = 1 + 0.5 * np.sin(np.arange(T) / 5.0)[:, None, None]
    data = base[None] * wave * rng.uniform(0.9, 1.1, (T, 2, 3))
    return np.where(np.isfinite(base)[None], data, np.nan).astype(np.float32)


def unpack(text):
    return np.frombuffer(zlib.decompress(base64.b64decode(text)), dtype=np.uint8)


def test_percentiles_match_the_definition():
    m = plugin_module()
    rng = np.random.default_rng(0)
    s = rng.integers(0, 5, (50, 7)).astype(np.float32)     # many ties
    s[3, 2] = np.nan
    got = m.percentiles(s, block=3)
    for j in range(7):
        col = s[:, j]
        ok = col[np.isfinite(col)]
        for i in range(50):
            if not np.isfinite(col[i]):
                assert got[i, j] == 0
                continue
            want = ((ok < col[i]).sum() + 0.5 * (ok == col[i]).sum()) * 100 / len(ok)
            assert got[i, j] == round(want)


def test_relative_codes():
    m = plugin_module()
    codes = m.relative_codes(np.array([[2.0, 0.5, np.nan, 1000.0]], np.float32),
                             [2.0, 2.0, 2.0, 2.0])
    assert codes.tolist() == [[128, 64, 0, 255]]


def test_steepest_ascent_follows_the_mean():
    m = plugin_module()
    mean = np.array([[1.0, 3.0, 6.0], [1.5, 0.5, np.nan]])
    drow, dcol = m.steepest_ascent(mean, np.array([0, 0, 0, 1]), np.array([0, 1, 2, 0]))
    # (0,0): east (3.0) beats south (1.5); (0,2) is the largest = an outlet
    assert [(int(a), int(b)) for a, b in zip(drow, dcol)] == [(0, 1), (0, 1), (0, 0), (-1, 1)]


def test_prepare_with_ldd_and_page(tmp_path):
    m = plugin_module()
    nc, ldd = str(tmp_path / "discharge_daily.nc"), str(tmp_path / "ldd.nc")
    write_nc(nc, river(), LATS, LONS)
    # ldd on a bigger grid (an extra row/column) - 6 = east, 9 = north-east, 5 = pit
    big_lats = np.array([51.25, 50.75, 50.25])
    big_lons = np.array([9.75, 10.25, 10.75, 11.25])
    codes = np.array([[5, 5, 5, 5], [5, 6, 6, 5], [5, 9, 5, 5]])
    write_ldd(ldd, codes, big_lats, big_lons)
    p = m.prepare(nc, ldd_path=ldd, title="Test & <run>")
    assert p["network"].startswith("Ldd") and p["n_steps"] == 40 and p["n_frames"] == 40
    steps = {(r, c): (dr, dc) for r, c, dr, dc in
             zip(p["row"], p["col"], p["drow"], p["dcol"])}
    # north row: rows run north -> south, so "north" is row - 1
    assert steps[(0, 0)] == (0, 1) and steps[(0, 1)] == (0, 1) and steps[(0, 2)] == (0, 0)
    assert steps[(1, 0)] == (-1, 1)
    assert p["row"][0] == 0 and p["col"][0] == 2                       # largest first
    assert unpack(p["mask"]).tolist() == [1, 1, 1, 1, 1, 0]
    pct = unpack(p["pct"]).reshape(40, p["n_cells"])
    assert pct.min() >= 0 and pct.max() <= 100 and len(set(pct[:, 0])) > 10
    assert p["dates"][0] == "2000-01-01" and not p["monthly"]
    html = m.render_html(p)
    assert "Test &amp; &lt;run&gt;" in html and "/*__DATA__*/" not in html
    data = html.split("const D = ", 1)[1].split(";\nconst RAMP_HEX", 1)[0]
    assert json.loads(data)["n_cells"] == p["n_cells"]
    ramp = json.loads(html.split("const RAMP_HEX = ", 1)[1].split(";", 1)[0])
    assert len(ramp) == 256 and ramp[0] == "#1d4e5c" and ramp[-1] == "#6d2115"


def test_prepare_without_ldd_and_monthly(tmp_path):
    m = plugin_module()
    nc = str(tmp_path / "discharge_monthavg.nc")
    write_nc(nc, river(24), LATS, LONS, daily=False)
    p = m.prepare(nc, ldd_path=str(tmp_path / "missing.nc"))
    assert p["network"].startswith("the discharge") and p["monthly"]
    assert p["dates"][0] == "2000-01" and len(p["dates"][0]) == 7


def test_one_time_step_is_refused(tmp_path):
    m = plugin_module()
    nc = str(tmp_path / "discharge_mean.nc")
    write_nc(nc, river(1), LATS, LONS)
    with pytest.raises(ValueError, match="one time step"):
        m.prepare(nc)


class FakeApi:
    def __init__(self, folder, files):
        self.folder, self.files = folder, files
        self.items, self.removed, self.messages, self.opened, self.logs = {}, [], [], [], []

    def list_pathout(self, pattern=None, subfolder=None):
        import fnmatch
        return {"folder": self.folder,
                "files": [{"name": f, "folder": False} for f in self.files
                          if not pattern or fnmatch.fnmatch(f, pattern)]}

    def add_menu_item(self, item_id, text, on_click=None, tooltip=None):
        self.items[item_id] = (text, on_click)

    def remove_item(self, item_id):
        self.removed.append(item_id)
        self.items.pop(item_id, None)

    def get_state(self):
        return {"title": "Run", "working_dir": self.folder}

    def get_value(self, key, section=None):
        from cwatm_plugin import PluginError
        raise PluginError("failed", "no Ldd")

    def show_message(self, text, title=None, level=None):
        self.messages.append(text)

    def open_viewer(self, viewer, path=None):
        self.opened.append((viewer, path))

    def log(self, text):
        self.logs.append(text)

    def on(self, event, handler):
        pass


def test_menu_lists_the_files_and_a_click_writes_the_page(tmp_path):
    m = plugin_module()
    write_nc(str(tmp_path / "discharge_daily.nc"), river(), LATS, LONS)
    api = FakeApi(str(tmp_path), ["discharge_daily.nc", "other.nc"])
    m.start(api)
    assert [t for t, _ in api.items.values()] == ["Animate discharge_daily.nc"]
    api.items["file_0"][1](api)
    assert (tmp_path / "discharge_daily_animation.html").is_file()
    assert api.opened == [("browser", "discharge_daily_animation.html")]
    api.files = []
    m.refresh_menu(api)                       # the old items go, the hint comes
    assert "file_0" in api.removed and list(api.items) == ["none"]
