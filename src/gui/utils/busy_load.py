"""Run a slow call in a thread behind a modal busy dialog with a Cancel button
(``run_with_busy_dialog``): the GUI thread keeps its event loop and never waits.

The call runs under ``NETCDF_LOCK`` (netcdf_lock.py): HDF5 is not thread-safe and CWatM's
mask routine keeps its state in module globals, so a NetCDF read or a ``mainwarm -vgm``
outside the GUI thread must never overlap another one. Light on purpose (Qt widgets only):
Show Basin, Copy Mask, Create new Mask and Tools > Set max Gauge use it."""
from PySide6.QtCore import QEventLoop, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from src.gui.utils import i18n
from src.gui.utils.gui_log import get_logger

log = get_logger("busy_load")


class _LoadSignal(QObject):
    done = Signal()


class _BusyDialog(QProgressDialog):
    """A busy dialog with a Cancel button that the other ways out (Esc, the close button) do
    not trigger by accident: only Cancel ends it early, and nothing in the code behind it
    waits for the thread in the GUI thread (a plain QProgressDialog closed on Esc, and the
    blocking wait() after it froze the window - the very freeze the dialog is there to
    prevent)."""

    def __init__(self, text, parent=None):
        super().__init__(text, "Cancel", 0, 0, parent)
        self._allow_close = False
        self.setAutoReset(False)
        self.setAutoClose(False)

    def finish(self):
        self._allow_close = True
        self.close()

    def reject(self):
        pass                                   # Esc does nothing; Cancel is the button

    def closeEvent(self, event):
        if self._allow_close:
            super().closeEvent(event)
        else:
            event.ignore()


def run_with_busy_dialog(parent, title, text, fn):
    """Call ``fn()`` in a daemon thread while a modal busy dialog with a Cancel button is
    shown and the event loop keeps running (a file on a network drive can take minutes), and
    return its value; ``None`` after telling the user it failed, or when they cancelled (the
    thread then finishes unseen, its result dropped). The GUI thread never blocks."""
    import threading
    box = {"value": None, "error": ""}
    signal = _LoadSignal()

    def work():
        try:
            from src.gui.utils.netcdf_lock import NETCDF_LOCK
            with NETCDF_LOCK:                  # HDF5 is not thread-safe (netcdf_lock.py)
                box["value"] = fn()
        except Exception as exc:
            log.warning("background load failed", exc_info=True)
            box["error"] = f"{type(exc).__name__}: {exc}"
        try:
            signal.done.emit()
        except RuntimeError:                   # the dialog's owner is gone already
            log.debug("load finished after the dialog closed", exc_info=True)

    busy = _BusyDialog(text, parent)
    busy.setWindowTitle(title)
    busy.setWindowModality(Qt.WindowModal)
    busy.setMinimumDuration(0)
    loop = QEventLoop()
    cancelled = []
    signal.done.connect(loop.quit)             # queued across threads: fires inside loop.exec()
    finishing = []                             # closing the dialog itself also emits canceled()

    def on_cancel():
        if not finishing:
            cancelled.append(1)
            loop.quit()
    busy.canceled.connect(on_cancel)
    busy.show()
    # a slow drive: show that it is working, with the seconds it has taken
    import time
    began = time.time()
    base_text = i18n.tr(text)

    def tick():
        seconds = int(time.time() - began)
        if seconds >= 3:
            busy.setLabelText(f"{base_text}\n{i18n.tr(f'Elapsed: {seconds} s')}")
    ticker = QTimer(busy)
    ticker.timeout.connect(tick)
    ticker.start(1000)
    threading.Thread(target=work, name="busy-load", daemon=True).start()
    loop.exec()
    ticker.stop()
    finishing.append(1)
    busy.finish()
    busy.deleteLater()
    if cancelled:
        _KEEP_ALIVE.append(signal)             # the thread may still emit into it
        return None
    if box["error"]:
        QMessageBox.warning(parent, title, box["error"])
        return None
    return box["value"]


_KEEP_ALIVE = []        # signal objects of cancelled loads (their thread is still running)
