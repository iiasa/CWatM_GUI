#!/usr/bin/env python3
"""
CWatM GUI Application - Main Entry Point
A graphical user interface for the Community Water Model (CWatM) by IIASA

This application provides an intuitive interface for loading, parsing, editing,
and managing CWatM configuration files.

Usage:
    python cwatm_gui.py [settings.ini]

Requirements:
    - PySide6 (see requirements.txt for the pinned runtime stack)
"""

import logging
import os
import sys
import threading
import time

# --- Startup profiling (CWATM_GUI_STARTUP_PROFILE=1) -------------------------
# The existing timing constants below (_WARMUP_DELAY_MS etc.) were hand-tuned once
# against a guess of what startup looks like; this gives real numbers instead, so
# they (and any future "is this still fast enough" question) can be checked against
# data rather than re-guessed after every dependency added. Off by default, and the
# gui_log import/logger it needs is deferred INSIDE _profile() (not a module-level
# `log = get_logger(...)` here) so a plain, unprofiled start - GUI or the
# --run-cwatm/--forget-login child process dispatched a few lines down, which
# must stay minimal - never touches gui_log at all, exactly as before this feature.
# Always goes to gui.log at DEBUG, never the console or the CWatM output box:
# profiling must never become one more thing a user sees.
_STARTUP_PROFILE = bool(os.environ.get("CWATM_GUI_STARTUP_PROFILE"))
_T0 = time.monotonic()
_profile_log = None


def _profile(label):
    """Log a startup checkpoint, elapsed seconds since module import began."""
    global _profile_log
    if not _STARTUP_PROFILE:
        return
    try:
        if _profile_log is None:
            from src.gui.utils.gui_log import get_logger
            _profile_log = get_logger("app")
        _profile_log.debug("startup profile: %-28s %7.3fs", label, time.monotonic() - _T0)
    # B110 accepted: the optional profiler cannot log its own failure
    except Exception:  # nosec B110
        pass


_profile("module top")

# Silence the rasterio 1.5.0 x numpy 2.5 "Setting the shape on a NumPy array has
# been deprecated" spam before anything imports numpy/rasterio/cwatm, and export
# it to every child process. See src/gui/utils/warning_filters.py for the why.
# (src/ is importable here in every launch path: sys.path[0] is the script's own
# folder from source, the PYZ when frozen.)
from src.gui.utils.warning_filters import apply as _apply_warning_filters
# Disable HDF5 file locking before the first netCDF4 import - needed to read
# netCDF input over a network-mounted drive (e.g. an accli-mounted Accelerator
# project). See src/gui/utils/hdf5_locking.py for the why.
from src.gui.utils.hdf5_locking import apply as _apply_hdf5_locking_fix

_apply_warning_filters()
_apply_hdf5_locking_fix()

# =============================================================================
# Everything above the Qt import runs in the CHILD process too, so it must stay
# free of Qt and of the scientific stack (report §3.1 / §4.1).
# =============================================================================


def _splash(action, text=None):
    """Talk to the PyInstaller splash screen; no-op when not running frozen.

    The splash is touched from five places (both child-process dispatches, the two
    "loading ..." updates around the Qt import, and the close after the window is
    up). Routing them all through here keeps the "are we frozen?" test - a failed
    ``import pyi_splash`` - in one place instead of a module-global sentinel.

    action: "text" (update the caption) or "close". Returns True when a splash
    was actually present.
    """
    try:
        import pyi_splash
    except Exception:
        return False          # not running from a PyInstaller bundle
    try:
        if action == "text" and text:
            pyi_splash.update_text(text)
        elif action == "close":
            pyi_splash.close()
    # B110 accepted: cosmetic splash; runs before logging exists (also in the model child)
    except Exception:  # nosec B110
        pass
    return True


