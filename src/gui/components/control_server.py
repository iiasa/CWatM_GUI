"""
Claude control - the local server inside the GUI.

A ``QLocalServer`` (a named pipe on Windows, a Unix socket elsewhere - **no network
port**, restricted to the current user) that the MCP bridge (``mcp_bridge.py``)
connects to. It runs in the Qt event loop, so every command executes on the GUI
thread. One JSON object per line; a request must carry the random token written
to ``control.json`` when the server starts (``control_tools``), else it is
refused. The file is removed again when the server stops.

Imported only when Preferences ▸ Claude ▸ *Allow Claude to control the CWatM GUI*
is ticked (QtNetwork stays off the start-up path otherwise).
"""

import json
import os
import secrets

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from src.gui.utils import control_tools as ct
from src.gui.utils.gui_log import get_logger

log = get_logger("claude_control")


class ControlServer(QObject):
    """Serves ``control_tools.TOOLS`` for one main window."""

    def __init__(self, mw, on_activity=None):
        super().__init__(mw)
        self.mw = mw
        self._on_activity = on_activity
        self._token = secrets.token_urlsafe(32)
        self._server = None
        self._buffers = {}
        from src.gui.components.control_commands import ControlCommands
        self.commands = ControlCommands(mw)

    # ------------------------------------------------------------ lifetime

    def start(self):
        """Listen; True when serving. A second GUI with control on finds the first one
        serving and stays silent: the first keeps the pipe **and** its token.

        The check must come before ``listen``: on Windows a named pipe may have several
        server instances, so a second ``listen`` on the same name succeeds - the second
        GUI then overwrote ``control.json`` with its own token while the bridge's
        connections still reached the first GUI, which refused that token."""
        name = ct.pipe_name()
        if self._other_gui_serving(name):
            log.info("Claude control: another CWatM GUI already serves Claude")
            return False
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.UserAccessOption)
        if not server.listen(name):
            if os.name != "nt" and not self._name_in_use(name):
                QLocalServer.removeServer(name)        # a stale socket file
                ok = server.listen(name)
            else:
                ok = False
            if not ok:
                log.warning("Claude control: cannot listen on %s (%s)", name,
                            server.errorString())
                return False
        server.newConnection.connect(self._on_new_connection)
        self._server = server
        from src.gui import __version__
        ct.write_private_json(ct.control_path(), {
            "server": server.fullServerName(), "token": self._token,
            "pid": os.getpid(), "version": __version__,
            "protocol": ct.PROTOCOL})
        log.info("Claude control listening on %s", server.fullServerName())
        return True

    @staticmethod
    def _name_in_use(name, timeout_ms=1000):
        probe = QLocalSocket()
        probe.connectToServer(name)
        alive = probe.waitForConnected(timeout_ms)
        probe.abort()
        return alive

    def _other_gui_serving(self, name):
        """True when another, still running GUI serves Claude. Windows: the pipe exists,
        asked of the OS without connecting (``windows_pipe_exists``: a probe connection
        reaching the first GUI made a request of Claude's arriving at that moment get
        lost). Elsewhere a second ``listen`` fails on the existing socket file anyway,
        and ``start`` tells a living server from a stale file by connecting. A
        ``control.json`` left by a crashed GUI never counts: its pipe is gone."""
        if os.name == "nt":
            return ct.windows_pipe_exists(name)
        return False

    def stop(self):
        if self._server is not None:
            self._server.close()
            self._server = None
            info = ct.read_json(ct.control_path()) or {}
            if info.get("token") == self._token:      # never remove another GUI's file
                ct.remove_file(ct.control_path())
        self.commands.close()

    def is_serving(self):
        return self._server is not None and self._server.isListening()

    # ------------------------------------------------------------ requests

    def _on_new_connection(self):
        while self._server is not None and self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            self._buffers[sock] = b""
            sock.readyRead.connect(lambda s=sock: self._on_ready_read(s))
            sock.disconnected.connect(lambda s=sock: self._drop(s))
            # Qt may have read the request (and emitted readyRead) before the slot above
            # was connected - read what is already there, or the bridge waits for ever;
            # a connection that is already gone (a second GUI's probe) is dropped
            if sock.bytesAvailable():
                self._on_ready_read(sock)
            elif sock.state() == QLocalSocket.UnconnectedState:
                self._drop(sock)

    def _drop(self, sock):
        if self._buffers.pop(sock, None) is None:
            return                     # already dropped (the destructor emits disconnected too)
        try:
            sock.deleteLater()
        except RuntimeError:
            log.debug("Claude control: socket already deleted", exc_info=True)

    def _on_ready_read(self, sock):
        if sock not in self._buffers:
            return
        self._buffers[sock] += bytes(sock.readAll())
        while b"\n" in self._buffers.get(sock, b""):
            line, rest = self._buffers[sock].split(b"\n", 1)
            self._buffers[sock] = rest
            self._reply(sock, self.respond(line))
        if len(self._buffers.get(sock, b"")) > ct.MAX_LINE:
            self._reply(sock, {"id": None, "ok": False, "error": "request too long"})
            sock.disconnectFromServer()

    def _reply(self, sock, response):
        try:
            sock.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
            sock.flush()
        except RuntimeError:
            log.debug("Claude control: socket gone before the reply", exc_info=True)

    def respond(self, line):
        """The response dict for one request line (also used by the tests)."""
        try:
            request = json.loads(line.decode("utf-8"))
            if not isinstance(request, dict):
                raise ValueError("not an object")
        except ValueError:
            return {"id": None, "ok": False, "error": "bad request"}
        req_id = request.get("id")
        if not secrets.compare_digest(str(request.get("token", "")), self._token):
            log.warning("Claude control: request with a wrong token refused")
            return {"id": req_id, "ok": False, "error": "wrong token"}
        tool = request.get("tool")
        args = request.get("args") or {}
        if not isinstance(args, dict):
            return {"id": req_id, "ok": False, "error": "args must be an object"}
        from src.gui.components.control_commands import CommandError
        try:
            result = self.commands.handle(tool, args)
            response = {"id": req_id, "ok": True, "result": result}
        except CommandError as exc:
            response = {"id": req_id, "ok": False, "error": str(exc)}
        except TypeError as exc:                     # wrong / unknown argument names
            response = {"id": req_id, "ok": False, "error": f"bad arguments: {exc}"}
        except Exception as exc:
            log.warning("Claude control: %s failed", tool, exc_info=True)
            response = {"id": req_id, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if self._on_activity is not None:
            try:
                self._on_activity(tool, args, response["ok"])
            except Exception:
                log.debug("Claude control: activity hook failed", exc_info=True)
        return response
