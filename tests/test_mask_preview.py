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
