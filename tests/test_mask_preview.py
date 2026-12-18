import pytest
import numpy as np

from src.gui.widgets import basin_viewer as bv


pytestmark = pytest.mark.qt


def _grid(ascending=False):
    mask = np.zeros((20, 30), dtype=np.uint8)
    mask[5:10, 8:20] = 1
    lats = np.linspace(40, 60, 20)
    if not ascending:
        lats = lats[::-1]
    return {'type': 'grid', 'mask': mask, 'lats': lats, 'lons': np.linspace(0, 29, 30)}


def test_no_mask_no_picture():
    assert bv.mask_preview_image(None) is None
    assert bv.mask_preview_image({'type': 'grid', 'mask': np.zeros((4, 4), np.uint8),
                                  'lats': np.arange(4), 'lons': np.arange(4)}) is None


def test_crops_to_the_basin_with_a_margin():
    img, box = bv.mask_preview_image(_grid())
    r0, r1, c0, c1 = box
    assert r0 < 5 and r1 > 10 and c0 < 8 and c1 > 20
    assert img.any() and img.shape == (r1 - r0, c1 - c0)


def test_big_masks_shrink_but_keep_thin_rivers():
    mask = np.zeros((1000, 1000), dtype=np.uint8)
    mask[100:900, 500] = 1                                  # one cell wide
    ctx = {'type': 'grid', 'mask': mask, 'lats': np.arange(1000)[::-1], 'lons': np.arange(1000)}
    img, _ = bv.mask_preview_image(ctx, max_size=100)
    assert max(img.shape) <= 100 and img.any(axis=0).sum() >= 1


def test_ascending_latitudes_are_flipped_so_north_is_up():
    down, _ = bv.mask_preview_image(_grid(ascending=False))
    up, _ = bv.mask_preview_image(_grid(ascending=True))
    assert down.shape == up.shape
    # the same basin is drawn the same way up whatever the row order of the grid
    ctx_asc = _grid(ascending=True)
    ctx_asc['mask'] = ctx_asc['mask'][::-1].copy()
    flipped, _ = bv.mask_preview_image(ctx_asc)
    assert np.array_equal(flipped, down)


def test_gauge_points_inside_and_outside():
    ctx = _grid()
    img, box = bv.mask_preview_image(ctx)
    inside_lon, inside_lat = 12.0, ctx['lats'][7]            # on the basin
    outside = (1.0, ctx['lats'][1])                          # off it
    pts = bv.mask_preview_points(ctx, box, [(inside_lon, inside_lat), outside])
    assert [p[2] for p in pts] == [True, False]
    assert all(0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0 for fx, fy, _ in pts)


class _Host:
    """The bits of the main window that _approximate_basin_context reads."""
    class _Field:
        def __init__(self, text):
            self._t = text

        def text(self):
            return self._t

    def __init__(self, maskmap):
        self.maskmap_field = self._Field(maskmap)


def _grid_30min(monkeypatch):
    from src.gui.widgets import academy_outlet_map
    lats = np.arange(89.75, -90, -0.5)
    lons = np.arange(-179.75, 180, 0.5)
    data = np.full((lats.size, lons.size), 1.0)        # every cell a headwater
    monkeypatch.setattr(academy_outlet_map, "load_ups_grid", lambda path=None: (data, lats, lons))
    return lats, lons


def test_outlet_from_the_maskmap_or_else_the_first_gauge(monkeypatch):
    from src.gui.components.main_window import CWatMMainWindow
    _grid_30min(monkeypatch)
    content = "[MASK_OUTLET]\nGauges = 16.9 48.1\n"
    ctx = CWatMMainWindow._approximate_basin_context(_Host("11.0 48.0"), content)
    assert ctx is not None and int(ctx['mask'].sum()) >= 1
    again = CWatMMainWindow._approximate_basin_context  # cached per outlet on the host
    host = _Host("")
    first = again(host, content)
    assert first is again(host, content)


