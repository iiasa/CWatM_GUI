"""
Runs one plugin - **standard library only, no Qt**.

``PluginRunner`` loads the plugin's entry file **by path** (module name
``cwatm_plugin_<id>``, never ``src.gui.plugins.<id>``, so two plugins cannot collide and the
build does not pack plugins into the PYZ), runs ``start(api)`` and then the plugin's message
loop in **its own daemon thread** (a daemon, so a plugin never keeps the GUI from closing).

Messages to the host besides the plugin's own requests (``protocol.INTERNAL``):
``_hello`` once started, ``_error`` for every exception in the plugin (load, ``start``, a
callback, ``stop``) - the thread keeps going after a failed callback - and ``_stopped`` at
the end. The host ends a plugin with ``_stop``; ``stop()`` then gets ``stop_timeout``
seconds, a plugin that hangs there is abandoned.
"""

import importlib.util
import logging
import os
import sys
import threading
import traceback

from . import api as api_module
from . import protocol

_log = logging.getLogger("cwatm_gui.plugins")   # stdlib logging: no Qt / gui_log here
POLL = 0.2          # seconds the loop waits for a message before looking again


def _register_alias():
    """``import cwatm_plugin`` gives the plugin-side API module."""
    sys.modules.setdefault("cwatm_plugin", api_module)


class PluginRunner:
    """One plugin: its folder, its manifest (``protocol.check_manifest`` output), the
    plugin end of its transport."""

    def __init__(self, manifest, folder, endpoint, stop_timeout=5.0,
                 call_timeout=api_module.DEFAULT_TIMEOUT):
        self.manifest = manifest
        self.plugin_id = manifest["id"]
        self.folder = folder
        self.endpoint = endpoint
        self.stop_timeout = stop_timeout
        self.api = api_module.PluginAPI(endpoint, self.plugin_id, timeout=call_timeout)
        self.module = None
        self.thread = None
        self.finished = threading.Event()

    # ------------------------------------------------------------ lifetime

    def start(self):
        self.thread = threading.Thread(target=self._main, daemon=True,
                                       name=f"plugin-{self.plugin_id}")
        self.thread.start()
        return self.thread

    def _main(self):
        try:
            self._send(protocol.make_internal("_hello", {
                "plugin_id": self.plugin_id, "plugin_api": protocol.PLUGIN_API}))
            if self._load() and self._guarded("start", self._call_start):
                self._loop()
            self._stop_plugin()
        finally:
            self._send(protocol.make_internal("_stopped", {"plugin_id": self.plugin_id}))
            self.finished.set()

    def _call_start(self):
        start = getattr(self.module, "start", None)
        if not callable(start):
            raise AttributeError(f"{self.manifest['entry']} has no start(api) function")
        start(self.api)
        return True

    def _loop(self):
        while True:
            if self.api._backlog:
                msg = self.api._backlog.popleft()
            else:
                try:
                    msg = self.endpoint.receive(timeout=POLL)
                except protocol.ProtocolError:
                    continue
                if msg is None:
                    continue
            kind = protocol.message_kind(msg)
            if kind == "internal" and msg.get("internal") == "_stop":
                return
            if kind == "event":
                self._guarded(f"event {msg.get('event')}", self.api._dispatch, msg)
            # an answer here belongs to a call that timed out: dropped

    def _stop_plugin(self):
        stop = getattr(self.module, "stop", None) if self.module is not None else None
        if not callable(stop):
            return
        helper = threading.Thread(target=self._guarded, args=("stop", stop),
                                  daemon=True, name=f"plugin-{self.plugin_id}-stop")
        helper.start()
        helper.join(self.stop_timeout)
        if helper.is_alive():
            self._report("stop", f"stop() did not return within {self.stop_timeout:g} s "
                                 "- the plugin was abandoned", "")

    # ------------------------------------------------------------ loading

    def _load(self):
        """Import the entry file by path; False (and an ``_error``) when it fails."""
        _register_alias()
        path = os.path.join(self.folder, self.manifest["entry"])
        try:
            vendor = os.path.join(self.folder, "vendor")
            if os.path.isdir(vendor) and vendor not in sys.path:
                sys.path.append(vendor)
            name = f"cwatm_plugin_{self.plugin_id}"
            spec = importlib.util.spec_from_file_location(name, path)
            if spec is None or spec.loader is None:
                raise ImportError(f"cannot load {path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            sys.modules[name] = module
            self.module = module
            return True
        except Exception as exc:
            self._report("load", f"{type(exc).__name__}: {exc}", traceback.format_exc())
            return False

    # ------------------------------------------------------------ errors

    def _guarded(self, where, fn, *args):
        """``fn(*args)``; an exception is reported as ``_error`` and None returned."""
        try:
            result = fn(*args)
            return True if result is None else result
        except Exception as exc:
            self._report(where, f"{type(exc).__name__}: {exc}", traceback.format_exc())
            return None

    def _report(self, where, message, trace):
        self._send(protocol.make_internal("_error", {
            "plugin_id": self.plugin_id, "where": where, "message": message,
            "traceback": trace[-8000:]}))

    def _send(self, msg):
        try:
            self.endpoint.send(msg)
        except protocol.ProtocolError:
            _log.warning("plugin %s: message not sent", self.plugin_id, exc_info=True)
