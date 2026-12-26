"""
The GUI side of the plugin messages - the **only Qt file** of ``src/gui/plugin_api/``.

``PluginHost`` (one per main window) starts plugins (``start_plugin``: a transport, a
``PluginRunner`` thread, a ``GuiCommands`` with the plugin's name as caller) and serves
their messages **on the GUI thread**: the transport's ``notify`` emits a Qt signal from the
plugin thread, so the slot that reads the messages runs queued in the GUI thread.

Every request is checked **again** here (``check_request`` + ``check_permission`` against
the plugin's manifest) - the plugin side cannot be trusted - and then runs through the
shared command layer (``components/gui_commands.py``), the same handlers Claude uses. A run
started by a plugin never saves (``save_first=False``). No handler opens a modal dialog
before it replies: message boxes and tables are shown non-modal, after the reply.

Menu items a plugin adds are only *recorded* here (``items(plugin_id)``); the menus that
show them are built by the main window (step 6), which calls ``click`` /
``context_click``. ``items_changed`` tells it when to rebuild.

Errors: every ``_error`` of a plugin is logged and noted in the output box;
``MAX_ERRORS`` in a row (no successful request in between) disable the plugin.
"""

from PySide6.QtCore import QObject, QTimer, Signal

from src.gui.utils.gui_log import get_logger

from . import protocol
from .runner import PluginRunner
from .transport import InProcessTransport

log = get_logger("plugins")

MAX_ERRORS = 3
DOCUMENT_EXT = (".docx", ".pdf", ".odt", ".rtf", ".xlsx", ".csv")


class _Later:
    """What an op returns when its answer comes later (``render_figure``, ``choose_file``):
    ``begin(done)`` starts the work; ``done(value=…)`` or ``done(error=…)`` answers."""

    def __init__(self, begin):
        self.begin = begin


class PluginSession:
    """One running plugin, as the host sees it."""

    def __init__(self, manifest, folder, source="built-in"):
        self.manifest = manifest
        self.plugin_id = manifest["id"]
        self.name = manifest["name"]
        self.folder = folder
        self.source = source
        self.permissions = set(manifest.get("permissions", ()))
        self.transport = None
        self.runner = None
        self.commands = None
        self.items = {}                 # item_id -> {"kind", "text", "tooltip"}
        self.status = "starting"        # starting | running | stopping | stopped | error
        self.errors = 0                 # in a row
        self.last_error = ""
        self.chosen = set()             # folders of the files the user picked (choose_file)

    @property
    def caller(self):
        return f"Plugin {self.name}"