def test_no_outlet_no_basin(monkeypatch):
    from src.gui.components.main_window import CWatMMainWindow
    _grid_30min(monkeypatch)
    assert CWatMMainWindow._approximate_basin_context(_Host("/data/mask.tif"), "[X]\n") is None


def test_layers_give_land_and_rivers_in_the_same_shape():
    ctx = _grid()
    ctx['land'] = np.ones(ctx['mask'].shape, dtype=bool)
    ups = np.ones(ctx['mask'].shape)
    ups[7, 10:20] = 1000.0                                  # one big river
    ctx['ups'] = ups
    img, box = bv.mask_preview_image(ctx, pad=0.9)
    layers = bv.mask_preview_layers(ctx, box)
    assert layers['land'].shape == img.shape == layers['river'].shape
    assert layers['river'].any() and layers['river'].sum() < layers['land'].sum()
    # the basin lies on land
    assert not (img & ~layers['land']).any()


def test_no_layers_without_land():
    ctx = _grid()
    img, box = bv.mask_preview_image(ctx)
    assert bv.mask_preview_layers(ctx, box) is None


def test_extent_of_a_grid_window_is_in_lon_lat():
    ctx = _grid()
    img, box = bv.mask_preview_image(ctx)
    west, south, east, north = bv.mask_preview_extent(ctx, box)
    assert west < east and south < north
    # the window lies inside the grid's own extent, a half cell wider than its cell centres
    assert west >= ctx['lons'].min() - 0.5 and east <= ctx['lons'].max() + 0.5
    assert south >= ctx['lats'].min() - 0.5 and north <= ctx['lats'].max() + 0.5


def test_no_extent_without_a_box():
    assert bv.mask_preview_extent(_grid(), None) is None
    assert bv.mask_preview_extent(None, (0, 1, 0, 1)) is None


def test_wms_picture_asks_only_for_the_layer_and_the_rectangle(monkeypatch, tmp_path):
    import requests
    from src.gui.utils import web_assets
    monkeypatch.setattr(web_assets, "user_cache_dir", lambda name: str(tmp_path))
    seen = {}

    class R:
        status_code = 200
        headers = {"content-type": "image/png"}
        content = b"PNG"

    def fake_get(url, timeout=None, headers=None):
        seen["url"], seen["headers"] = url, headers
        return R()

    monkeypatch.setattr(requests, "get", fake_get)
    assert bv.wms_picture((10.0, 40.0, 20.0, 50.0)) == b"PNG"
    assert seen["url"].startswith("https://ows.terrestris.de/osm/service?")
    assert "BBOX=10.00000,40.00000,20.00000,50.00000" in seen["url"]
    assert "gauge" not in seen["url"].lower() and "settings" not in seen["url"].lower()
    seen.clear()
    assert bv.wms_picture((10.0, 40.0, 20.0, 50.0)) == b"PNG" and not seen   # from the cache


def test_stats_area_and_length_of_a_one_degree_block():
    mask = np.zeros((10, 10), dtype=np.uint8)
    mask[2:4, 2:5] = 1                                  # 2 x 3 cells of 1 degree at ~lat 50
    ctx = {'type': 'grid', 'mask': mask, 'lats': np.linspace(55, 46, 10), 'lons': np.arange(10.0)}
    area, length = bv.mask_preview_stats(ctx)
    assert 40e3 < area < 50e3                           # six cells of about 7 500 km2 at 52 N
    assert 150 < length < 200                           # centres 1 x 2 degrees apart


def test_stats_are_none_for_projected_or_empty_masks():
    empty = {'type': 'grid', 'mask': np.zeros((4, 4), np.uint8),
             'lats': np.arange(4.0), 'lons': np.arange(4.0)}
    assert bv.mask_preview_stats(empty) is None
    assert bv.mask_preview_stats(None) is None
    utm = {'type': 'grid', 'mask': np.ones((4, 4), np.uint8),
           'lats': np.linspace(6.9e6, 6.8e6, 4), 'lons': np.linspace(4e5, 5e5, 4)}
    assert bv.mask_preview_stats(utm) is None


