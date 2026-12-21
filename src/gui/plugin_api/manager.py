"""
Finds the plugins, keeps their on/off state and starts the enabled ones (plan_plugins.md,
step 5). One ``PluginManager`` per main window, created **only after the window shows and
the background warm-up has finished** (``cwatm_gui._start_plugins_when_warm`` ->
``CWatMMainWindow.start_plugins``) - so constructing the window imports nothing of the
plugin framework.

Two folders (``plugin_folders``):

- **built-in**: ``src/gui/plugins/`` from source, ``_internal/plugins/`` in the frozen exe
  (copied there as data by the spec, never into the PYZ) - **enabled** unless the user
  turned one off;
- **installed**: ``%LOCALAPPDATA%\\CWatM_GUI\\plugins\\`` - **disabled** until the user
  turns it on.

Each sub-folder with a ``plugin.json`` is a candidate. The scan reads only those JSON files
(``protocol.check_manifest``) - no plugin code runs before a plugin is started. The same id
in both folders: the built-in one wins, the installed one is listed as ``conflict``.

The on/off choice is stored as ``plugins/enabled/<id>`` (only a choice the user made; no
entry = the folder's default). A plugin the host disabled after errors stays off for this
session only.
"""

import json
import logging
import os
import sys
import tempfile

from . import protocol

_log = logging.getLogger("cwatm_gui.plugins")

BUILT_IN = "built-in"
INSTALLED = "installed"
MANIFEST = "plugin.json"
MAX_MANIFEST = 64 * 1024


def builtin_folder():
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return os.path.join(meipass, "plugins")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "plugins")


def user_folder():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "CWatM_GUI", "plugins")


def plugin_folders():
    """``[(source, folder)]`` in priority order."""
    return [(BUILT_IN, builtin_folder()), (INSTALLED, user_folder())]


class PluginInfo:
    """One plugin folder as the scan found it."""

    def __init__(self, folder, source, manifest=None, problem="", problem_code=""):
        self.folder = folder
        self.source = source
        self.manifest = manifest
        self.problem = problem                 # why it cannot run ("" = it can)
        self.problem_code = problem_code       # bad_manifest | incompatible | conflict
        self.plugin_id = manifest["id"] if manifest else os.path.basename(folder)
        self._raw_name = "" if manifest else _raw_name(folder)

    @property
    def name(self):
        """The manifest's name - for a plugin that cannot run, still the name its
        plugin.json gives where it can be read, else the folder name."""
        if self.manifest:
            return self.manifest["name"]
        return self._raw_name or self.plugin_id

    @property
    def runnable(self):
        return self.manifest is not None and not self.problem


def _raw_name(folder):
    """The ``name`` of a plugin.json that failed the check, if it has a usable one."""
    try:
        path = os.path.join(folder, MANIFEST)
        if os.path.getsize(path) > MAX_MANIFEST:
            return ""
        with open(path, encoding="utf-8") as f:
            name = json.load(f).get("name")
        return name.strip()[:80] if isinstance(name, str) else ""
    except (OSError, ValueError, AttributeError):
        return ""


def read_manifest(folder, gui_version=None):
    """The checked manifest of one plugin folder, else ProtocolError."""
    path = os.path.join(folder, MANIFEST)
    try:
        if os.path.getsize(path) > MAX_MANIFEST:
            raise protocol.ProtocolError("bad_manifest", "plugin.json is too large")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except protocol.ProtocolError:
        raise
    except (OSError, ValueError) as exc:
        raise protocol.ProtocolError("bad_manifest",
                                     f"plugin.json cannot be read: {exc}") from None
    manifest = protocol.check_manifest(data, gui_version)
    if manifest["id"] != os.path.basename(os.path.normpath(folder)):
        raise protocol.ProtocolError(
            "bad_manifest", f"the folder must be named like the id ({manifest['id']})")
    if not os.path.isfile(os.path.join(folder, manifest["entry"])):
        raise protocol.ProtocolError("bad_manifest", f"{manifest['entry']} is missing")
    return manifest


def scan(folders=None, gui_version=None):
    """Every plugin folder found, as ``PluginInfo``, built-in first then by id."""
    found, seen = [], {}
    for source, root in (folders if folders is not None else plugin_folders()):
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            folder = os.path.join(root, name)
            if not os.path.isfile(os.path.join(folder, MANIFEST)):
                continue
            try:
                info = PluginInfo(folder, source, read_manifest(folder, gui_version))
            except protocol.ProtocolError as exc:
                info = PluginInfo(folder, source, None, exc.message, exc.code)
            if info.manifest is not None:
                first = seen.get(info.plugin_id)
                if first is not None:
                    info.problem = f"the same id as the {first.source} plugin in {first.folder}"
                    info.problem_code = "conflict"
                else:
                    seen[info.plugin_id] = info
            found.append(info)
    return found


