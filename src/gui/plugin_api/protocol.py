"""
The plugin protocol - the contract between the CWatM GUI and every plugin.

**Standard library only, no Qt, no GUI import**: the GUI imports it, the plugin-side API
imports it, and later a plugin running in its own process (``CWatM_model.exe --plugin``,
no Qt there) imports it too. See ``plan_plugins.md`` for the whole design.

A plugin talks to the GUI **only through messages** - one JSON object each:

- request  (plugin -> GUI): ``{"id": 7, "op": "get_value", "args": {"key": "StepStart"}}``
- answer   (GUI -> plugin): ``{"id": 7, "ok": true, "result": ...}`` or
  ``{"id": 7, "ok": false, "error": {"code": "...", "message": "..."}}``
- event    (GUI -> plugin): ``{"event": "run_finished", "data": {...}}``

Every message goes through ``encode``/``decode`` even in-process, so a plugin that passes a
Python object (a function, a numpy array) fails at once - not later, when it moves into its
own process.

``OPS`` is the one list of what a plugin may ask; the GUI's host has exactly one handler per
entry (tied together by a test once the host exists). ``EVENTS`` is what the GUI announces.
"""

import json
import re
from datetime import date

PLUGIN_API = 1                       # the API version this GUI speaks
SUPPORTED_APIS = frozenset({1})      # plugin_api values a manifest may ask for
PROTOCOL = 1                         # the message envelope; bump only when it changes
MAX_MESSAGE = 4 * 1024 * 1024        # bytes of one encoded message

PERMISSIONS = frozenset({"read_settings", "write_settings", "read_outputs", "run"})

ERROR_CODES = frozenset({
    "bad_message",        # not JSON / not an object / not the right kind of message
    "unknown_op",         # op not in OPS
    "bad_args",           # missing, wrong-typed or unknown argument
    "permission_denied",  # the manifest does not grant the op's permission
    "too_large",          # over MAX_MESSAGE
    "timeout",            # no answer in time (raised on the plugin side)
    "failed",             # the handler raised; the message carries its text
    "incompatible",       # the plugin needs another PLUGIN_API / a newer GUI
    "bad_manifest",       # plugin.json is not valid
})


class ProtocolError(Exception):
    """A message or manifest that breaks the contract; ``code`` is one of ERROR_CODES."""

    def __init__(self, code, message=""):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code {code!r}")
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- the op list
# Argument types: "str" (non-empty unless noted), "text" (any string, may be empty), "int",
# "bool", "str_list" (list of strings), "rows" (list of lists of JSON scalars).
# A name ending in "?" is optional.

def _op(args=None, permission=None, changes=False):
    return {"args": dict(args or {}), "permission": permission, "changes": changes}


OPS = {
    # menus - the plugin's own sub-menu in the top-level Plugins menu, the editor right-click
    "add_menu_item": _op({"item_id": "str", "text": "str", "tooltip?": "text"}),
    "add_context_item": _op({"item_id": "str", "text": "str"}),
    "remove_item": _op({"item_id": "str"}),
    # read
    "get_state": _op(permission="read_settings"),
    "get_value": _op({"key": "str", "section?": "str"}, "read_settings"),
    "get_settings": _op({"section?": "str"}, "read_settings"),
    "list_pathout": _op({"pattern?": "str", "subfolder?": "str"}, "read_outputs"),
    "read_output": _op({"path": "str", "max_rows?": "int", "start?": "int"},
                       "read_outputs"),
    # write
    "set_value": _op({"key": "str", "value": "text", "section?": "str"},
                     "write_settings", changes=True),
    # show
    "show_message": _op({"text": "text", "title?": "text", "level?": "str"}),
    "show_table": _op({"title": "text", "columns": "str_list", "rows": "rows"}),
    "show_text": _op({"title": "text", "text": "text", "markdown?": "bool"}),
    "show_tip": _op({"text": "str"}),
    "open_viewer": _op({"viewer": "str", "path?": "str"}, "read_outputs"),
    "log": _op({"text": "text"}),
    # ask - the user picks one existing file, anywhere ("" = cancelled)
    "choose_file": _op({"title?": "text", "file_filter?": "text", "folder?": "text"},
                       "read_outputs"),
    # save - where a page of the plugin in the web browser can save a file through the GUI
    "save_address": _op({"folder": "str"}, "read_outputs"),
    # other plugins - whether one is turned on and running
    "plugin_running": _op({"plugin_id": "str"}),
    # draw - a Plotly figure (its JSON) as a PNG, with the GUI's plotly.js
    "render_figure": _op({"figure": "str", "width": "int", "height": "int", "dpi?": "int"}),
    # run
    "run_cwatm": _op(permission="run", changes=True),
    "run_status": _op(permission="run"),
}