def test_preview_caption_and_tooltip_carry_the_numbers(qapp):
    from src.gui.widgets.mask_preview import MaskPreview
    w = MaskPreview()
    w.set_data(np.ones((4, 4), dtype=bool), [])
    w.set_stats((807000.0, 1530.0))
    w.set_days(20)
    cap = w._caption()
    assert "807 000" in cap[0] and "20" in cap[1]
    assert "807 000" in w.toolTip() and "1 530" in w.toolTip()      # the length stays in the tooltip
    w.set_approximate(True)
    assert "~" not in w._caption()[0]                  # no ~ in the strip
    w.set_stats(None)
    assert w._caption()[0] is None and "20" in w._caption()[1]     # days even without a map
    w.deleteLater()


def test_dark_themes_default_to_the_dark_terrain_basemap(monkeypatch):
    from src.gui.utils import theme
    monkeypatch.setattr(theme, "_current", "mikhail")
    assert theme.default_basemap() == "SRTM30-Colored-Hillshade:dark"
    monkeypatch.setattr(theme, "_current", "normal")
    assert theme.default_basemap() == "OSM-WMS"


def test_geographic_extent_for_lonlat_and_none_for_projected():
    ctx = {'type': 'grid', 'mask': np.ones((6, 6), np.uint8),
           'lats': np.linspace(50, 40, 6), 'lons': np.linspace(10, 20, 6)}
    ext = bv.geographic_extent(ctx, (0, 6, 0, 6))
    assert ext is not None and ext[0] < 10 and ext[2] > 20
    utm = dict(ctx, lats=np.linspace(6.9e6, 6.8e6, 6), lons=np.linspace(4e5, 5e5, 6))
    assert bv.geographic_extent(utm, (0, 6, 0, 6)) is None


def test_darkened_terrain_turns_white_sea_dark_and_keeps_alpha(qapp):
    from PySide6.QtGui import QColor, QImage
    from src.gui.widgets.mask_preview import darken_terrain
    img = QImage(4, 2, QImage.Format_RGBA8888)
    img.fill(QColor(255, 255, 255, 255))                       # white sea
    img.setPixelColor(1, 0, QColor(60, 140, 70, 255))          # green land
    out = darken_terrain(img)
    sea, land = out.pixelColor(0, 0), out.pixelColor(1, 0)
    assert sea.red() < 40 and sea.green() < 40 and sea.blue() < 40
    assert land.green() > land.red()                           # the hue stays greenish
    assert out.pixelColor(0, 0).alpha() == 255 and out.width() == 4


def test_a_dark_layer_key_requests_the_base_layer(monkeypatch):
    seen = {}

    class R:
        status_code = 200
        headers = {"content-type": "image/png"}
        content = b"png"

    def fake_get(url, **kw):
        seen["url"] = url
        return R()
    import requests
    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr("src.gui.utils.web_assets.user_cache_dir",
                        lambda name: __import__("tempfile").mkdtemp())
    assert bv.wms_picture((10.0, 40.0, 20.0, 50.0), layer="SRTM30-Colored-Hillshade:dark") == b"png"
    assert "LAYERS=SRTM30-Colored-Hillshade&" in seen["url"] and ":dark" not in seen["url"]


def test_preferences_and_show_basin_offer_the_same_basemaps():
    from src.gui.widgets import basin_viewer2 as b2
    from src.gui.widgets import preferences_window as pw
    assert [k for _l, k in pw.BASEMAPS] == [k for _l, k in b2._B2_PROVIDERS]
    assert pw.BASEMAPS[0][1].endswith(":dark")                 # Terrain dark is the first option
