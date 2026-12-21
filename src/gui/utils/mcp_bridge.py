"""
The CWatM MCP server - the process Claude Desktop / Claude Code starts.

    CWatM_model.exe --mcp              (installed / frozen)
    python cwatm_model.py --mcp        (from source)

It speaks the Model Context Protocol over **stdio** (JSON-RPC 2.0, one message per
line) and forwards every tool call to the **running GUI** over a local pipe
(``control_server.py``, QLocalServer). Like the Zotero MCP, which talks to the
local API of a running Zotero, it holds no GUI logic itself: the tool list comes
from ``control_tools.TOOLS`` and every call is executed by the GUI.

**Standard library only, no Qt** - it must start in a fraction of a second, and the
official ``mcp`` SDK would pull in pydantic/httpx/anyio. Implemented methods:
``initialize``, ``notifications/initialized``, ``ping``, ``tools/list``,
``tools/call``; everything else gets the JSON-RPC "method not found" error.

When the GUI is not running (or Claude control is off), a tool call answers with
an explanation - or, if Preferences ▸ Claude ▸ *Start the GUI when Claude needs it*
is ticked (``control_settings.json``), the bridge starts the GUI and waits for it.
"""

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time

from src.gui.utils import control_tools as ct

_log = logging.getLogger("claude_control")

SUPPORTED_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
CALL_TIMEOUT = 180          # s - a tool call the GUI does not answer in this time fails
START_TIMEOUT = 120         # s - waiting for a GUI the bridge started itself

NOT_RUNNING = (
    "The CWatM GUI is not running, or Claude control is switched off. Start the CWatM "
    "GUI and tick Preferences > Claude > 'Allow Claude to control the CWatM GUI'. "
    "(Tick 'Start the CWatM GUI when Claude needs it' there to let Claude start it.)")


def _version():
    try:
        from src.gui import __version__
        return __version__
    except Exception:
        return "unknown"


# ------------------------------------------------------------------ pipe client

class GuiNotRunning(Exception):
    pass


def _open_channel(name):
    """A connected (read, write, close) triple to the GUI's QLocalServer `name`."""
    if os.name == "nt":
        path = name if name.startswith("\\\\.\\pipe\\") else "\\\\.\\pipe\\" + name
        last = None
        for _attempt in range(20):           # all pipe instances busy -> retry briefly
            try:
                handle = open(path, "r+b", buffering=0)
                return handle.read, handle.write, handle.close
            except FileNotFoundError as exc:
                raise GuiNotRunning(str(exc)) from exc
            except OSError as exc:            # ERROR_PIPE_BUSY and the like
                last = exc
                time.sleep(0.1)
        raise GuiNotRunning(str(last))
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.connect(name)
    except OSError as exc:
        sock.close()
        raise GuiNotRunning(str(exc)) from exc
    return sock.recv, sock.sendall, sock.close


def _exchange(info, tool, args, timeout=CALL_TIMEOUT):
    """Send one request to the GUI described by control.json `info`; its reply.

    A pipe that breaks **before the request went out** is tried once more: the GUI
    may just be taking in another connection (e.g. a second GUI checking whether
    this one serves). Once the request is written it is never sent again - a
    changing tool must not run twice."""
    try:
        return _exchange_once(info, tool, args, timeout)
    except _NotSent:
        time.sleep(0.2)
    try:
        return _exchange_once(info, tool, args, timeout)
    except _NotSent as exc:
        raise GuiNotRunning(str(exc)) from exc


class _NotSent(GuiNotRunning):
    """The channel broke before the request was written."""


def _exchange_once(info, tool, args, timeout):
    read, write, close = _open_channel(info.get("server", ""))
    request = {"token": info.get("token", ""), "id": 1, "tool": tool, "args": args or {}}
    box = {}

    def _talk():
        try:
            write((json.dumps(request) + "\n").encode("utf-8"))
            box["sent"] = True
            buf = b""
            while b"\n" not in buf:
                chunk = read(65536)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > ct.MAX_LINE:
                    raise ValueError("reply too long")
            box["reply"] = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        except Exception as exc:              # reported to Claude below
            box["error"] = exc

    worker = threading.Thread(target=_talk, daemon=True)
    worker.start()
    worker.join(timeout)
    timed_out = worker.is_alive()     # before close(): closing ends the read with an error
    try:
        close()
    except OSError:
        _log.debug("closing the pipe failed", exc_info=True)
    if timed_out:
        raise TimeoutError(
            f"The CWatM GUI did not answer within {timeout} s - it may be showing a "
            "dialog that waits for the user.")
    if "error" in box:
        if not box.get("sent"):
            raise _NotSent(str(box["error"]))
        raise GuiNotRunning(str(box["error"]))
    return box.get("reply") or {}


