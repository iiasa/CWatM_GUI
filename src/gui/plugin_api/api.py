"""
The plugin-side API - what a CWatM GUI plugin sees. **Standard library only, no Qt.**

A plugin gets one ``PluginAPI`` object in ``start(api)``; the module is also importable as
``cwatm_plugin`` (for ``PluginError``)::

    def start(api):
        api.add_menu_item("show", "Discharge at a station", on_click=show)
        api.on("run_finished", lambda data: api.log("run done"))

    def show(api):
        files = api.list_pathout(pattern="*.nc")

Every method is one **message** to the GUI (``protocol.OPS``); a call waits - in the plugin's
own thread only - for its answer and returns the result, or raises ``PluginError`` with the
code (``bad_args``, ``permission_denied``, ``timeout``, ``failed``, ...). Arguments are
checked here before anything is sent, so a mistake raises at the plugin's own line.

Callbacks (``on_click``, ``api.on``) stay in the plugin: the GUI only sends an event
(``menu_clicked`` with the ``item_id``). They are never run nested: an event that arrives
while a call waits for its answer is kept and handled after the current callback.
"""

import collections
import itertools
import threading
import time

from . import protocol
from .protocol import PLUGIN_API, ProtocolError       # noqa: F401 - for plugins

DEFAULT_TIMEOUT = 30.0


