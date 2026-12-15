import threading

from src.gui.widgets import basin_viewer2 as bv2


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
