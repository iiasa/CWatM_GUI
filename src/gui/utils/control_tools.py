"""
Claude control of the GUI - the part shared by the GUI and the MCP bridge.

**No Qt, standard library only**: the MCP bridge (``mcp_bridge.py``, started by
Claude Desktop / Claude Code as ``CWatM_model.exe --mcp`` or ``python
cwatm_model.py --mcp``) imports this module, and that process must start in a
fraction of a second.

What lives here:

- ``TOOLS`` - the one list of commands Claude may call: name, description and
  JSON input schema. The bridge answers MCP ``tools/list`` from it (also while the
  GUI is not running), the GUI's ``control_commands.ControlCommands`` has exactly
  one handler per entry (``tests/test_claude_control.py`` ties the two).
- The two small files the GUI and the bridge share, both in the per-user folder
  ``%LOCALAPPDATA%\\CWatM_GUI`` (Linux: ``$XDG_STATE_HOME/CWatM_GUI``):
  ``control.json`` (pipe name + a random token, written while the control server
  runs, removed when it stops) and ``control_settings.json`` (Preferences ▸ Claude:
  whether the bridge may start the GUI, and how).
- The line protocol on the local pipe: one JSON object per line,
  ``{"token", "id", "tool", "args"}`` → ``{"id", "ok", "result" | "error"}``.
"""

import json
import logging
import os
import sys
import tempfile

_log = logging.getLogger("claude_control")   # stdlib logging: no gui_log in the bridge

SERVER_NAME = "CWatM_GUI_control"       # a per-user suffix is added (pipe_name)
CONTROL_FILE = "control.json"
SETTINGS_FILE = "control_settings.json"
PROTOCOL = 1                            # bump when the pipe protocol changes
MAX_LINE = 8 * 1024 * 1024              # one request/response line, bytes


def state_dir():
    """The per-user folder of the two control files (created on demand)."""
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        base = os.environ.get("XDG_STATE_HOME") or os.path.join(
            os.path.expanduser("~"), ".local", "state")
    if not base:
        base = tempfile.gettempdir()
    return os.path.join(base, "CWatM_GUI")


def control_path():
    return os.path.join(state_dir(), CONTROL_FILE)


def settings_path():
    return os.path.join(state_dir(), SETTINGS_FILE)


def pipe_name():
    """The QLocalServer name: per user, so two users on one machine never meet."""
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    safe = "".join(ch for ch in user if ch.isalnum()) or "user"
    return f"{SERVER_NAME}_{safe}"


def windows_pipe_exists(name):
    """True when a server holds the named pipe `name` (Windows), found **without
    connecting**: ``WaitNamedPipeW`` with 1 ms says "an instance is free" (True), "all
    instances busy" (ERROR_SEM_TIMEOUT, True) or "no such pipe" (False). A real
    connection, as a probe, would reach the serving GUI - and a request of Claude's
    arriving at that moment was lost."""
    import ctypes
    path = name if name.startswith("\\\\.\\pipe\\") else "\\\\.\\pipe\\" + name
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitNamedPipeW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32)
    kernel32.WaitNamedPipeW.restype = ctypes.c_int
    if kernel32.WaitNamedPipeW(path, 1):
        return True
    error = ctypes.get_last_error()
    return error not in (2, 3)          # ERROR_FILE_NOT_FOUND / ERROR_PATH_NOT_FOUND


def write_private_json(path, data):
    """Write `data` as JSON readable by the owner only (0600 where that exists)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=1)
    os.replace(tmp, path)


def read_json(path):
    """The JSON object in `path`, or None (missing, unreadable, not an object)."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def remove_file(path):
    try:
        os.remove(path)
    except OSError:
        _log.debug("could not remove %s", path, exc_info=True)