# values an argument may take, where the set is closed
ARG_CHOICES = {
    ("show_message", "level"): frozenset({"info", "warning"}),
    ("open_viewer", "viewer"): frozenset({"timeseries", "netcdf", "watercycle",
                                          "flowdiagram", "basin", "output_explorer",
                                          "browser", "document"}),
}

# what the GUI announces; the data keys every event carries
EVENTS = {
    "settings_loaded": ("path",),
    "settings_saved": ("path",),
    "run_started": ("settings",),
    "run_finished": ("success", "pathout"),
    "menu_clicked": ("item_id",),
    "context_clicked": ("item_id", "line", "section"),
    "gui_closing": (),
}

_SCALARS = (str, int, float, bool, type(None))
ITEM_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _type_ok(kind, value):
    if kind == "str":
        return isinstance(value, str) and value.strip() != ""
    if kind == "text":
        return isinstance(value, str)
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "str_list":
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if kind == "rows":
        return isinstance(value, list) and all(
            isinstance(r, list) and all(isinstance(c, _SCALARS) for c in r) for r in value)
    raise ValueError(f"unknown argument type {kind!r}")


# --------------------------------------------------------------------------- encoding
def encode(msg):
    """One message as JSON text. Refuses what JSON cannot carry and what is too large."""
    if not isinstance(msg, dict):
        raise ProtocolError("bad_message", "a message is a JSON object")
    try:
        text = json.dumps(msg, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ProtocolError("bad_message", f"not JSON: {exc}") from None
    if len(text.encode("utf-8")) > MAX_MESSAGE:
        raise ProtocolError("too_large", f"over {MAX_MESSAGE} bytes")
    return text


def decode(text):
    """A message from JSON text (a dict), or ProtocolError."""
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            raise ProtocolError("bad_message", "not UTF-8") from None
    if not isinstance(text, str):
        raise ProtocolError("bad_message", "a message is text")
    if len(text.encode("utf-8")) > MAX_MESSAGE:
        raise ProtocolError("too_large", f"over {MAX_MESSAGE} bytes")
    try:
        msg = json.loads(text)
    except ValueError as exc:
        raise ProtocolError("bad_message", f"not JSON: {exc}") from None
    if not isinstance(msg, dict):
        raise ProtocolError("bad_message", "a message is a JSON object")
    return msg


def roundtrip(msg):
    """``decode(encode(msg))`` - what the in-process transport does with every message."""
    return decode(encode(msg))


# --------------------------------------------------------------------------- requests
def _valid_id(value):
    return (isinstance(value, int) and not isinstance(value, bool)) or \
        (isinstance(value, str) and 0 < len(value) <= 64)


def check_request(msg):
    """``(id, op, args)`` of a valid request - args cleaned to the op's own arguments -
    else ProtocolError (bad_message / unknown_op / bad_args)."""
    if not isinstance(msg, dict) or set(msg) - {"id", "op", "args"}:
        raise ProtocolError("bad_message", "a request has id, op and args only")
    req_id = msg.get("id")
    if not _valid_id(req_id):
        raise ProtocolError("bad_message", "id must be an integer or a short string")
    op = msg.get("op")
    if not isinstance(op, str) or op not in OPS:
        raise ProtocolError("unknown_op", f"unknown op {op!r}")
    args = msg.get("args", {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ProtocolError("bad_args", "args must be an object")
    spec = OPS[op]["args"]
    names = {n.rstrip("?"): (kind, not n.endswith("?")) for n, kind in spec.items()}
    extra = set(args) - set(names)
    if extra:
        raise ProtocolError("bad_args", f"{op}: unknown argument(s) {', '.join(sorted(extra))}")
    clean = {}
    for name, (kind, required) in names.items():
        if name not in args or args[name] is None:
            if required:
                raise ProtocolError("bad_args", f"{op}: missing argument {name!r}")
            continue
        value = args[name]
        if not _type_ok(kind, value):
            raise ProtocolError("bad_args", f"{op}: {name!r} must be {kind}")
        choices = ARG_CHOICES.get((op, name))
        if choices is not None and value not in choices:
            raise ProtocolError("bad_args",
                                f"{op}: {name!r} must be one of {', '.join(sorted(choices))}")
        if name == "item_id" and not ITEM_ID_RE.match(value):
            raise ProtocolError("bad_args", f"{op}: item_id may hold letters, digits, _ . -")
        clean[name] = value
    return req_id, op, clean


def check_permission(op, granted):
    """None if the plugin's granted permissions allow ``op``, else ProtocolError."""
    if op not in OPS:
        raise ProtocolError("unknown_op", f"unknown op {op!r}")
    needed = OPS[op]["permission"]
    if needed and needed not in set(granted or ()):
        raise ProtocolError("permission_denied", f"{op} needs the permission {needed!r}")


# --------------------------------------------------------------------------- answers, events
def make_answer(req_id, result=None):
    return {"id": req_id, "ok": True, "result": result}


def make_error(req_id, code, message=""):
    if code not in ERROR_CODES:
        raise ValueError(f"unknown error code {code!r}")
    return {"id": req_id, "ok": False, "error": {"code": code, "message": str(message)}}


def error_from(req_id, exc):
    """An error answer for any exception a handler raised."""
    if isinstance(exc, ProtocolError):
        return make_error(req_id, exc.code, exc.message)
    return make_error(req_id, "failed", f"{type(exc).__name__}: {exc}")


def make_event(name, data=None):
    """An event with exactly the data keys ``EVENTS`` names for it."""
    if name not in EVENTS:
        raise ValueError(f"unknown event {name!r}")
    data = dict(data or {})
    missing = [k for k in EVENTS[name] if k not in data]
    extra = [k for k in data if k not in EVENTS[name]]
    if missing or extra:
        raise ValueError(f"event {name}: missing {missing}, unknown {extra}")
    return {"event": name, "data": data}


def message_kind(msg):
    """'request' / 'answer' / 'event' / 'internal' - the kind of a decoded message,
    else ProtocolError."""
    if isinstance(msg, dict):
        if "op" in msg:
            return "request"
        if "ok" in msg and "id" in msg:
            return "answer"
        if "event" in msg:
            return "event"
        if "internal" in msg:
            return "internal"
    raise ProtocolError("bad_message", "neither request, answer, event nor internal")


# --------------------------------------------------------------------------- internal
# Between the plugin runner and the GUI's host only - never used by plugin code.
INTERNAL = {
    "_hello": ("plugin_id", "plugin_api"),           # runner -> host: the plugin started
    "_error": ("plugin_id", "where", "message", "traceback"),   # runner -> host
    "_stopped": ("plugin_id",),                      # runner -> host: the thread ends
    "_stop": (),                                     # host -> runner: please end
}


def make_internal(name, data=None):
    """An internal message with exactly the data keys ``INTERNAL`` names for it."""
    if name not in INTERNAL:
        raise ValueError(f"unknown internal message {name!r}")
    data = dict(data or {})
    missing = [k for k in INTERNAL[name] if k not in data]
    extra = [k for k in data if k not in INTERNAL[name]]
    if missing or extra:
        raise ValueError(f"internal {name}: missing {missing}, unknown {extra}")
    return {"internal": name, "data": data}


# --------------------------------------------------------------------------- manifests
PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")     # also the plugin's folder name
ENTRY_RE = re.compile(r"^[A-Za-z0-9_]+\.py$")             # a file in the plugin folder
_MANIFEST_KEYS = {"id", "name", "version", "author", "description", "plugin_api",
                  "min_gui", "entry", "permissions", "created", "updated"}
_REQUIRED = ("id", "name", "version", "plugin_api", "entry")


def _is_date(text):
    try:
        return isinstance(text, str) and len(text) == 10 and bool(date.fromisoformat(text))
    except ValueError:
        return False


def version_tuple(text):
    """``"1.15.c"`` -> ``(1, 15)``: the numeric X.YZ part; the build letter is ignored."""
    parts = []
    for piece in str(text).strip().split("."):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    if not parts:
        raise ValueError(f"not a version: {text!r}")
    return tuple(parts)


def check_manifest(data, gui_version=None):
    """A cleaned ``plugin.json`` (all keys present, defaults filled in), else ProtocolError
    with ``bad_manifest`` (wrong content) or ``incompatible`` (another API / newer GUI)."""
    if not isinstance(data, dict):
        raise ProtocolError("bad_manifest", "plugin.json must hold a JSON object")
    extra = set(data) - _MANIFEST_KEYS
    if extra:
        raise ProtocolError("bad_manifest", f"unknown key(s) {', '.join(sorted(extra))}")
    for key in _REQUIRED:
        if key not in data:
            raise ProtocolError("bad_manifest", f"missing {key!r}")
    pid = data["id"]
    if not isinstance(pid, str) or not PLUGIN_ID_RE.match(pid):
        raise ProtocolError("bad_manifest",
                            "id: 2-40 characters, lowercase letters, digits and _, "
                            "starting with a letter")
    for key in ("name", "version"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ProtocolError("bad_manifest", f"{key} must be a non-empty string")
    for key in ("author", "description"):
        if key in data and not isinstance(data[key], str):
            raise ProtocolError("bad_manifest", f"{key} must be a string")
    for key in ("created", "updated"):
        if data.get(key) and not _is_date(data[key]):
            raise ProtocolError("bad_manifest", f"{key} must be a date like 2026-12-31")
    entry = data["entry"]
    if not isinstance(entry, str) or not ENTRY_RE.match(entry):
        raise ProtocolError("bad_manifest", "entry must be a .py file name in the plugin "
                                            "folder (no path)")
    perms = data.get("permissions", [])
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        raise ProtocolError("bad_manifest", "permissions must be a list of names")
    unknown = set(perms) - PERMISSIONS
    if unknown:
        raise ProtocolError("bad_manifest", f"unknown permission(s) {', '.join(sorted(unknown))}")
    api = data["plugin_api"]
    if not isinstance(api, int) or isinstance(api, bool):
        raise ProtocolError("bad_manifest", "plugin_api must be an integer")
    if api not in SUPPORTED_APIS:
        raise ProtocolError("incompatible",
                            f"needs plugin API {api}; this GUI speaks {PLUGIN_API}")
    min_gui = data.get("min_gui")
    if min_gui is not None:
        try:
            needed = version_tuple(min_gui)
        except ValueError:
            raise ProtocolError("bad_manifest", f"min_gui is not a version: {min_gui!r}") \
                from None
        if gui_version is not None and version_tuple(gui_version) < needed:
            raise ProtocolError("incompatible",
                                f"needs CWatM GUI {min_gui} or newer (this is {gui_version})")
    return {"id": pid, "name": data["name"].strip(), "version": data["version"].strip(),
            "author": data.get("author", "").strip(),
            "description": data.get("description", "").strip(),
            "plugin_api": api, "min_gui": min_gui, "entry": entry,
            "permissions": sorted(set(perms)),
            "created": data.get("created") or "", "updated": data.get("updated") or ""}
