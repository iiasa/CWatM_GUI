"""Lets a page a plugin opened in the web browser save a file through the GUI.

A browser lets no page choose the folder its save window opens in. So the page asks the GUI:
``POST <address>/ask`` (body: the suggested file name) shows the GUI's own save window in the
folder the plugin named, ``POST <address>/put/<id>`` (body: the file) writes to exactly the
path the user picked there. No Qt in here: ``ask`` is given by the host.

What keeps others out: it listens on 127.0.0.1 only and only once a plugin asked for an
address, the address holds a random token, and nothing is ever written but one file per
answered save window. ``http.server`` is imported on first use (fast startup).
"""

import json
import os
import secrets
import threading

from src.gui.utils.gui_log import get_logger

log = get_logger("plugins")
MAX_BYTES = 4 * 1024 ** 3
SKIP_BYTES = 1 << 20                                 # read and dropped of a refused request
ASK_TIMEOUT = 900                                    # s the save window may stay open


class PageSaver:
    def __init__(self, ask):
        """``ask(folder, name, answer)`` (any thread) shows the save window and calls
        ``answer(path)`` later, "" = cancelled."""
        self._ask = ask
        self._folders = {}                           # token -> (owner, folder)
        self._targets = {}                           # id -> (token, path)
        self._lock = threading.Lock()
        self._server = None

    def address(self, owner, folder):
        """The address a page of plugin `owner` uses; its save window opens in `folder`."""
        with self._lock:
            if self._server is None:
                self._start()
            token = secrets.token_urlsafe(24)
            self._folders[token] = (owner, folder)
            return f"http://127.0.0.1:{self._server.server_address[1]}/{token}"

    def forget(self, owner):
        """The plugin stopped: its pages can save no longer."""
        with self._lock:
            self._folders = {t: v for t, v in self._folders.items() if v[0] != owner}
            self._targets = {i: v for i, v in self._targets.items() if v[0] in self._folders}

    def close(self):
        with self._lock:
            server, self._server = self._server, None
            self._folders, self._targets = {}, {}
        if server is not None:
            # shutdown() waits for the serving loop: not on the GUI thread
            threading.Thread(target=lambda: (server.shutdown(), server.server_close()),
                             daemon=True, name="page-saver-stop").start()

    # ------------------------------------------------------------ requests (own threads)

    def _choose(self, token, name):
        with self._lock:
            owner_folder = self._folders.get(token)
        if owner_folder is None:
            return None
        name = os.path.basename(name.replace("\\", "/")).strip() or "video.mp4"
        done, picked = threading.Event(), []
        self._ask(owner_folder[1], name, lambda path: (picked.append(path), done.set()))
        done.wait(ASK_TIMEOUT)
        path = picked[0] if picked else ""
        if not path:
            return {"id": "", "name": "", "folder": ""}
        key = secrets.token_urlsafe(12)
        with self._lock:
            self._targets[key] = (token, path)
        return {"id": key, "name": os.path.basename(path), "folder": os.path.dirname(path)}

    def _write(self, token, key, stream, size):
        with self._lock:
            known, path = self._targets.get(key, (None, None))
            if known != token:
                return False
            del self._targets[key]
        part = path + ".part"
        try:
            with open(part, "wb") as fh:
                left = size
                while left:
                    data = stream.read(min(left, 1 << 20))
                    if not data:
                        raise OSError("the file did not arrive completely")
                    fh.write(data)
                    left -= len(data)
            os.replace(part, path)
        except OSError:
            if os.path.exists(part):
                os.remove(part)
            raise
        return True

    def _start(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        saver = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 60

            def do_POST(self):
                parts = self.path.strip("/").split("/")
                try:
                    size = int(self.headers.get("Content-Length") or -1)
                except ValueError:
                    size = -1
                # a page opened from disk has the origin "null"; a web site never has
                if self.headers.get("Origin") != "null" or not 0 <= size <= MAX_BYTES:
                    return self._refuse(403, size)
                try:
                    if len(parts) == 2 and parts[1] == "ask" and size < 2000:
                        name = self.rfile.read(size).decode("utf-8", "replace")
                        found = saver._choose(parts[0], name)
                        return self._reply(200 if found else 404, found)
                    if len(parts) == 3 and parts[1] == "put":
                        ok = saver._write(parts[0], parts[2], self.rfile, size)
                        return self._reply(200, {"saved": True}) if ok \
                            else self._refuse(404, size)
                except OSError as exc:
                    log.warning("a page's file could not be saved", exc_info=True)
                    return self._reply(500, {"error": str(exc)})
                return self._refuse(404, size)

            def _refuse(self, code, size):
                """Answer a request whose body was not read. A small rest is read first:
                closing with unread data makes Windows cut the connection, and the page
                gets an error instead of the answer."""
                try:
                    if 0 < size <= SKIP_BYTES:
                        self.connection.settimeout(5)
                        self.rfile.read(size)
                except OSError:
                    log.debug("the rest of a refused request did not arrive", exc_info=True)
                return self._reply(code)

            def _reply(self, code, data=None):
                body = json.dumps(data or {}).encode("utf-8")
                self.send_response(code)
                self.send_header("Access-Control-Allow-Origin", "null")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                self.close_connection = True

            def log_message(self, *_args):           # nothing on the console
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True,
                         name="page-saver").start()
