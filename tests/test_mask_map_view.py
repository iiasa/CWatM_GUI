import numpy as np
import pytest

from src.gui.utils import theme
from src.gui.widgets import basin_viewer as bv
from src.gui.widgets import mask_map_view as mmv


def _grid(lats, lons):
    mask = np.zeros((len(lats), len(lons)), dtype=np.uint8)
    mask[1:3, 1:3] = 1
    return {'type': 'grid', 'mask': mask, 'lats': np.asarray(lats, float),
            'lons': np.asarray(lons, float)}


def test_geographic_extent_for_lonlat_and_none_for_projected():
    ctx = _grid(np.linspace(50, 40, 6), np.linspace(10, 20, 6))
    ext = bv.geographic_extent(ctx, (0, 6, 0, 6))
    assert ext is not None and ext[0] < 10 and ext[2] > 20
    utm = _grid(np.linspace(6.9e6, 6.8e6, 6), np.linspace(4.0e5, 5.0e5, 6))
    assert bv.geographic_extent(utm, (0, 6, 0, 6)) is None


def test_projected_raster_has_no_geographic_extent():
    class Affine:                      # the one use the code makes of rasterio's transform
        def __mul__(self, cr):
            col, row = cr
            return 4e5 + 1000 * col, 6.9e6 - 1000 * row
    ctx = {'type': 'raster', 'mask': np.ones((4, 4), np.uint8),
           'transform': Affine(), 'nrows': 4, 'ncols': 4}
    assert bv.geographic_extent(ctx, (0, 4, 0, 4)) is None


def test_overlay_png_is_a_png(qapp):
    img = np.zeros((6, 8), dtype=bool)
    img[2:4, 3:6] = True
    png = mmv.basin_overlay_png(img, "#ff0000")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert mmv.basin_overlay_png(None, "#ff0000") is None


def test_page_has_no_remote_script_and_the_layer():
    html = mmv.build_page("SRTM30-Colored-Hillshade")
    assert "SRTM30-Colored-Hillshade" in html
    assert "<script src" not in html and "cdn.jsdelivr" not in html


def _fake_view_class():
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QWidget

    class _FakeView(QWidget):
        gaugeAdded = Signal(float, float)
        gaugeRemoved = Signal(int)

        def __init__(self, layer, parent=None):
            super().__init__(parent)
            self.calls = []
            self.layer = layer

        def set_basin(self, image, extent):
            self.calls.append(("basin", extent))

        def set_gauges(self, g):
            self.calls.append(("gauges", g))

        def set_gauge_mode(self, on):
            self.calls.append(("mode", on))

        def set_basemap(self, layer):
            self.layer = layer
    return _FakeView


@pytest.fixture
def panel(qapp, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from src.gui.widgets.mask_preview import MaskPreview
    monkeypatch.setattr(theme, "new_design", lambda: True)
    monkeypatch.setattr(mmv, "MaskMapView", _fake_view_class())
    monkeypatch.setattr(mmv.MaskMapPanel, "CREATE_DELAY_MS", 0)
    preview = MaskPreview()
    preview.set_data(np.ones((4, 4), dtype=bool), [])
    host = QWidget()
    p = mmv.MaskMapPanel(preview, expanded=False, parent=host)
    yield p
    from PySide6.QtCore import QEvent
    host.close()
    host.deleteLater()                       # the panel and the picture go with their parent
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)


def _settle(qapp):
    from PySide6.QtTest import QTest
    QTest.qWait(80)                        # lets the 0 ms single-shot that creates the view run


EXT = (10.0, 40.0, 20.0, 50.0)
IMG = np.ones((4, 4), dtype=bool)


def test_folded_shows_the_static_picture_and_creates_no_view(panel, qapp):
    panel.update_map(IMG, EXT, [])
    _settle(qapp)
    assert panel.view is None
    assert not panel.preview.isHidden() and not panel.map_shown()


def test_unfolding_creates_the_view_and_hides_the_picture(panel, qapp):
    panel.update_map(IMG, EXT, [(12.0, 45.0, True)])
    panel.set_expanded(True)
    _settle(qapp)
    assert panel.view is not None and panel.map_shown()
    assert panel.preview.isHidden() and not panel.view.isHidden()
    assert ("gauges", [(12.0, 45.0, True)]) in panel.view.calls
    panel.set_expanded(False)
    assert not panel.map_shown() and not panel.preview.isHidden()


def test_no_basin_means_no_map(panel, qapp):
    panel.set_expanded(True)
    panel.update_map(None, None, [])
    _settle(qapp)
    assert panel.view is None


def test_projected_basin_has_no_extent_and_keeps_the_picture(panel, qapp):
    panel.set_expanded(True)
    panel.update_map(IMG, None, [])
    _settle(qapp)
    assert panel.view is None and not panel.preview.isHidden()


def test_failing_view_falls_back_to_the_picture(panel, qapp, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no webengine")
    monkeypatch.setattr(mmv, "MaskMapView", boom)
    panel.set_expanded(True)
    panel.update_map(IMG, EXT, [])
    _settle(qapp)
    assert panel.view is None and not panel.preview.isHidden()
    assert panel._head.isHidden()               # nothing to fold any more


def test_leaving_the_new_design_hides_everything(panel, qapp, monkeypatch):
    monkeypatch.setattr(theme, "new_design", lambda: False)
    panel.refresh_layout()
    assert panel.isHidden()


def test_unfolding_signals_and_gauge_mode_reset(panel, qapp):
    seen = []
    panel.expandedChanged.connect(seen.append)
    panel.update_map(IMG, EXT, [])
    panel.set_expanded(True)
    _settle(qapp)
    panel.gauge_button.setChecked(True)
    assert ("mode", True) in panel.view.calls
    panel.set_expanded(False)
    assert not panel.gauge_button.isChecked() and seen == [True, False]