class PluginHost(QObject):
    """Starts plugins and answers their messages, for one main window."""

    _wake = Signal(str)                 # plugin_id - emitted from the plugin thread
    _ask_save = Signal(str, str, object)  # folder, name, answer(path) - from the page saver
    items_changed = Signal(str)         # plugin_id - its menu / right-click items changed
    status_changed = Signal(str)        # plugin_id - started, stopped, disabled

    def __init__(self, mw):
        super().__init__(mw)
        self.mw = mw
        self.sessions = {}
        self._renderer = None                    # PlotlyRenderer, made on first use
        self._page_saver = None                  # PageSaver, made on first use
        self._ask_save.connect(self._show_save_window)
        self._wake.connect(self._drain)          # queued: emitted from another thread
        from src.gui.utils import run_ledger
        run_ledger.add_listener(self._on_run_recorded)

    # ------------------------------------------------------------ lifetime

    def start_plugin(self, manifest, folder, source="built-in", call_timeout=None):
        """Start one plugin (a checked manifest); returns its session."""
        pid = manifest["id"]
        old = self.sessions.get(pid)
        if old is not None and old.status in ("starting", "running", "stopping"):
            raise RuntimeError(f"plugin {pid} is already running")
        from src.gui.components.gui_commands import GuiCommands
        session = PluginSession(manifest, folder, source)
        session.transport = InProcessTransport(notify_gui=lambda: self._wake.emit(pid))
        session.commands = GuiCommands(self.mw, session.caller)
        kwargs = {} if call_timeout is None else {"call_timeout": call_timeout}
        session.runner = PluginRunner(manifest, folder, session.transport.plugin_end,
                                      **kwargs)
        self.sessions[pid] = session
        session.runner.start()
        log.info("plugin %s started (%s)", pid, folder)
        return session

    def stop_plugin(self, plugin_id):
        """Ask a plugin to end; its items go at once, the session ends on ``_stopped``."""
        session = self.sessions.get(plugin_id)
        if session is None or session.status in ("stopping", "stopped"):
            return
        session.status = "stopping"
        self._drop_items(session)
        try:
            session.transport.gui_end.send(protocol.make_internal("_stop"))
        except protocol.ProtocolError:
            log.warning("plugin %s: stop not sent", plugin_id, exc_info=True)
        self.status_changed.emit(plugin_id)

    def shutdown(self):
        """The GUI closes: tell every plugin, then stop them all."""
        self.broadcast("gui_closing", {})
        for pid in list(self.sessions):
            self.stop_plugin(pid)
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
        if self._page_saver is not None:
            self._page_saver.close()
        from src.gui.utils import run_ledger
        run_ledger.remove_listener(self._on_run_recorded)

    # ------------------------------------------------------------ events to plugins

    def broadcast(self, event, data):
        """Announce `event` to every running plugin."""
        msg = protocol.make_event(event, data)
        for session in self.sessions.values():
            if session.status == "running":
                self._send(session, msg)

    def click(self, plugin_id, item_id):
        """A plugin's menu item was clicked."""
        session = self.sessions.get(plugin_id)
        if session is not None and session.status == "running" and item_id in session.items:
            self._send(session, protocol.make_event("menu_clicked", {"item_id": item_id}))

    def context_click(self, plugin_id, item_id, line, section):
        """A plugin's right-click item was chosen on `line` (1-based) of `section`."""
        session = self.sessions.get(plugin_id)
        if session is not None and session.status == "running" and item_id in session.items:
            self._send(session, protocol.make_event(
                "context_clicked", {"item_id": item_id, "line": line, "section": section}))

    def items(self, plugin_id, kind=None):
        """``[(item_id, text, tooltip)]`` of a running plugin, in the order added."""
        session = self.sessions.get(plugin_id)
        if session is None or session.status != "running":
            return []
        return [(iid, it["text"], it["tooltip"]) for iid, it in session.items.items()
                if kind is None or it["kind"] == kind]

    def _on_run_recorded(self, entry):
        self.broadcast("run_finished", {"success": bool(entry.get("success")),
                                        "pathout": entry.get("pathout", "")})

    # ------------------------------------------------------------ messages from plugins

    def _drain(self, plugin_id):
        """Read every waiting message of one plugin (GUI thread)."""
        session = self.sessions.get(plugin_id)
        if session is None:
            return
        while True:
            try:
                msg = session.transport.gui_end.receive(timeout=0)
            except protocol.ProtocolError:
                log.warning("plugin %s: unreadable message", plugin_id, exc_info=True)
                continue
            if msg is None:
                return
            try:
                kind = protocol.message_kind(msg)
            except protocol.ProtocolError:
                log.warning("plugin %s: unknown message %r", plugin_id, msg)
                continue
            if kind == "request":
                self._on_request(session, msg)
            elif kind == "internal":
                self._on_internal(session, msg)

    def _on_internal(self, session, msg):
        name, data = msg.get("internal"), msg.get("data") or {}
        if name == "_hello":
            if session.status == "starting":
                session.status = "running"
                self.status_changed.emit(session.plugin_id)
        elif name == "_error":
            self._on_plugin_error(session, data)
        elif name == "_stopped":
            self._drop_items(session)
            if session.status != "error":
                session.status = "stopped"
            if self._page_saver is not None:
                self._page_saver.forget(session.plugin_id)
            if session.commands is not None:
                session.commands.close()
                session.commands = None
            log.info("plugin %s stopped", session.plugin_id)
            self.status_changed.emit(session.plugin_id)

    def _on_plugin_error(self, session, data):
        where, message = data.get("where", "?"), data.get("message", "")
        session.errors += 1
        session.last_error = f"{where}: {message}"
        log.warning("plugin %s: error in %s: %s\n%s", session.plugin_id, where, message,
                    data.get("traceback", ""))
        self._note(f"[{session.name}] error in {where}: {message}", True)
        if session.errors >= MAX_ERRORS and session.status == "running":
            self._note(f"[{session.name}] disabled: too many errors in a row.", True)
            self.stop_plugin(session.plugin_id)
            session.status = "error"
            self.status_changed.emit(session.plugin_id)

    def _on_request(self, session, msg):
        req_id = msg.get("id")
        op, args = None, {}
        try:
            req_id, op, args = protocol.check_request(msg)
            protocol.check_permission(op, session.permissions)
            if session.status != "running":
                raise protocol.ProtocolError("failed", "the plugin is not running")
            result = getattr(self, "_op_" + op)(session, **args)
            if isinstance(result, _Later):         # answered when the work is done
                result.begin(lambda value=None, error=None, rid=req_id:
                             self._send_later(session, rid, value, error))
                return
            answer = protocol.make_answer(req_id, result)
            session.errors = 0
        except Exception as exc:
            answer = self._error_answer(req_id, exc)
        self._send(session, answer)
        if op and protocol.OPS[op]["changes"]:
            from src.gui.components.gui_commands import activity_line
            self._note(activity_line(session.caller, op, args, answer["ok"]),
                       not answer["ok"])

    @staticmethod
    def _error_answer(req_id, exc):
        from src.gui.components.gui_commands import CommandError
        if isinstance(exc, CommandError):
            return protocol.make_error(req_id, "failed", str(exc))
        if not isinstance(exc, protocol.ProtocolError):
            log.warning("plugin request failed", exc_info=True)
        return protocol.error_from(req_id, exc)

    def _send_later(self, session, req_id, value, error):
        """The answer of an op that returned ``_Later``. A plugin that stopped meanwhile
        is not answered."""
        if self.sessions.get(session.plugin_id) is not session:
            return
        if error is not None:
            answer = protocol.make_error(req_id, "failed", str(error))
        else:
            answer = protocol.make_answer(req_id, value)
            session.errors = 0
        self._send(session, answer)

    def _send(self, session, msg):
        try:
            session.transport.gui_end.send(msg)
        except protocol.ProtocolError as exc:
            # a result too large / not JSON: tell the plugin instead
            if "id" in msg:
                session.transport.gui_end.send(protocol.make_error(
                    msg["id"], exc.code, exc.message))
            else:
                log.warning("plugin %s: message not sent", session.plugin_id,
                            exc_info=True)

    # ------------------------------------------------------------ the ops

    def _add_item(self, session, kind, item_id, text, tooltip=""):
        session.items[item_id] = {"kind": kind, "text": text, "tooltip": tooltip or ""}
        self.items_changed.emit(session.plugin_id)
        return {"item_id": item_id}

    def _op_add_menu_item(self, session, item_id, text, tooltip=""):
        return self._add_item(session, "menu", item_id, text, tooltip)

    def _op_add_context_item(self, session, item_id, text):
        return self._add_item(session, "context", item_id, text)

    def _op_remove_item(self, session, item_id):
        removed = session.items.pop(item_id, None) is not None
        if removed:
            self.items_changed.emit(session.plugin_id)
        return {"removed": removed}

    def _drop_items(self, session):
        if session.items:
            session.items.clear()
            self.items_changed.emit(session.plugin_id)

    def _op_get_state(self, session):
        return session.commands.cmd_get_state()

    def _op_get_value(self, session, key, section=None):
        return session.commands.cmd_get_value(key, section)

    def _op_get_settings(self, session, section=None):
        return session.commands.cmd_get_settings(section)

    def _op_list_pathout(self, session, pattern=None, subfolder=None):
        return session.commands.cmd_list_pathout(pattern, subfolder)

    def _op_read_output(self, session, path, max_rows=None, start=None):
        return session.commands.cmd_read_output(path, max_rows, start)

    def _op_set_value(self, session, key, value, section=None):
        return session.commands.cmd_set_value(key, value, section)

    def _op_open_viewer(self, session, viewer, path=None):
        # a plugin opens results only, never any file - or a page it wrote next to a file
        # the user chose for it in this session (choose_file)
        if path and not (viewer == "browser" and _folder_of(path) in session.chosen):
            path = session.commands._in_pathout(path)
        if viewer == "browser":
            return self._open_in_browser(path)
        if viewer == "document":
            return self._open_document(path)
        return session.commands.cmd_open_viewer(viewer, path)

    def _open_document(self, path):
        """A document the plugin wrote into PathOut (a report) in its desktop program."""
        import os
        from src.gui.components.gui_commands import CommandError
        if not path:
            raise CommandError("The document viewer needs a path.")
        if os.path.splitext(path)[1].lower() not in DOCUMENT_EXT:
            raise CommandError("The document viewer opens " + ", ".join(DOCUMENT_EXT)
                               + " files only.")
        if not os.path.isfile(path):
            raise CommandError(f"File not found: {path}")
        from src.gui.utils.open_path import open_path
        QTimer.singleShot(0, lambda: open_path(path))
        return {"opened": "document", "path": path}

    def _op_plugin_running(self, session, plugin_id):
        other = self.sessions.get(plugin_id)
        return {"running": other is not None and other.status == "running"}

    def _op_render_figure(self, session, figure, width, height, dpi=192):
        """A Plotly figure -> PNG (base64), drawn in the GUI's hidden plotly.js page; the
        answer follows when the picture is ready (``_Later``)."""
        def begin(done):
            try:
                if self._renderer is None:
                    from src.gui.utils.plotly_render import PlotlyRenderer
                    self._renderer = PlotlyRenderer()
            except Exception as exc:              # no QtWebEngine: say so to the plugin
                log.warning("plotly renderer not available", exc_info=True)
                done(error=f"figures cannot be drawn here: {exc}")
                return

            def finished(png, err):
                if err:
                    done(error=err)
                else:
                    import base64
                    done(value={"png": base64.b64encode(png).decode("ascii"),
                                "bytes": len(png)})
            self._renderer.render(figure, width, height, dpi, finished)
        return _Later(begin)

    def _open_in_browser(self, path):
        """A web page the plugin wrote into PathOut, in the desktop's browser - never in
        the GUI's own QtWebEngine, so a plugin's page runs in the browser's sandbox."""
        import os
        from src.gui.components.gui_commands import CommandError
        if not path:
            raise CommandError("The browser viewer needs a path.")
        if os.path.splitext(path)[1].lower() not in (".html", ".htm"):
            raise CommandError("The browser viewer opens .html files only.")
        if not os.path.isfile(path):
            raise CommandError(f"File not found: {path}")
        from src.gui.utils.open_path import open_path
        QTimer.singleShot(0, lambda: open_path(path))
        return {"opened": "browser", "path": path}

    def _op_run_cwatm(self, session):
        return session.commands.cmd_run_cwatm(save_first=False)   # a plugin never saves

    def _op_run_status(self, session):
        return session.commands.cmd_run_status()

    def _op_choose_file(self, session, title="", file_filter="", folder=""):
        """The user picks a file; the answer follows when the dialog closes (``_Later``) -
        ``open()``, not ``exec()``, so the GUI thread is never held in here."""
        def begin(done):
            from PySide6.QtWidgets import QDialog, QFileDialog
            start = folder or self.mw._resolved_pathout_dir() or self.mw.working_dir() or ""
            dlg = QFileDialog(self.mw, f"{session.name} - {title}" if title else session.name,
                              start, file_filter or "")
            dlg.setFileMode(QFileDialog.ExistingFile)
            dlg.setAttribute(_delete_on_close())

            def finished(result):
                files = dlg.selectedFiles() if result == QDialog.Accepted else []
                session.chosen.update(_folder_of(f) for f in files)
                done(value={"path": files[0] if files else ""})
            dlg.finished.connect(finished)
            dlg.open()
        return _Later(begin)

    def _op_save_address(self, session, folder):
        """Where a page of the plugin, open in the browser, can save a file (PageSaver)."""
        if self._page_saver is None:
            from .page_saver import PageSaver
            self._page_saver = PageSaver(self._ask_save.emit)
        return {"address": self._page_saver.address(session.plugin_id, folder)}

    def _show_save_window(self, folder, name, answer):
        """A normal save window in `folder` for a page in the web browser. The browser is in
        front, and Windows lets no other program come forward - so the window hangs off an
        invisible always-on-top one."""
        import os
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog, QFileDialog, QWidget
        ext = os.path.splitext(name)[1].lower()
        owner = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        owner.setAttribute(Qt.WA_ShowWithoutActivating)
        owner.setWindowOpacity(0)
        owner.resize(1, 1)
        owner.move(self.mw.screen().geometry().center())
        owner.show()
        dlg = QFileDialog(owner, "CWatM GUI - Save video", os.path.join(folder, name),
                          f"{ext[1:].upper()} (*{ext})")
        dlg.setAcceptMode(QFileDialog.AcceptSave)
        dlg.setDefaultSuffix(ext[1:])

        def finished(result):
            files = dlg.selectedFiles() if result == QDialog.Accepted else []
            path = os.path.normpath(files[0]) if files else ""
            if path and not path.lower().endswith(ext):
                path += ext
            answer(path)
            owner.deleteLater()                      # and the dialog, its child
        dlg.finished.connect(finished)
        dlg.open()

    def _op_log(self, session, text):
        self._note(f"[{session.name}] {text}")
        return {"logged": True}

    def _op_show_message(self, session, text, title="", level="info"):
        title = title or session.name
        QTimer.singleShot(0, lambda: self._show_message(title, text, level))
        return {"shown": True}

    def _op_show_table(self, session, title, columns, rows):
        QTimer.singleShot(0, lambda: self._show_table(session.name, title, columns, rows))
        return {"shown": True, "rows": len(rows)}

    def _op_show_text(self, session, title, text, markdown=False):
        QTimer.singleShot(0, lambda: self._show_text(session.name, title, text, markdown))
        return {"shown": True}

    def _op_show_tip(self, session, text):
        QTimer.singleShot(0, lambda: self._show_tip(session.name, text))
        return {"shown": True}

    # ------------------------------------------------------------ helpers (GUI thread)

    def _show_tip(self, plugin_name, text):
        """The mascot's bubble with ``text``; a new tip replaces the one shown."""
        from src.gui.widgets.mascot_bubble import MascotBubble
        old = getattr(self, "_tip_bubble", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:            # already deleted (closed by itself)
                log.debug("old tip bubble already gone")
        self._tip_bubble = MascotBubble(self.mw, text, plugin_name)
        self._tip_bubble.popup()
        return self._tip_bubble

    def _note(self, text, is_error=False):
        try:
            self.mw.append_to_cwatminfo(text, is_error)
        except Exception:
            log.debug("output box note failed: %s", text, exc_info=True)

    def _show_message(self, title, text, level):
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Warning if level == "warning" else QMessageBox.Information,
                          title, text, QMessageBox.Ok, self.mw)
        box.setTextFormat(_plain_text())     # a plugin's text is never rich text / HTML
        box.setModal(False)
        box.setAttribute(_delete_on_close())
        box.show()
        return box

    def _show_table(self, plugin_name, title, columns, rows):
        from PySide6.QtWidgets import (QDialog, QTableWidget, QTableWidgetItem,
                                       QVBoxLayout)
        dlg = QDialog(self.mw)
        dlg.setWindowTitle(f"{plugin_name} - {title}")
        dlg.setModal(False)
        dlg.setAttribute(_delete_on_close())
        table = QTableWidget(len(rows), len(columns), dlg)
        table.setHorizontalHeaderLabels([str(c) for c in columns])
        for r, row in enumerate(rows):
            for c, value in enumerate(row[:len(columns)]):
                table.setItem(r, c, QTableWidgetItem("" if value is None else str(value)))
        table.resizeColumnsToContents()
        layout = QVBoxLayout(dlg)
        layout.addWidget(table)
        dlg.resize(640, 400)
        dlg.show()

    def _show_text(self, plugin_name, title, text, markdown):
        """A non-modal, scrollable text window. Markdown is rendered with **raw HTML
        switched off** (``MarkdownNoHTML``) and links go through ``make_links_safe``, so a
        plugin's text can format itself but never inject HTML or open a program."""
        from PySide6.QtGui import QGuiApplication, QTextDocument
        from PySide6.QtWidgets import (QDialog, QHBoxLayout, QPushButton, QTextBrowser,
                                       QVBoxLayout)

        from src.gui.utils.open_path import make_links_safe
        from src.gui.utils.window_geometry import scaled_default_size
        dlg = QDialog(self.mw)
        dlg.setWindowTitle(f"{plugin_name} - {title}" if title else plugin_name)
        dlg.setModal(False)
        dlg.setAttribute(_delete_on_close())
        browser = QTextBrowser(dlg)
        make_links_safe(browser)
        browser.document().setDocumentMargin(14)
        font = browser.font()
        font.setPointSizeF(max(font.pointSizeF(), 10.5))
        browser.setFont(font)
        if markdown:
            feature = QTextDocument.MarkdownFeature
            features = feature.MarkdownDialectGitHub | feature.MarkdownNoHTML
            browser.document().setMarkdown(text, features)  # html-safe: MarkdownNoHTML, links via make_links_safe
            from src.gui.utils.doc_style import prettify
            prettify(browser.document())
        else:
            browser.setPlainText(text)
        browser.moveCursor(browser.textCursor().MoveOperation.Start)   # open at the top
        copy = QPushButton("Copy", dlg)
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(text))
        close = QPushButton("Close", dlg)
        close.clicked.connect(dlg.close)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(copy)
        buttons.addWidget(close)
        layout = QVBoxLayout(dlg)
        layout.addWidget(browser)
        layout.addLayout(buttons)
        dlg.resize(*scaled_default_size(dlg, 680, 600))
        dlg.show()
        return dlg


def _folder_of(path):
    """The normalised folder of an absolute path; "" for a relative one."""
    import os
    if not os.path.isabs(path):
        return ""
    return os.path.normcase(os.path.dirname(os.path.abspath(path)))


def _delete_on_close():
    from PySide6.QtCore import Qt
    return Qt.WA_DeleteOnClose


def _plain_text():
    from PySide6.QtCore import Qt
    return Qt.PlainText