def bridge_command(frozen=None, executable=None, root=None):
    """The command Claude starts for the MCP bridge, as (program, [args]).

    Frozen: ``_internal/CWatM_model.exe --mcp`` (a console exe - stdin/stdout are
    real pipes; ``CWatM_GUI.exe`` is a windowed exe). From source: the console
    ``python.exe`` next to the running interpreter (never ``pythonw.exe``) with
    ``cwatm_model.py --mcp``."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = executable or sys.executable
    if frozen:
        exe_dir = os.path.dirname(os.path.abspath(executable))
        name = "CWatM_model.exe" if os.name == "nt" else "CWatM_model"
        for cand in (os.path.join(exe_dir, "_internal", name), os.path.join(exe_dir, name)):
            if os.path.exists(cand):
                return cand, ["--mcp"]
        return os.path.join(exe_dir, "_internal", name), ["--mcp"]
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    python = executable
    folder, base = os.path.split(python)
    if base.lower() == "pythonw.exe":
        console = os.path.join(folder, "python.exe")
        if os.path.exists(console):
            python = console
    return python, [os.path.join(root, "cwatm_model.py"), "--mcp"]


def gui_command(frozen=None, executable=None, root=None):
    """How the bridge starts the GUI when allowed (Preferences ▸ Claude)."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = executable or sys.executable
    if frozen:
        return executable, []
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    python = executable
    folder, base = os.path.split(python)
    if base.lower() == "python.exe":
        windowed = os.path.join(folder, "pythonw.exe")
        if os.path.exists(windowed):
            python = windowed
    return python, [os.path.join(root, "cwatm_gui.py")]


# ------------------------------------------------- Claude Desktop / Claude Code

MCP_NAME = "cwatm"


def desktop_config_dirs():
    """Folders of Claude Desktop's ``claude_desktop_config.json`` that exist here.
    Windows: ``%APPDATA%\\Claude`` and the Microsoft Store package's redirected copy;
    macOS ``~/Library/Application Support/Claude``; Linux ``~/.config/Claude``."""
    import glob
    cands = []
    if os.name == "nt":
        if os.environ.get("APPDATA"):
            cands.append(os.path.join(os.environ["APPDATA"], "Claude"))
        if os.environ.get("LOCALAPPDATA"):
            cands += glob.glob(os.path.join(os.environ["LOCALAPPDATA"], "Packages",
                                            "*Claude*", "LocalCache", "Roaming", "Claude"))
    elif sys.platform == "darwin":
        cands.append(os.path.expanduser("~/Library/Application Support/Claude"))
    else:
        cands.append(os.path.join(os.environ.get("XDG_CONFIG_HOME")
                                  or os.path.expanduser("~/.config"), "Claude"))
    return [c for c in cands if os.path.isdir(c)]


def default_desktop_config_dir():
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Claude")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Claude")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME")
                        or os.path.expanduser("~/.config"), "Claude")


def desktop_entry(command):
    """The ``mcpServers`` entry for (program, [args])."""
    program, args = command
    return {"command": program, "args": list(args)}


def merge_desktop_config(config, command):
    """`config` (a parsed claude_desktop_config.json, or None) with our server set.
    Every other key and server is kept."""
    config = dict(config or {})
    servers = dict(config.get("mcpServers") or {})
    servers[MCP_NAME] = desktop_entry(command)
    config["mcpServers"] = servers
    return config


def desktop_config_snippet(command):
    """The JSON a user pastes into claude_desktop_config.json by hand."""
    return json.dumps({"mcpServers": {MCP_NAME: desktop_entry(command)}}, indent=2)


def claude_code_args(command):
    """Arguments of ``claude`` that register the server for all projects."""
    program, args = command
    return ["mcp", "add", "--scope", "user", MCP_NAME, "--", program] + list(args)


def claude_code_command_line(command):
    """The same as one line, for the user to paste into a terminal."""
    import subprocess
    return subprocess.list2cmdline(["claude"] + claude_code_args(command))


# --------------------------------------------------------------------- tools

def _obj(props=None, required=None):
    schema = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = list(required)
    schema["additionalProperties"] = False
    return schema


_STR = {"type": "string"}
_BOOL = {"type": "boolean"}
_INT = {"type": "integer"}

VIEWERS = ("timeseries", "netcdf", "watercycle", "flowdiagram", "basin",
           "output_explorer", "journal", "options", "pathout_folder")