# --- Child-process dispatch (subprocess run, report §3.1) --------------------
# "CWatM_GUI.exe --run-cwatm <settings.ini>" runs ONLY the model runner and exits;
# "CWatM_GUI.exe --forget-login" runs ONLY the uninstaller's helper.
#
# Both are dispatched BEFORE any Qt import so the child process stays light. Each
# handler keeps its own imports inside itself for the same reason.

def _run_model_child(args):
    """--run-cwatm: hand off to the model runner. Returns its exit code."""
    from src.gui.utils.cwatm_model_runner import main as _model_runner_main
    return _model_runner_main(args)


def _run_forget_login_child(args):
    """--forget-login: the uninstaller asks the program to drop its stored logins."""
    from src.gui.utils.uninstall_helper import main as _forget_main
    return _forget_main(args)


_CHILD_DISPATCH = (
    ("--run-cwatm", _run_model_child),
    ("--forget-login", _run_forget_login_child),
)


def _dispatch_child_process():
    """Run and exit if this process was started as one of the child modes."""
    for flag, handler in _CHILD_DISPATCH:
        if flag in sys.argv:
            _splash("close")   # the bootloader already showed it - close it
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            sys.exit(handler(sys.argv[sys.argv.index(flag) + 1:]))


# Only as the real main script. A multiprocessing "spawn" child (CWatM starts
# MODFLOW in one) re-imports this file as "__mp_main__" with the PARENT's sys.argv,
# so an unguarded dispatch ran the whole model a second time inside that child and
# multiprocessing refused it ("start a new process before the current process has
# finished its bootstrapping phase"). freeze_support(): in a frozen exe such a child
# is this exe started with --multiprocessing-fork; it runs the child and exits here.
if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    _dispatch_child_process()
_profile("child-process dispatch checked")


def _configure_qtwebengine():
    """QtWebEngine flags. MUST run before QApplication / any QtWebEngine import.

    - --disable-gpu: GPU-accelerated QtWebEngine renders a blank page on many Windows
      setups (VMs, remote desktop, some drivers); software rendering is reliable.
    - --use-gl=angle --use-angle=swiftshader: SOFTWARE WebGL. With --disable-gpu
      alone Chromium has NO WebGL at all, and MapLibre requires WebGL - its canvas
      stays empty ("Failed to initialize WebGL"). SwiftShader is pure software, so
      the VM/RDP robustness of --disable-gpu is kept. Leaflet/Plotly 2-D views are
      unaffected.
    - --no-sandbox + QTWEBENGINE_DISABLE_SANDBOX: ONLY when the sandbox cannot work
      (web_assets.sandbox_must_be_off): Chromium refuses to launch
      QtWebEngineProcess.exe from a network path ("Can not launch QtWebEngineProcess
      from network path if sandbox is enabled") - e.g. a source run from the P:
      share. An installed exe (local disk) keeps the sandbox on: the map pages run
      JavaScript, and the sandbox is what contains a browser-engine exploit
      (security.md #2).
    """
    from src.gui.utils.web_assets import sandbox_must_be_off   # src is importable (l. 57)
    no_sandbox = sandbox_must_be_off()
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS",
                          "--disable-gpu " + ("--no-sandbox " if no_sandbox else "")
                          + "--use-gl=angle --use-angle=swiftshader")
    if no_sandbox:
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")


# Splash progress (frozen build only; §4.5). Since the §4.1 lazy imports the
# startup cost is PySide6 + the GUI modules - the scientific stack loads in the
# background after the window is up.
_splash("text", "Loading Qt ...")

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon

_profile("Qt imported")
_splash("text", "Loading user interface ...")

from src.gui.components.main_window import CWatMMainWindow
from src.gui.utils.assets import asset_path
from src.gui.utils.print_redirector import PrintRedirector
from src.gui.utils.gui_log import get_logger

log = get_logger("app")

_profile("GUI modules imported")

