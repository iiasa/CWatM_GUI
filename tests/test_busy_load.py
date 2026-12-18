import pytest
import threading

from src.gui.widgets import basin_viewer2 as bv2


pytestmark = pytest.mark.qt


def test_the_load_runs_in_a_thread_and_the_value_comes_back(qapp):
    seen = {}

    def fn():
        seen["thread"] = threading.current_thread()
        return 42
    assert bv2.run_with_busy_dialog(None, "Show Basin", "wait", fn) == 42
    assert seen["thread"] is not threading.main_thread()


def test_a_failure_is_reported_and_gives_none(qapp, monkeypatch):
    said = []
    monkeypatch.setattr(bv2.QMessageBox, "warning", lambda *a: said.append(a[2]))

    def fn():
        raise OSError("W: is gone")
    assert bv2.run_with_busy_dialog(None, "Show Basin", "wait", fn) is None
    assert said and "W: is gone" in said[0]


def test_closing_the_dialog_early_does_not_freeze_the_window(qapp):
    """Esc / the close button used to end the dialog while the thread still ran, and the
    GUI thread then blocked in wait(). The dialog now stays, and timers keep firing."""
    import time
    from PySide6.QtCore import QTimer
    ticks = []

    def slow():
        time.sleep(0.6)
        return "done"

    def poke():
        ticks.append(1)
        modal = qapp.activeModalWidget()
        if modal is not None:
            modal.reject()                   # the user presses Esc
            modal.close()                    # ... or the close button

    timer = QTimer()
    timer.timeout.connect(poke)
    timer.start(50)
    assert bv2.run_with_busy_dialog(None, "Show Basin", "wait", slow) == "done"
    timer.stop()
    assert len(ticks) >= 5                   # the event loop kept running meanwhile


def test_cancel_returns_at_once_without_waiting_for_the_thread(qapp):
    import threading
    import time
    from PySide6.QtCore import QTimer
    gate = threading.Event()

    def slow():
        gate.wait(5)
        return "late"

    def press_cancel():
        from PySide6.QtWidgets import QPushButton
        modal = qapp.activeModalWidget()
        if modal is not None:
            modal.findChild(QPushButton).click()        # the Cancel button

    QTimer.singleShot(100, press_cancel)
    began = time.time()
    assert bv2.run_with_busy_dialog(None, "Show Basin", "wait", slow) is None
    assert time.time() - began < 2
    gate.set()


def test_show_basin_reuses_the_mask_context_with_ups_data():
    import numpy as np
    ups = np.arange(12.0).reshape(3, 4)
    ctx = {'type': 'grid', 'mask': (ups > 5).astype(np.uint8), 'lats': np.arange(3.0),
           'lons': np.arange(4.0), 'basin_data': ups}
    data, lats, lons, mask = bv2.data_from_context(ctx)
    assert data is ups and mask.shape == ups.shape
    assert bv2.data_from_context(None) is None
    assert bv2.data_from_context({'type': 'raster', 'mask': np.ones((2, 2))}) is None
    no_ups = dict(ctx)
    del no_ups['basin_data']
    assert bv2.data_from_context(no_ups) is None
    wrong = dict(ctx, mask=np.ones((2, 2), np.uint8))
    assert bv2.data_from_context(wrong) is None


def test_the_data_terrain_slider_positions():
    f = bv2.mix_to_opacities
    assert f(0) == (0.0, 1.0)            # only the data, on white
    assert f(25) == (0.5, 1.0)           # the map fades in under the data
    assert f(50) == (1.0, 1.0)           # data over the full map
    assert f(75) == (1.0, 0.5)           # the data fades out
    assert f(100) == (1.0, 0.0)          # only the terrain
    assert f(-5) == f(0) and f(500) == f(100)


def test_the_slider_starts_where_the_old_transparency_setting_looked():
    # Preferences' "Initial map transparency" 100 always meant: map fully visible, data at 50 %
    assert bv2.mix_from_transparency(100) == 75.0
    assert bv2.mix_to_opacities(bv2.mix_from_transparency(100)) == (1.0, 0.5)
    assert bv2.mix_from_transparency(0) == 50.0