class Bridge:
    """Turns MCP tool calls into requests to the running GUI."""

    def __init__(self):
        self._started_gui = False

    def _info(self):
        info = ct.read_json(ct.control_path())
        if not info or not info.get("server") or not info.get("token"):
            raise GuiNotRunning("no control.json")
        return info

    def _start_gui(self):
        settings = ct.read_json(ct.settings_path()) or {}
        if not settings.get("autostart") or self._started_gui:
            return False
        command = settings.get("gui_command") or []
        if not command or not os.path.exists(command[0]):
            return False
        kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                  "stderr": subprocess.DEVNULL, "close_fds": True}
        if os.name == "nt":
            kwargs["creationflags"] = (subprocess.DETACHED_PROCESS
                                       | subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            kwargs["start_new_session"] = True
        # B603 accepted: an argument list (no shell) - the GUI's own exe/script, written by the GUI
        subprocess.Popen([str(part) for part in command], **kwargs)  # nosec B603
        self._started_gui = True
        return True

    def call(self, tool, args):
        """The GUI's reply dict for one tool call (GuiNotRunning when unreachable)."""
        try:
            return _exchange(self._info(), tool, args)
        except GuiNotRunning:
            if not self._start_gui():
                raise
        deadline = time.time() + START_TIMEOUT
        last = None
        while time.time() < deadline:
            time.sleep(1.0)
            try:
                return _exchange(self._info(), tool, args)
            except GuiNotRunning as exc:
                last = exc
        raise GuiNotRunning(f"the GUI was started but did not answer ({last})")


# ------------------------------------------------------------------ MCP layer

def tool_result(reply):
    """MCP ``tools/call`` result from the GUI's reply."""
    if not reply.get("ok"):
        return {"content": [{"type": "text", "text": str(reply.get("error") or
                                                         "unknown error")}],
                "isError": True}
    result = reply.get("result")
    content = []
    if isinstance(result, dict) and "_image_png" in result:
        content.append({"type": "image", "data": result["_image_png"],
                        "mimeType": "image/png"})
        rest = {k: v for k, v in result.items() if k != "_image_png"}
        if rest:
            content.append({"type": "text", "text": json.dumps(rest, ensure_ascii=False)})
    elif isinstance(result, str):
        content.append({"type": "text", "text": result})
    else:
        content.append({"type": "text",
                        "text": json.dumps(result, ensure_ascii=False, indent=1)})
    return {"content": content, "isError": False}


def handle(message, bridge):
    """The JSON-RPC response to one incoming message (None for a notification)."""
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": "Invalid Request"}}
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}
    if msg_id is None:                      # a notification: never answered
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "initialize":
        wanted = params.get("protocolVersion")
        version = wanted if wanted in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
        return ok({"protocolVersion": version,
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "cwatm-gui", "title": "CWatM GUI",
                                  "version": _version()},
                   "instructions": ct.INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": ct.TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if name not in ct.TOOL_NAMES:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {name}"}}
        try:
            reply = bridge.call(name, params.get("arguments") or {})
        except GuiNotRunning:
            reply = {"ok": False, "error": NOT_RUNNING}
        except TimeoutError as exc:
            reply = {"ok": False, "error": str(exc)}
        return ok(tool_result(reply))
    return {"jsonrpc": "2.0", "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve(stdin, stdout, bridge=None):
    """Read JSON-RPC lines from `stdin` (bytes) and answer on `stdout` (bytes)."""
    bridge = bridge or Bridge()
    for raw in stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line.decode("utf-8"))
        except ValueError:
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "Parse error"}}
        else:
            try:
                response = handle(message, bridge)
            except Exception as exc:          # never let one message kill the server
                response = {"jsonrpc": "2.0", "id": message.get("id")
                            if isinstance(message, dict) else None,
                            "error": {"code": -32603, "message": f"Internal error: {exc}"}}
        if response is not None:
            stdout.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout.flush()


def main():
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr                 # a stray print must never corrupt the protocol
    serve(stdin, stdout)
    return 0