# Startup timings (ms). Tuned: the WebEngine pre-warm deliberately lands after the
# module warm-up so the two heavy tasks do not contend at startup.
_FOREGROUND_RETRY_MS = 300
_WARMUP_DELAY_MS = 500
_WEBENGINE_PREWARM_DELAY_MS = 1500


def _bring_to_front(window):
    """Raise the window, activate it and force it to the foreground. After the
    PyInstaller splash screen closes, the main window otherwise stays behind other
    windows and is not the active app. No-op on failure."""
    try:
        # Un-minimize only. Qt 6 rejects Qt.WindowActive in setWindowState(s)
        # ("QWindow::setWindowStates does not accept Qt::WindowActive") - it is a
        # query-only flag; activation is done by activateWindow() + the Win32
        # calls below.
        window.setWindowState(window.windowState() & ~Qt.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()
        if sys.platform == "win32":
            import ctypes
            hwnd = int(window.winId())
            user32 = ctypes.windll.user32
            # Keep a maximized window maximized: SW_SHOWMAXIMIZED (3) for a maximized
            # window, SW_RESTORE (9) otherwise. Using SW_RESTORE unconditionally
            # un-maximizes the window (that was the bug - the app opens maximized but
            # this foreground call restored it to the default 1200x800 size).
            user32.ShowWindow(hwnd, 3 if window.isMaximized() else 9)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetActiveWindow(hwnd)
    except Exception:
        log.debug("bring-to-front failed", exc_info=True)


def _set_windows_app_id():
    """Give the app its own AppUserModelID on Windows so the taskbar shows the
    CWatM icon instead of the python.exe icon. Must run before any window is
    created. No-op on other platforms or on failure."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                u"IIASA.CWatM.GUI"
            )
        except Exception:
            log.debug("setting AppUserModelID failed", exc_info=True)


_class_icons = []   # the HICONs set on the window class; kept alive for the process


def _set_windows_class_icon(window):
    """Put the CWatM icon on the Qt window CLASS as well (Windows only).

    Qt sets the icon per window (WM_SETICON), but the taskbar asks for it with a
    timed-out WM_GETICON when it creates the button - and during startup the GUI
    thread is busy, the query times out, and the shell falls back to the window
    class icon, which Qt takes from the host exe (pythonw.exe from source -> the
    Python icon). The class icon needs no message round-trip, so it is always
    right. All Qt top-level windows share that class, which is what we want.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SetClassLongPtrW.argtypes = (ctypes.c_void_p, ctypes.c_int,
                                            ctypes.c_void_p)
        user32.SetClassLongPtrW.restype = ctypes.c_void_p
        path = asset_path("cwatm_small.ico")
        if not os.path.isfile(path):
            path = asset_path("cwatm.ico")
        hwnd = ctypes.c_void_p(int(window.winId()))
        try:
            dpi = user32.GetDpiForWindow(hwnd) or 96
        except Exception:
            dpi = 96
        # (GCLP_HICON, SM_CXICON), (GCLP_HICONSM, SM_CXSMICON)
        for index, metric in ((-14, 11), (-34, 49)):
            try:
                size = user32.GetSystemMetricsForDpi(metric, dpi)
            except Exception:
                size = user32.GetSystemMetrics(metric)
            hicon = user32.LoadImageW(None, path, 1, size, size,
                                      0x10)   # IMAGE_ICON, LR_LOADFROMFILE
            if hicon:
                _class_icons.append(hicon)
                user32.SetClassLongPtrW(hwnd, index, hicon)
    except Exception:
        log.debug("setting the window class icon failed", exc_info=True)


def _close_splash():
    """Close the PyInstaller splash screen once the main window is shown."""
    _splash("text", "UI loaded")
    _splash("close")


def _warm_up_heavy_modules():
    """Import the heavy scientific stack in a background thread AFTER the window
    is shown (report §4.1): cwatm.run_cwatm (pandas/netCDF4 - first Run in
    the in-process fallback and Tools > Check Data), xarray + rasterio (Show
    Basin / Analyse > NetCDF). The user can already read/edit the settings file
    while these load; a feature used before its warm-up finishes simply blocks
    on the import as it always did."""
    def _work():
        _profile("background warm-up started")
        try:
            # pandas first: it is by far the slowest single import (its own cold
            # import dominates the stack), so front-load it while the user reads the UI.
            import pandas          # noqa: F401
            _profile("  pandas imported")
            import cwatm.run_cwatm  # noqa: F401
            _profile("  cwatm.run_cwatm imported")
            import xarray           # noqa: F401
            _profile("  xarray imported")
            import rasterio         # noqa: F401
            _profile("  rasterio imported")
            # plotly is cheap (~0.2 s) and the Analyse menu is a common path.
            import plotly.graph_objects  # noqa: F401
            _profile("background warm-up finished")
            log.debug("background warm-up finished")
            # NOT pre-warmed on purpose (report §1.3): openpyxl (~6 s) and folium
            # (~4 s) are only needed by the Excel menu and the map viewers, which
            # most sessions never open - and Python holds the GIL while executing
            # import bytecode, so ~10 s of that competes with the UI thread during
            # the first minute. Both are already lazy at their call sites, so the
            # first Excel/map click just pays the import then, exactly as it does
            # today whenever the click beats the warm-up.
        except Exception:
            log.debug("background warm-up failed", exc_info=True)
        finally:
            _WARMUP_DONE.set()
    threading.Thread(target=_work, name="warmup-imports", daemon=True).start()


_WARMUP_DONE = threading.Event()   # set by the warm-up thread (any outcome)
_PLUGIN_POLL_MS = 500
_PLUGIN_WAIT_MAX_MS = 120000       # start plugins anyway after this long


def _start_plugins_when_warm(window, waited=0):
    """Start the plugins LAST: after the window shows, after the QtWebEngine pre-warm
    and after the background warm-up has finished (plan_plugins.md) - so a slow or heavy
    plugin never delays the window, and a cold import never holds the GUI thread while a
    plugin's first call waits. Polls the warm-up's flag on the GUI thread."""
    if not _WARMUP_DONE.is_set() and waited < _PLUGIN_WAIT_MAX_MS:
        QTimer.singleShot(_PLUGIN_POLL_MS,
                          lambda: _start_plugins_when_warm(window, waited + _PLUGIN_POLL_MS))
        return
    _profile("plugins starting")
    window.start_plugins(profile=_profile)


def _prewarm_webengine(window):
    """Initialise the QtWebEngine stack once on a hidden view (report §T8).

    The first Show Basin / Analyse map / Timeseries plot otherwise pays the cost of
    loading Qt6WebEngineCore.dll (~196 MB) and spawning QtWebEngineProcess.exe. Doing
    it here on a throw-away hidden view keeps the subsystem warm so the first real map
    window opens near-instantly. Must run on the GUI thread (Qt widgets are not
    thread-safe), hence a QTimer callback rather than the warm-up thread. No-op on
    failure - the real windows still work, just without the head start.

    The throw-away view is anchored to its own invisible top-level widget, NOT to
    `window`. Embedding the first-ever QWebEngineView into an already-shown,
    already-native top-level window is a known Qt-on-Windows trigger for that
    ancestor's native HWND to be destroyed and recreated (Chromium's compositor
    needs a different backing-store setup) - with the main window that meant a
    visible flash (it disappears and reappears with a new HWND) partway through
    startup. Once construction dropped from ~6 s to well under 1 s (see the
    fast-startup fix), the flash became visible instead of settling unnoticed
    before the user's attention arrived. A separate, never-shown anchor widget
    takes that HWND churn instead - invisible either way, since it is never
    shown."""
    _profile("QtWebEngine pre-warm started")
    try:
        from PySide6.QtWidgets import QWidget
        from PySide6.QtWebEngineWidgets import QWebEngineView
        anchor = QWidget()
        anchor.setAttribute(Qt.WA_DontShowOnScreen, True)
        view = QWebEngineView(anchor)
        view.resize(0, 0)
        view.setHtml("<!doctype html><html><body></body></html>")  # html-safe: constant
        # Keep references alive so the WebEngine process is not torn down again.
        window._prewarm_webview = view
        window._prewarm_anchor = anchor
        _profile("QtWebEngine pre-warm done")
        log.debug("QtWebEngine pre-warm done")
    except Exception:
        log.debug("QtWebEngine pre-warm failed", exc_info=True)


def _err(*lines):
    """Print to stderr (i.e. dark red in the CWatM output box)."""
    for line in lines:
        print(line, file=sys.stderr)


def handle_exception(exc_type, exc_value, exc_traceback):
    """Global exception handler - prevents application termination on errors"""
    if issubclass(exc_type, KeyboardInterrupt):
        # Allow KeyboardInterrupt to propagate normally
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return

    if issubclass(exc_type, SystemExit):
        # Intercept SystemExit to prevent application termination
        code = exc_value.code if hasattr(exc_value, 'code') else 'unknown'
        error_msg = f"SYSTEM EXIT INTERCEPTED: CWatM attempted to exit with code: {code}"
        log.warning(error_msg)
        _err(error_msg,
             "Application prevented from terminating. CWatM execution stopped safely.",
             "=" * 50)
        return  # Don't propagate SystemExit

    # Log the full traceback to the GUI log file, and print it to stderr so it
    # appears in dark red in cwatminfo
    import traceback
    error_msg = f"APPLICATION ERROR: {exc_type.__name__}: {exc_value}"
    log.error(error_msg, exc_info=(exc_type, exc_value, exc_traceback))
    _err(error_msg,
         "The application encountered an error but will continue running.",
         "Full error details:")
    traceback.print_exception(exc_type, exc_value, exc_traceback, file=sys.stderr)
    _err("=" * 50)


def _install_qt_message_handler():
    """Record Qt's own messages in gui.log, with the Python stack for warnings.

    Qt prints things like "QFont::setPointSize: Point size <= 0 (-1)" or
    "QWindow::setWindowStates does not accept Qt::WindowActive" to the console with
    no hint of WHICH widget caused them, which makes them unfixable when they only
    show up on a user's machine. Logging the Python call stack alongside the
    message names the call site (when the trigger came from Python at all -
    Chromium/QtWebEngine messages arrive from C++ callbacks with an empty stack).

    The message is still written to the REAL console (``sys.__stderr__``), not to
    the redirected ``sys.stderr``, so running from a terminal looks exactly as
    before and Qt chatter never lands in the CWatM output box. Never raises: a
    message handler that throws during Qt shutdown takes the process with it.
    """
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler

    # Console lines that are the KNOWN, deliberate consequence of the QtWebEngine
    # flags this app sets in _configure_qtwebengine - Chromium complaining about
    # the very configuration we asked for:
    #   "Sandboxing disabled by user"        <- --no-sandbox (only when QtWebEngineProcess
    #                                           runs from a network share / non-Windows)
    #   "--use-gl=angle is set with          <- --disable-gpu + --use-angle=swiftshader,
    #    --disable-gpu. Expect troubles!"       i.e. software WebGL with the GPU off
    #   "GPUInfo not initialized ..."        <- no GPU process to report info, ditto
    # They are noise, not news: kept in gui.log (at DEBUG, no stack) and kept OFF the
    # console. Set CWATM_GUI_QT_VERBOSE=1 to see them again.
    expected_messages = (
        "Sandboxing disabled by user",
        "--use-gl=angle is set with --disable-gpu",
        "GPUInfo not initialized on GpuInfoUpdate",
    )
    verbose = bool(os.environ.get("CWATM_GUI_QT_VERBOSE"))

    levels = {
        QtMsgType.QtDebugMsg: logging.DEBUG,
        QtMsgType.QtInfoMsg: logging.INFO,
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }

    def _widget_context():
        """Which widgets were involved, for a warning raised inside Qt itself.

        A message from the C++ event loop has no Python frames at all (the stack
        stops at app.exec()), so the only usable clue is *what the user was on*:
        the focused widget, the widget under the mouse and the active window, each
        as "<class> objectName". Best-effort - never let diagnostics raise."""
        try:
            from PySide6.QtCore import QThread
            from PySide6.QtGui import QCursor
            from PySide6.QtWidgets import QApplication

            def _name(widget):
                if widget is None:
                    return "-"
                obj = widget.objectName()
                return f"{type(widget).__name__}{'/' + obj if obj else ''}"

            app_ = QApplication.instance()
            if app_ is None:
                return ""
            # Qt calls the message handler on whatever thread emitted the message, and
            # QtWebEngine/Chromium logs from its own threads. focusWidget/widgetAt walk
            # the widget hierarchy and call into the platform layer, which is only safe
            # on the GUI thread - off it this can fault at the C++ level, where the
            # try/except below cannot help. Diagnostics must never be the thing that
            # takes the app down, so off-thread we just say so.
            if QThread.currentThread() != app_.thread():
                return "(non-GUI thread - widget context not read)"
            return (f"focus={_name(app_.focusWidget())} "
                    f"under-mouse={_name(app_.widgetAt(QCursor.pos()))} "
                    f"active-window={_name(app_.activeWindow())}")
        except Exception:
            return ""

    def _handler(mode, context, message):
        try:
            if not verbose and any(known in message for known in expected_messages):
                log.debug("Qt (expected, see _configure_qtwebengine): %s", message)
                return
            level = levels.get(mode, logging.INFO)
            if level >= logging.WARNING:
                import traceback
                # [:-1] drops this handler's own frame
                stack = "".join(traceback.format_stack()[:-1]).rstrip()
                # Qt's own file/line/category (usually only set in a debug build,
                # but the category names the Qt component when it is there).
                where = " ".join(
                    f"{k}={v}" for k, v in (
                        ("category", getattr(context, "category", None)),
                        ("file", getattr(context, "file", None)),
                        ("line", getattr(context, "line", None)),
                        ("function", getattr(context, "function", None)))
                    if v not in (None, "", 0, "default"))
                log.log(level, "Qt: %s\n--- where --- %s\n--- widgets --- %s\n"
                               "--- Python stack ---\n%s",
                        message, where or "(no Qt context)", _widget_context() or "?",
                        stack)
            else:
                log.log(level, "Qt: %s", message)
            stream = sys.__stderr__      # None under pythonw.exe
            if stream is not None:
                stream.write(message + "\n")
                stream.flush()
        # B110 accepted: a Qt message handler must never raise (Qt aborts), and logging may be what failed
        except Exception:  # nosec B110
            pass

    qInstallMessageHandler(_handler)


def _create_app():
    """QApplication + Windows taskbar identity + colour theme + app icon."""
    # Set the Windows taskbar identity before any window exists
    _set_windows_app_id()

    # Qt's own warnings -> gui.log (with the Python stack that triggered them)
    _install_qt_message_handler()

    # Required for QtWebEngine (OpenStreetMap view in the basin viewer)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)

    app = QApplication(sys.argv)

    # Restore the saved colour mode (Configure > Mode: Normal / Dark / Mikhail)
    # BEFORE the main window is built, so every widget style is generated from
    # the right theme tokens from the start.
    from src.gui.utils import theme
    theme.load_saved_theme()
    theme.apply_app_theme(app)

    # Restore the saved GUI language (Preferences > Display > Language) BEFORE the
    # main window is built, so its menus and buttons are translated as they appear.
    from src.gui.utils import i18n
    i18n.install()

    # Application-wide icon (taskbar + all windows). Use the small multi-size icon
    # (16/32/48 px) so the taskbar renders it; fall back to cwatm.ico. Only set it
    # if it loads, so a missing file does not blank the icon embedded in the .exe.
    app_icon = QIcon(asset_path("cwatm_small.ico"))
    if app_icon.isNull():
        app_icon = QIcon(asset_path("cwatm.ico"))
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)
    return app