class PluginManager:
    """Finds, switches and starts the plugins of one main window."""

    def __init__(self, mw, settings, folders=None, gui_version=None, profile=None,
                 host=None):
        from .host import PluginHost                     # Qt - only now
        if gui_version is None:
            from src.gui import __version__ as gui_version
        self.mw = mw
        self.settings = settings
        self.folders = folders
        self.gui_version = gui_version
        self.profile = profile or (lambda label: None)
        self.host = host or PluginHost(mw)
        self.plugins = []
        self.rescan()

    # ------------------------------------------------------------ finding

    def rescan(self):
        self.plugins = scan(self.folders, self.gui_version)
        return self.plugins

    def info(self, plugin_id):
        """The runnable plugin with this id (built-in wins), else None."""
        for p in self.plugins:
            if p.plugin_id == plugin_id and p.runnable:
                return p
        return None

    # ------------------------------------------------------------ on / off

    def _key(self, plugin_id):
        return f"plugins/enabled/{plugin_id}"

    def is_enabled(self, plugin_id):
        p = self.info(plugin_id)
        if p is None:
            return False
        stored = self.settings.value(self._key(plugin_id), None)
        if stored is None:
            return p.source == BUILT_IN
        return str(stored).lower() in ("true", "1", "yes")

    def set_enabled(self, plugin_id, on):
        """Remember the user's choice and start / stop the plugin at once."""
        p = self.info(plugin_id)
        if p is None:
            raise KeyError(plugin_id)
        self.settings.setValue(self._key(plugin_id), bool(on))
        if on:
            self._start(p)
        else:
            self.host.stop_plugin(plugin_id)

    def status(self, plugin_id_or_info):
        """running | starting | stopping | stopped | error | disabled | bad_manifest |
        incompatible | conflict - for the Plugins window."""
        p = plugin_id_or_info
        if isinstance(p, str):
            p = next((i for i in self.plugins if i.plugin_id == p), None)
            if p is None:
                return "missing"
        if not p.runnable:
            return p.problem_code or "bad_manifest"
        session = self.host.sessions.get(p.plugin_id)
        if session is not None and session.folder == p.folder \
                and session.status != "stopped":
            return session.status
        return "enabled" if self.is_enabled(p.plugin_id) else "disabled"

    # ------------------------------------------------------------ running

    def _start(self, p):
        session = self.host.sessions.get(p.plugin_id)
        if session is not None and session.status in ("starting", "running", "stopping"):
            return session
        session = self.host.start_plugin(p.manifest, p.folder, source=p.source)
        self.profile(f"plugin {p.plugin_id} started")
        return session

    def start_enabled(self):
        """Start every enabled plugin, one after another (each in its own thread)."""
        started = []
        for p in self.plugins:
            if p.runnable and self.is_enabled(p.plugin_id):
                try:
                    started.append(self._start(p))
                except Exception as exc:
                    self.host._note(f"[{p.name}] not started: {exc}", True)
        self.profile(f"plugins started: {len(started)}")
        return started

    def stop_all(self):
        for pid in list(self.host.sessions):
            self.host.stop_plugin(pid)

    def running(self):
        return [s for s in self.host.sessions.values()
                if s.status in ("starting", "running", "stopping")]

    def reload(self):
        """Stop all, scan again, start the enabled ones once the old threads ended
        (``_stopped`` arrives on the GUI thread)."""
        self.stop_all()
        self.rescan()
        self._start_when_stopped(attempts=50)

    def _start_when_stopped(self, attempts):
        from PySide6.QtCore import QTimer
        if self.running() and attempts > 0:
            QTimer.singleShot(100, lambda: self._start_when_stopped(attempts - 1))
            return
        self.start_enabled()

    # ------------------------------------------------------------ install / uninstall

    def user_root(self):
        """The folder plugins are installed into."""
        for source, root in (self.folders if self.folders is not None else plugin_folders()):
            if source == INSTALLED:
                return root
        return user_folder()

    def builtin_ids(self):
        return {p.plugin_id for p in self.plugins if p.source == BUILT_IN and p.manifest}

    def stop_and_wait(self, plugin_id, timeout=None):
        """Stop a plugin and wait until its thread has ended (its files are then free).
        Pumps the GUI's events briefly so the host sees ``_stopped``."""
        session = self.host.sessions.get(plugin_id)
        if session is None or session.status in ("stopped", "error") \
                and session.runner.finished.is_set():
            return
        self.host.stop_plugin(plugin_id)
        limit = timeout if timeout is not None else session.runner.stop_timeout + 2
        session.runner.finished.wait(limit)
        try:
            from PySide6.QtCore import QCoreApplication
            QCoreApplication.processEvents()   # the host reads _stopped
        except Exception:
            _log.debug("events not processed after stopping %s", plugin_id, exc_info=True)

    def inspect(self, path):
        """The checked package in a zip (``installer.Package``), else InstallError."""
        from . import installer
        return installer.inspect_zip(path, self.gui_version, self.builtin_ids())

    def installed_version(self, plugin_id):
        from . import installer
        return installer.installed_version(self.user_root(), plugin_id)

    def install(self, package):
        """Install (or update) a checked package. A new plugin starts **off**; an update
        keeps the user's choice and is restarted when it was on. Returns its PluginInfo."""
        from . import installer
        pid = package.plugin_id
        self.stop_and_wait(pid)
        installer.install(package, self.user_root())
        self.rescan()
        info = self.info(pid)
        if info is not None and self.is_enabled(pid):
            self._start(info)
        return info

    def uninstall(self, plugin_id):
        """Stop and delete an installed plugin, and forget its on/off choice."""
        from . import installer
        info = next((p for p in self.plugins if p.plugin_id == plugin_id
                     and p.source == INSTALLED), None)
        if info is None:
            raise installer.InstallError("only a plugin you installed yourself can be "
                                         "uninstalled")
        if self.info(plugin_id) is info:
            self.stop_and_wait(plugin_id)
        installer.uninstall(info.folder, self.user_root())
        try:
            self.settings.remove(self._key(plugin_id))
        except AttributeError:
            self.settings.pop(self._key(plugin_id), None)
        self.rescan()

    # ------------------------------------------------------------ GUI events

    def broadcast(self, event, data):
        self.host.broadcast(event, data)

    def shutdown(self):
        """The GUI closes: ``gui_closing`` to every plugin, then stop them all."""
        self.host.shutdown()