class PluginError(Exception):
    """A call the GUI refused or that failed; ``code`` is a ``protocol.ERROR_CODES`` entry."""

    def __init__(self, code, message=""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message


class PluginAPI:
    """The ``api`` object of one plugin. Use it from the plugin's own thread."""

    def __init__(self, endpoint, plugin_id, timeout=DEFAULT_TIMEOUT):
        self._endpoint = endpoint
        self.plugin_id = plugin_id
        self.timeout = timeout
        self._ids = itertools.count(1)
        self._lock = threading.Lock()                # one call on the wire at a time
        self._backlog = collections.deque()          # events that came during a call
        self._handlers = collections.defaultdict(list)
        self._items = {}                             # item_id -> callback

    # ------------------------------------------------------------ the generic call

    def call(self, op, timeout=None, **args):
        """Send one request and wait for its answer. Returns the result or raises
        PluginError."""
        args = {k: v for k, v in args.items() if v is not None}
        with self._lock:
            req_id = next(self._ids)
            request = {"id": req_id, "op": op, "args": args}
            try:
                protocol.check_request(request)
                self._endpoint.send(request)
            except ProtocolError as exc:
                raise PluginError(exc.code, exc.message) from None
            limit = self.timeout if timeout is None else timeout
            deadline = time.monotonic() + limit
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise PluginError("timeout", f"{op}: no answer within {limit:g} s")
                try:
                    msg = self._endpoint.receive(timeout=remaining)
                except ProtocolError:
                    continue                          # an unreadable message: skip it
                if msg is None:
                    continue
                if protocol.message_kind(msg) == "answer":
                    if msg.get("id") != req_id:
                        continue                      # a late answer to a timed-out call
                    if msg.get("ok"):
                        return msg.get("result")
                    err = msg.get("error") or {}
                    raise PluginError(err.get("code", "failed"), err.get("message", ""))
                self._backlog.append(msg)             # an event: after this call

    # ------------------------------------------------------------ events

    def on(self, event, handler):
        """Call ``handler(data)`` whenever the GUI announces `event`."""
        if event not in protocol.EVENTS:
            raise ValueError(f"unknown event {event!r}; known: "
                             + ", ".join(sorted(protocol.EVENTS)))
        self._handlers[event].append(handler)

    def _dispatch(self, msg):
        """Run the callbacks for one event message (called by the runner)."""
        name, data = msg.get("event"), msg.get("data") or {}
        if name == "menu_clicked":
            callback = self._items.get(data.get("item_id"))
            if callback is not None:
                callback(self)
        elif name == "context_clicked":
            callback = self._items.get(data.get("item_id"))
            if callback is not None:
                callback(self, data.get("line"), data.get("section"))
        for handler in list(self._handlers.get(name, ())):
            handler(data)

    # ------------------------------------------------------------ menus

    def add_menu_item(self, item_id, text, on_click=None, tooltip=None):
        """An item in this plugin's sub-menu of the Plugins menu; ``on_click(api)``."""
        result = self.call("add_menu_item", item_id=item_id, text=text, tooltip=tooltip)
        if on_click is not None:
            self._items[item_id] = on_click
        return result

    def add_context_item(self, item_id, text, on_click=None):
        """An item in the settings editor's right-click menu;
        ``on_click(api, line, section)``."""
        result = self.call("add_context_item", item_id=item_id, text=text)
        if on_click is not None:
            self._items[item_id] = on_click
        return result

    def remove_item(self, item_id):
        self._items.pop(item_id, None)
        return self.call("remove_item", item_id=item_id)

    # ------------------------------------------------------------ read

    def get_state(self):
        return self.call("get_state")

    def get_value(self, key, section=None):
        return self.call("get_value", key=key, section=section)

    def get_settings(self, section=None):
        return self.call("get_settings", section=section)

    def list_pathout(self, pattern=None, subfolder=None):
        return self.call("list_pathout", pattern=pattern, subfolder=subfolder)

    def read_output(self, path, max_rows=None, start=None):
        """Up to `max_rows` (≤ 2000) lines of a text result from line `start` (0-based) -
        call again with ``start += len(lines)`` until ``lines_total`` - or a NetCDF
        summary."""
        return self.call("read_output", path=path, max_rows=max_rows, start=start)

    # ------------------------------------------------------------ write, show, run

    def set_value(self, key, value, section=None):
        return self.call("set_value", key=key, value=value, section=section)

    def show_message(self, text, title=None, level=None):
        return self.call("show_message", text=text, title=title, level=level)

    def show_table(self, title, columns, rows):
        return self.call("show_table", title=title, columns=columns, rows=rows)

    def show_text(self, title, text, markdown=False):
        return self.call("show_text", title=title, text=text, markdown=markdown)

    def show_tip(self, text):
        """A short tip in the mascot's speech bubble (the user's animal), plain text."""
        return self.call("show_tip", text=text)

    def open_viewer(self, viewer, path=None):
        return self.call("open_viewer", viewer=viewer, path=path)

    def choose_file(self, title=None, file_filter=None, folder=None, timeout=900):
        """Ask the user for one existing file (a file dialog that opens in `folder`,
        default PathOut) and
        return its path, or ``""`` when cancelled. `file_filter`: e.g.
        ``"NetCDF files (*.nc *.nc4)"``. Waits up to `timeout` s."""
        return self.call("choose_file", timeout=timeout, title=title,
                         file_filter=file_filter, folder=folder)["path"]

    def save_address(self, folder):
        """The address a page opened with ``open_viewer("browser", ...)`` can save a file at,
        while the GUI runs. In the page: ``fetch(address + "/ask", {method: "POST", body:
        "name.mp4"})`` shows a normal save window in `folder` and answers ``{id, name,
        folder}`` (``id`` "" = cancelled); then ``fetch(address + "/put/" + id, {method:
        "POST", body: blob})`` writes the file (a blob without a type)."""
        return self.call("save_address", folder=folder)["address"]

    def log(self, text):
        return self.call("log", text=str(text))

    def plugin_running(self, plugin_id):
        """Whether the plugin `plugin_id` is turned on and running: ``{"running": bool}``."""
        return self.call("plugin_running", plugin_id=plugin_id)

    def render_figure(self, figure, width=800, height=400, dpi=192, timeout=90):
        """A Plotly figure as PNG bytes, drawn by the GUI's plotly.js (no kaleido needed).
        `figure`: a ``plotly.graph_objects.Figure``, its dict, or its JSON text; `width`,
        `height`: CSS pixels, 96 per inch (800 is about 21 cm); `dpi`: the resolution of
        the image, 48-600 (192 = twice the screen's). Returns the PNG's bytes."""
        if hasattr(figure, "to_json"):
            figure = figure.to_json()
        elif isinstance(figure, dict):
            import json
            figure = json.dumps(figure)
        result = self.call("render_figure", timeout=timeout, figure=figure,
                           width=int(width), height=int(height), dpi=int(dpi))
        import base64
        return base64.b64decode(result["png"])

    def run_cwatm(self):
        return self.call("run_cwatm")

    def run_status(self):
        return self.call("run_status")
