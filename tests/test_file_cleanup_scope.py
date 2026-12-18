"""``cleanup_file_operations`` closes every open file object of the process, so it may only
run after a run in this process (the in-process fallback). Closing a window must not touch
the files of the rest of the process - under pytest that was its own capture file, and the
Windows run of the whole suite died with an access violation."""

import io
import types

import pytest

from src.gui.components.run_controller import RunControllerMixin

pytestmark = pytest.mark.qt


def test_no_in_process_run_means_no_file_is_closed(tmp_path):
    handle = open(tmp_path / "other.txt", "w")
    try:
        fake = types.SimpleNamespace()                # no _in_process_run_used
        RunControllerMixin.cleanup_file_operations(fake)
        assert not handle.closed
    finally:
        handle.close()


def test_a_closed_window_leaves_open_files_alone(qapp, isolated_qsettings, tmp_path, monkeypatch):
    from src.gui.components.main_window import CWatMMainWindow
    monkeypatch.chdir(tmp_path)
    handle = io.open(tmp_path / "kept.txt", "w")
    window = CWatMMainWindow()
    try:
        window.close()
        assert not handle.closed
    finally:
        handle.close()
        window.deleteLater()
        qapp.sendPostedEvents(None, 52)               # QEvent.DeferredDelete