def _install_stdio_redirects(window):
    """Route stdout/stderr into the window's CWatM output box (I5: before show()).

    Returns the two redirectors; the caller must keep them referenced for as long
    as they are installed as sys.stdout / sys.stderr.
    """
    stdout_redirector = PrintRedirector(is_error=False)
    stderr_redirector = PrintRedirector(is_error=True)
    stdout_redirector.text_written.connect(window.append_to_cwatminfo)
    stderr_redirector.text_written.connect(window.append_to_cwatminfo)
    sys.stdout = stdout_redirector
    sys.stderr = stderr_redirector
    return stdout_redirector, stderr_redirector


def _schedule_startup_tasks(window):
    """Foreground the window, then warm the heavy stack up once the UI is idle.

    Registration order matters: the two 0 ms callbacks fire in the order they are
    queued, and _load_initial_settings must queue its own after these.
    """
    # Bring the GUI to the foreground and make it the active app once the splash
    # screen closes. Do it now and again shortly after (the splash may still be
    # closing when show() runs).
    _bring_to_front(window)
    QTimer.singleShot(0, lambda: _bring_to_front(window))
    QTimer.singleShot(_FOREGROUND_RETRY_MS, lambda: _bring_to_front(window))

    # Diagnostics: when the window stops answering, gui.log gets the stack of every thread
    # (utils/hang_watchdog.py) - the only way to see what blocks it on a user's machine.
    try:
        from src.gui.utils.hang_watchdog import HangWatchdog
        window._hang_watchdog = HangWatchdog(window)
        window._hang_watchdog.start()
    except Exception:
        log.warning("hang watchdog not started", exc_info=True)

    # Warm the heavy modules up in the background while the user reads the UI
    # (report §4.1) - keeps the first Run / Show Basin / Check Data responsive.
    QTimer.singleShot(_WARMUP_DELAY_MS, _warm_up_heavy_modules)

    # Pre-warm the QtWebEngine stack on a hidden view (report §T8) so the first
    # Show Basin / Analyse map / Timeseries plot opens without the one-off cost of
    # loading Qt6WebEngineCore.dll + spawning QtWebEngineProcess.
    QTimer.singleShot(_WEBENGINE_PREWARM_DELAY_MS,
                      lambda: _prewarm_webengine(window))

    # Plugins load last - after the pre-warm above and the background warm-up.
    QTimer.singleShot(_WEBENGINE_PREWARM_DELAY_MS + _PLUGIN_POLL_MS,
                      lambda: _start_plugins_when_warm(window))


