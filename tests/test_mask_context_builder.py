import threading

import pytest

from src.gui.components.main_window import CWatMMainWindow
from src.gui.utils.mask_context_builder import MaskContextBuilder


pytestmark = pytest.mark.qt


def _wait(qapp, cond, ms=3000):
    from PySide6.QtTest import QTest
    for _ in range(ms // 20):
        if cond():
            return True
        QTest.qWait(20)
    return cond()


def test_builder_runs_off_the_gui_thread_and_signals_back(qapp, monkeypatch):
    seen = {}

    def fake(settings, content):
        seen["thread"] = threading.current_thread()
        return {"mask": 1}
    monkeypatch.setattr("src.gui.widgets.basin_viewer.build_mask_context", fake)
    got = []
    b = MaskContextBuilder()
    b.built.connect(lambda token, ctx: got.append((token, ctx)))
    b.start(7, "s.ini", "text")
    assert _wait(qapp, lambda: got)
    assert got == [(7, {"mask": 1})]
    assert seen["thread"] is not threading.main_thread()


def test_a_failing_build_gives_none(qapp, monkeypatch):
    def boom(settings, content):
        raise RuntimeError("no ups.nc")
    monkeypatch.setattr("src.gui.widgets.basin_viewer.build_mask_context", boom)
    got = []
    b = MaskContextBuilder()
    b.built.connect(lambda token, ctx: got.append(ctx))
    b.start(1, "s.ini", "")
    assert _wait(qapp, lambda: got) and got == [None]


class _Status:
    def __init__(self):
        self.messages = []

    def showMessage(self, text, *a):
        self.messages.append(text)

    def clearMessage(self):
        self.messages.append(None)


class _Field:
    def __init__(self, text):
        self._t = text

    def text(self):
        return self._t


from PySide6.QtCore import QObject


class _Host(QObject):
    """Just enough of the main window for the mask-cache methods."""
    _rebuild_mask_cache = CWatMMainWindow._rebuild_mask_cache
    _note_mask_missing = CWatMMainWindow._note_mask_missing
    _start_mask_build = CWatMMainWindow._start_mask_build
    _on_mask_built = CWatMMainWindow._on_mask_built

    def __init__(self, maskmap="29.4 45.3"):
        super().__init__()
        self.maskmap_field = _Field(maskmap)
        self.status_bar = _Status()
        self._mask_context = None
        self._mask_context_key = None
        self._mask_context_built = False
        self.warnings_run = 0

        class FM:
            @staticmethod
            def get_current_file_path():
                return "s.ini"
        self.file_manager = FM()

    def _live_content(self):
        return "[MASK_OUTLET]\n"

    def _update_warnings(self, check_pathout=True):
        self.warnings_run += 1


@pytest.fixture
def host(qapp):
    """A host whose pending deleteLater()s are run before Python frees it (a deferred delete
    arriving for an already freed parent crashed a later test)."""
    from PySide6.QtCore import QEvent
    from PySide6.QtTest import QTest
    h = _Host()
    yield h
    QTest.qWait(50)
    h.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)


def test_background_rebuild_does_not_block_and_applies_the_result(qapp, monkeypatch, host):
    gate = threading.Event()

    def slow(settings, content):
        gate.wait(5)
        return {"mask": 1}
    monkeypatch.setattr("src.gui.widgets.basin_viewer.build_mask_context", slow)
    host._rebuild_mask_cache(force=True, background=True)       # returns at once
    assert host._mask_context is None and host._mask_context_built
    gate.set()
    assert _wait(qapp, lambda: host._mask_context is not None)
    assert host.warnings_run == 1 and host._mask_builders == []


def test_a_stale_build_is_dropped(qapp, monkeypatch, host):
    gate = threading.Event()
    calls = []

    def slow(settings, content):
        calls.append(1)
        if len(calls) == 1:
            gate.wait(5)
            return {"old": True}
        return {"new": True}
    monkeypatch.setattr("src.gui.widgets.basin_viewer.build_mask_context", slow)
    host._rebuild_mask_cache(force=True, background=True)
    host._rebuild_mask_cache(force=True, background=True)       # a newer state
    # builds take turns (netcdf_lock: HDF5 is not thread-safe), so the newer one runs
    # after the older one - whose result arrives first and must be dropped
    from PySide6.QtTest import QTest
    QTest.qWait(150)
    assert host._mask_context is None                           # nothing applied yet
    gate.set()
    assert _wait(qapp, lambda: host._mask_context == {"new": True})
    QTest.qWait(150)
    assert host._mask_context == {"new": True}                  # the old result did not win
    assert calls == [1, 1]


def test_a_waiter_gets_the_context_of_a_running_build(qapp, monkeypatch, host):
    gate = threading.Event()

    def slow(settings, content):
        gate.wait(5)
        return {"mask": 1, "basin_data": 2}
    monkeypatch.setattr("src.gui.widgets.basin_viewer.build_mask_context", slow)
    host._mask_build_token = 0
    host._rebuild_mask_cache(force=True, background=True)
    builder = host._mask_builders[-1]
    assert not builder.finished.is_set()
    got = []
    waiter = threading.Thread(target=lambda: got.append((builder.finished.wait(3), builder.context)))
    waiter.start()
    gate.set()
    waiter.join(3)
    assert got == [(True, {"mask": 1, "basin_data": 2})]
