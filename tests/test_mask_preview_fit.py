"""The small basin map: the whole basin is always visible (picture_rect), NetCDF reads do
not overlap (netcdf_lock), and a tab's background mask build is not dropped because
another tab started one later (_on_mask_built)."""

import threading
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QRectF

from src.gui.utils.netcdf_lock import NETCDF_LOCK, try_netcdf
from src.gui.widgets.mask_preview import basin_box, picture_rect


def basin_inside(rect, shape, box, area, tol=1e-6):
    h, w = shape
    r0, r1, c0, c1 = box
    sx, sy = rect.width() / w, rect.height() / h
    left, right = rect.left() + c0 * sx, rect.left() + c1 * sx
    top, bottom = rect.top() + r0 * sy, rect.top() + r1 * sy
    return (left >= area.left() - tol and right <= area.right() + tol
            and top >= area.top() - tol and bottom <= area.bottom() + tol)


@pytest.mark.parametrize("shape,box,area", [
    ((60, 140), (5, 55, 6, 134), QRectF(8, 8, 260, 300)),     # wide (Danube) in a tall frame
    ((150, 50), (6, 144, 4, 46), QRectF(8, 8, 300, 160)),     # tall (Rhine) in a wide frame
    ((100, 100), (40, 60, 10, 90), QRectF(0, 0, 200, 200)),   # thin, wide
    ((100, 100), (0, 100, 0, 100), QRectF(0, 0, 300, 120)),   # the basin fills the picture
])
def test_the_whole_basin_is_visible(shape, box, area):
    rect = picture_rect(shape, box, area)
    assert basin_inside(rect, shape, box, area)
    assert abs(rect.width() / shape[1] - rect.height() / shape[0]) < 1e-9  # no distortion


def test_it_fills_the_frame_when_the_basin_allows_it():
    # a small basin in the middle of a big picture: zoomed in, no blank edge
    area = QRectF(0, 0, 200, 200)
    rect = picture_rect((100, 100), (45, 55, 45, 55), area)
    assert rect.width() >= area.width() and rect.height() >= area.height()
    assert rect.left() <= area.left() and rect.right() >= area.right()
    assert basin_inside(rect, (100, 100), (45, 55, 45, 55), area)


def test_the_basin_is_centred_when_the_picture_is_larger():
    area = QRectF(0, 0, 100, 100)
    rect = picture_rect((100, 300), (40, 60, 140, 160), area)     # basin in the middle
    cx = rect.left() + 150 * rect.width() / 300
    assert abs(cx - 50) < 1e-6


def test_basin_box():
    m = np.zeros((5, 6), dtype=bool)
    assert basin_box(m) is None
    m[1:3, 2:5] = True
    assert basin_box(m) == (1, 3, 2, 5)


def test_try_netcdf_never_waits():
    with try_netcdf() as ok:
        assert ok
        with try_netcdf() as again:          # re-entrant in the same thread
            assert again
    held, release = threading.Event(), threading.Event()

    def other():
        with NETCDF_LOCK:
            held.set()
            release.wait(5)
    t = threading.Thread(target=other)
    t.start()
    held.wait(5)
    with try_netcdf() as ok:
        assert not ok                        # another thread reads NetCDF: skip, not wait
    release.set()
    t.join(5)
    with try_netcdf() as ok:
        assert ok


class FakeBuilder:
    def deleteLater(self):
        pass


def host(tabs, active, global_token):
    applied = []
    return SimpleNamespace(
        _mask_builders=[], _mask_build_token=global_token, _tabs=tabs,
        _active_tab_index=active, _mask_context=None, _mask_context_key="4 52",
        status_bar=SimpleNamespace(clearMessage=lambda: None),
        _note_mask_missing=lambda key: None,
        _update_warnings=lambda check_pathout=True: applied.append(True)), applied


def test_a_tabs_build_is_kept_when_another_tab_started_one_later():
    from src.gui.components.main_window import CWatMMainWindow
    a = SimpleNamespace(mask_build_token=1, mask_context=None)
    b = SimpleNamespace(mask_build_token=2, mask_context=None)
    # tab a is active again, its build (1) ends after tab b's build (2) started
    mw, applied = host([a, b], 0, 2)
    CWatMMainWindow._on_mask_built(mw, 1, {"mask": 1}, a, FakeBuilder())
    assert mw._mask_context == {"mask": 1} and applied
    # b is not active: its result goes to b
    CWatMMainWindow._on_mask_built(mw, 2, {"mask": 2}, b, FakeBuilder())
    assert b.mask_context == {"mask": 2}
    # an older build of a (a newer one is running for a) is dropped
    a.mask_build_token = 3
    mw._mask_context = None
    CWatMMainWindow._on_mask_built(mw, 1, {"mask": "old"}, a, FakeBuilder())
    assert mw._mask_context is None