def _initial_settings_files(window):
    """(paths, active index) of the settings files to open at startup.

    A path on the command line wins and opens a SINGLE tab (this is what enables
    Windows file association / "Open with": CWatM_GUI.exe settings.ini).
    Otherwise, if Configure > "Load previous settings at start" is ticked, **every
    tab** of the last session is reopened (the previously active one on top),
    falling back to the most recently used file for a session that predates tabs.
    """
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        return [os.path.abspath(sys.argv[1])], 0
    try:
        if window._settings.value("startup/load_previous", False, type=bool):
            paths, active = window.saved_tab_files()
            if paths:
                return paths, active
            recents = getattr(window, "_recent_files", None) or []
            prev = recents[0] if recents else None
            if prev and os.path.isfile(prev):
                return [prev], 0
    except Exception:
        log.debug("load-previous-at-start failed", exc_info=True)
    return [], 0


def _load_initial_settings(window):
    """Queue the startup settings file(s) for loading once the UI is up - one tab
    each (window.open_files_in_tabs)."""
    paths, active = _initial_settings_files(window)
    if paths:
        QTimer.singleShot(
            0, lambda p=paths, a=active: window.open_files_in_tabs(p, a))


def _maybe_open_academy(window):
    """Queue opening CWatM Academy once the UI is up, if Preferences ▸ CWatM
    Academy ▸ Enable CWatM Academy is on - queued last (after the tasks in
    _schedule_startup_tasks and any initial settings file) so it ends up on top,
    the "starts right away with an introduction" entry point."""
    try:
        from src.gui.utils import academy_progress
        if not academy_progress.is_enabled():
            return
    except Exception:
        log.debug("academy startup check failed", exc_info=True)
        return
    QTimer.singleShot(0, window.open_academy)


