"""Records **where** the GUI thread is stuck when the window stops answering.

A QTimer in the GUI thread updates a heartbeat twice a second; a daemon thread looks at it
every second. When the heartbeat is older than ``THRESHOLD`` seconds the stack of every
thread is written to ``gui.log`` (WARNING), again every ``REPEAT`` seconds while the stall
lasts, and a last line says how long it was once the GUI answers again. The stack of the
GUI thread names the call that blocks (a file on a network drive, an import, a lock); the
other threads show who might hold the GIL or a lock. Costs one timer tick per half second."""
import sys
import threading
import time
import traceback

from PySide6.QtCore import QObject, QTimer

from src.gui.utils.gui_log import get_logger

log = get_logger("hang_watchdog")

THRESHOLD = 4.0       # seconds without a heartbeat that count as "not responding"
REPEAT = 10.0         # seconds between two dumps of one long stall
BEAT_MS = 500


def format_stacks(main_ident, frames, names):
    """The text of a dump: the GUI thread first, then the others (pure, tested)."""
    parts = []
    order = sorted(frames, key=lambda ident: ident != main_ident)
    for ident in order:
        label = "GUI thread" if ident == main_ident else f"thread {names.get(ident, ident)}"
        stack = "".join(traceback.format_stack(frames[ident]))
        parts.append(f"--- {label} ---\n{stack}")
    return "\n".join(parts)


class HangWatchdog(QObject):
    def __init__(self, parent=None, threshold=THRESHOLD, repeat=REPEAT):
        super().__init__(parent)
        self._threshold, self._repeat = threshold, repeat
        self._beat = time.monotonic()
        self._main = threading.main_thread().ident
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._beat = time.monotonic()
        self._timer.start(BEAT_MS)
        self._thread = threading.Thread(target=self._watch, name="hang-watchdog", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._timer.stop()

    def _tick(self):
        self._beat = time.monotonic()

    def _watch(self):
        stalled_since = None
        last_dump = 0.0
        while not self._stop.wait(1.0):
            now = time.monotonic()
            age = now - self._beat
            if age >= self._threshold:
                if stalled_since is None:
                    stalled_since = self._beat
                if now - last_dump >= self._repeat:
                    last_dump = now
                    self._dump(now - stalled_since)
            elif stalled_since is not None:
                log.warning("the GUI answers again after about %.0f s", now - stalled_since)
                stalled_since, last_dump = None, 0.0

    def _dump(self, seconds):
        try:
            names = {t.ident: t.name for t in threading.enumerate()}
            frames = dict(sys._current_frames())
            frames.pop(threading.get_ident(), None)          # not this watchdog thread
            log.warning("the GUI has not answered for %.0f s - where everything is:\n%s",
                        seconds, format_stacks(self._main, frames, names))
        except Exception:
            log.debug("hang dump failed", exc_info=True)
