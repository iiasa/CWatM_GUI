"""Builds the in-memory mask of the gauge check **off the GUI thread**.

``basin_viewer.build_mask_context`` reads the mask raster / ups.nc (often from a network
drive such as the mounted Accelerator project) and, for a coordinate MaskMap, runs CWatM's
mask routine - seconds to minutes. In the GUI thread that froze the window right after a
settings file was loaded ("Not Responding"). A plain daemon thread does the work (a daemon,
so a build still running when the user quits never blocks the exit) and the result comes
back as a queued signal. Nothing heavy is imported here: ``build_mask_context`` (numpy,
xarray, rasterio, CWatM) is imported inside the thread."""
import threading
import time

from PySide6.QtCore import QObject, Signal

from src.gui.utils.gui_log import get_logger

log = get_logger("mask_context_builder")


class MaskContextBuilder(QObject):
    """``built(token, context)`` is emitted once per ``start`` - ``context`` is the dict
    of ``build_mask_context`` or ``None`` when no mask could be built."""

    built = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.token = None
        self.context = None                  # the result, set before ``finished`` is
        self.finished = threading.Event()    # set when the build is over (any thread may wait)

    def start(self, token, settings_file, content):
        self.token = token
        thread = threading.Thread(target=self._run, args=(token, settings_file, content),
                                  name="mask-context", daemon=True)
        thread.start()

    def _run(self, token, settings_file, content):
        began = time.time()
        context = None
        try:
            from src.gui.widgets.basin_viewer import build_mask_context
            from src.gui.utils.netcdf_lock import NETCDF_LOCK
            with NETCDF_LOCK:                # HDF5 is not thread-safe (netcdf_lock.py)
                context = build_mask_context(settings_file, content)
        except Exception:
            log.warning("mask context not built", exc_info=True)
        log.info("mask context built in %.1f s (%s)", time.time() - began,
                 "ok" if context is not None else "none")
        self.context = context
        self.finished.set()
        try:
            self.built.emit(token, context)
        except RuntimeError:            # the window is already gone
            log.debug("mask context finished after the window closed", exc_info=True)