def _exec(app):
    """Run the Qt event loop and return the process exit code.

    EXIT-STATUS POLICY (settled 2026-07-19; this replaced the original code):

    * A clean shutdown returns 0 **silently**. The old code called ``sys.exit(0)``
      *inside* a ``try`` that caught ``SystemExit``, so every normal quit printed
      "System exit intercepted in main loop: 0" / "Application will continue
      running..." into the output box while the window was closing. That message
      described a stray exit from model code, but in practice only ever announced
      a normal quit - it is gone.
    * A non-zero code is reported **and propagated** (the caller exits with it).
      The old code printed it and fell through, so the process always exited 0 and
      no caller or script could tell that the GUI had failed.

    Genuine stray ``sys.exit()`` calls from model code are still intercepted - that
    protection lives in ``handle_exception`` (installed as ``sys.excepthook``) and
    is unaffected. Only the never-triggered second layer here was removed.
    """
    try:
        return app.exec()
    except Exception as e:
        # A crash in the event loop itself: report it, but do not take the app down
        # harder than it already is.
        _err(f"Main application loop error: {str(e)}",
             "Attempting to continue...")
        return 0


def main():
    """Main application entry point"""
    _configure_qtwebengine()
    try:
        app = _create_app()
        _profile("QApplication created")

        # Set the global exception handler BEFORE the window is built, so a failure
        # during construction is reported rather than killing the app.
        sys.excepthook = handle_exception

        window = CWatMMainWindow()
        _profile("main window constructed")
        _redirectors = _install_stdio_redirects(window)   # noqa: F841 (keep alive)
        _set_windows_class_icon(window)   # before show(): the taskbar button reads it

        window.show()
        _profile("main window shown")
        # show() only POSTS the paint request - it returns before the maximized,
        # widget-heavy window is actually drawn. Closing the splash immediately
        # here left a visible gap (splash gone, real content not painted yet,
        # Windows shows its own loading cursor in between). window.repaint()
        # forces that pending paint to happen now, synchronously, WITHOUT
        # touching the rest of the Qt event queue - deliberately not
        # app.processEvents(): that drains the whole queue, including the
        # construction-time QTimer.singleShot(0, ...) deferred gauge-in-mask
        # check (see the fast-startup note), which would pull in the heavy
        # lazy imports (xarray/rasterio/cwatm.run_cwatm) right here and stall
        # the splash close by seconds - the exact thing deferring it avoids.
        window.repaint()
        _profile("main window painted")
        _close_splash()

        _schedule_startup_tasks(window)
        _load_initial_settings(window)
        _maybe_open_academy(window)

        # This is the point the user can actually start working - everything after
        # is either already-idle event loop or the background warm-up threads/timers
        # scheduled above, which log their own checkpoints.
        _profile("entering event loop (UI usable)")

        # Run application with error protection
        exit_code = _exec(app)
        if exit_code:
            _err(f"Application exited with code: {exit_code}")
        sys.exit(exit_code)

    except Exception as e:
        # Last resort error handling
        print(f"Critical application error: {str(e)}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
