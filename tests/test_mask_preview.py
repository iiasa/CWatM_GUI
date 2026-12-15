import numpy as np

from src.gui.widgets import basin_viewer as bv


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