PREFERENCES = ("theme", "language", "level")

TOOLS = [
    # ---- read
    {"name": "get_state",
     "description": "Overview of the CWatM GUI right now: GUI version, the settings "
                    "file of the active tab (path, Title, unsaved changes), all open "
                    "tabs, StepStart/SpinUp/StepEnd, PathOut, MaskMap, Gauges, the "
                    "warnings shown next to RUN CWATM, the run status, skill level, "
                    "theme and language. Call this first.",
     "inputSchema": _obj()},
    {"name": "get_settings",
     "description": "The settings text of the active tab exactly as shown in the "
                    "editor (unsaved edits included). Optional: one [SECTION] only, "
                    "and line numbers.",
     "inputSchema": _obj({"section": _STR, "line_numbers": _BOOL})},
    {"name": "get_value",
     "description": "The value of one settings key (case-insensitive), optionally "
                    "only in one [SECTION]; also the line number and the value with "
                    "$(...) placeholders resolved.",
     "inputSchema": _obj({"key": _STR, "section": _STR}, ["key"])},
    {"name": "get_cursor_line",
     "description": "The line the user's text cursor is on in the settings editor of "
                    "the active tab - use it when the user says 'this line', 'the line "
                    "under my cursor', 'explain this setting'. Returns the line number, "
                    "its text, its [SECTION], the key and value (placeholders resolved), "
                    "the selected text if any, and the lines around it (`context`, "
                    "default 3 above and below).",
     "inputSchema": _obj({"context": _INT})},
    {"name": "list_options",
     "description": "Every switch in [OPTIONS] with its True/False value.",
     "inputSchema": _obj()},
    {"name": "describe_variable",
     "description": "Unit, long name and description of a CWatM variable (from "
                    "metaNetcdf.xml), e.g. 'discharge'.",
     "inputSchema": _obj({"name": _STR}, ["name"])},
    {"name": "check_settings",
     "description": "Run Settings ▸ Check settingsfile (F4) on the editor content: "
                    "missing files, unresolved placeholders, date order, option "
                    "dependencies, output keywords. Returns the summary and the "
                    "marked line numbers.",
     "inputSchema": _obj()},
    {"name": "get_output",
     "description": "The last lines of the CWatM output box (run log, check "
                    "summaries, errors).",
     "inputSchema": _obj({"lines": _INT})},
    {"name": "get_journal",
     "description": "The most recent runs from the Journal of Runs (time, settings, "
                    "Title, PathOut, duration, success, last discharge, note).",
     "inputSchema": _obj({"limit": _INT})},
    {"name": "list_pathout",
     "description": "Files in the resolved PathOut folder (or a sub-folder of it), "
                    "with size and modification time. Optional glob pattern such as "
                    "'*.csv'.",
     "inputSchema": _obj({"pattern": _STR, "subfolder": _STR, "limit": _INT})},
    {"name": "read_text_file",
     "description": "The first and last lines of a text result file (csv, txt, "
                    "ini, log). Relative paths resolve against PathOut.",
     "inputSchema": _obj({"path": _STR, "head": _INT, "tail": _INT}, ["path"])},
    {"name": "list_windows",
     "description": "The GUI windows that are open (title and class).",
     "inputSchema": _obj()},
    {"name": "screenshot",
     "description": "A PNG picture of the main window, of the active window, or of "
                    "the open window whose title contains the given text - to see "
                    "what the user sees.",
     "inputSchema": _obj({"window": _STR})},
    # ---- change
    {"name": "load_settings",
     "description": "Load a settings file (.ini/.txt). A file already open in a tab "
                    "is switched to. With unsaved changes in the active tab it opens "
                    "a new tab (when tabs are on) or refuses unless discard_changes "
                    "is true.",
     "inputSchema": _obj({"path": _STR, "new_tab": _BOOL, "discard_changes": _BOOL},
                         ["path"])},
    {"name": "set_value",
     "description": "Set one settings key in the editor (not saved; one undo step). "
                    "The key is searched case-insensitively, in `section` if given. A "
                    "key that does not exist is added at the end of `section` "
                    "(required then). An inline comment after the value is kept.",
     "inputSchema": _obj({"key": _STR, "value": _STR, "section": _STR},
                         ["key", "value"])},
    {"name": "set_option",
     "description": "Switch an existing [OPTIONS] entry on or off (not saved; one undo "
                    "step). A key that is not in [OPTIONS] is refused - a switch read "
                    "from another section (e.g. load_initial in [INITITIAL "
                    "CONDITIONS]) is set with set_value. `add` = true adds a new "
                    "option, only when the key is nowhere in the file.",
     "inputSchema": _obj({"option": _STR, "enabled": _BOOL, "add": _BOOL},
                         ["option", "enabled"])},
    {"name": "set_dates",
     "description": "Set StepStart / SpinUp / StepEnd (dd/mm/yyyy; SpinUp and "
                    "StepEnd may also be a number of timesteps). Not saved.",
     "inputSchema": _obj({"start": _STR, "spinup": _STR, "end": _STR})},
    {"name": "replace_settings",
     "description": "Replace the whole settings text of the active tab (for larger "
                    "edits; one undo step, not saved).",
     "inputSchema": _obj({"text": _STR}, ["text"])},
    {"name": "undo",
     "description": "Undo the last change(s) in the settings editor.",
     "inputSchema": _obj({"steps": _INT})},
    {"name": "save_settings",
     "description": "Save the active tab to its file, or with `path` save it as a "
                    "new file (Save As; an existing file is only overwritten with "
                    "overwrite=true).",
     "inputSchema": _obj({"path": _STR, "overwrite": _BOOL})},
    {"name": "create_pathout_folder",
     "description": "Create the resolved PathOut folder if it does not exist.",
     "inputSchema": _obj()},
    {"name": "run_cwatm",
     "description": "Start RUN CWATM on the active tab's settings file. CWatM runs "
                    "the file on disk, so unsaved changes are saved first (unless "
                    "save_first is false). Returns at once - follow it with "
                    "run_status.",
     "inputSchema": _obj({"save_first": _BOOL, "extended_errors": _BOOL})},
    {"name": "run_status",
     "description": "Is CWatM running? Progress in percent, elapsed time, the last "
                    "output lines, and the result of the last finished run.",
     "inputSchema": _obj({"lines": _INT})},
    {"name": "stop_run",
     "description": "Stop the running CWatM run.",
     "inputSchema": _obj()},
    {"name": "open_viewer",
     "description": "Open a GUI window for the user: timeseries (csv), netcdf (nc), "
                    "watercycle / flowdiagram (WaterCycle csv) need `path`; basin "
                    "(Show Basin), output_explorer, journal, options (Change "
                    "Options) and pathout_folder (file explorer) need none.",
     "inputSchema": _obj({"viewer": {"type": "string", "enum": list(VIEWERS)},
                          "path": _STR}, ["viewer"])},
    {"name": "set_preference",
     "description": "Change a GUI preference: theme (normal, dark, mikhail), "
                    "language (en, de, fr, es, it, hu, ro, sr, hr, sk, bg, cs, uk, "
                    "zh) or level (Beginner, Advanced, Expert).",
     "inputSchema": _obj({"name": {"type": "string", "enum": list(PREFERENCES)},
                          "value": _STR}, ["name", "value"])},
]

TOOL_NAMES = [tool["name"] for tool in TOOLS]

# Tools that change something - logged in the output box when Claude calls them.
CHANGING = {"load_settings", "set_value", "set_option", "set_dates",
            "replace_settings", "undo", "save_settings", "create_pathout_folder",
            "run_cwatm", "stop_run", "open_viewer", "set_preference"}

INSTRUCTIONS = (
    "These tools control the CWatM GUI (Community Water Model user interface) "
    "running on this computer. Start with get_state. Edits change the editor only; "
    "save_settings writes the file; run_cwatm runs the file on disk and returns at "
    "once, then poll run_status. Every edit is one undo step in the GUI.")
