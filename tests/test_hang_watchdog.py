import pytest
import logging
import sys
import threading
import time

from src.gui.utils import hang_watchdog as hw


pytestmark = pytest.mark.qt


def test_format_stacks_puts_the_gui_thread_first():
    done = threading.Event()
    t = threading.Thread(target=done.wait, name="worker-x", daemon=True)
    t.start()
    time.sleep(0.05)
    frames = dict(sys._current_frames())
    text = hw.format_stacks(threading.main_thread().ident, frames,
                            {t.ident: t.name, threading.main_thread().ident: "main"})
    done.set()
    assert text.index("GUI thread") < text.index("thread worker-x")
    assert "wait" in text


def test_a_stall_is_logged_with_stacks_and_recovery(qapp, caplog):
    wd = hw.HangWatchdog(threshold=0.2, repeat=0.3)
    caplog.set_level(logging.WARNING)
    wd._beat = time.monotonic()               # no timer started: the heartbeat goes stale
    th = threading.Thread(target=wd._watch, daemon=True)
    th.start()
    deadline = time.time() + 4
    while time.time() < deadline and "has not answered" not in caplog.text:
        time.sleep(0.05)
    assert "has not answered" in caplog.text and "GUI thread" in caplog.text
    wd._beat = time.monotonic()               # the GUI answers again
    deadline = time.time() + 4
    while time.time() < deadline and "answers again" not in caplog.text:
        wd._beat = time.monotonic()
        time.sleep(0.05)
    wd.stop()
    assert "answers again" in caplog.text
