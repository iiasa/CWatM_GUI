"""
Claude control in the main window - ``ClaudeControlMixin``.

Preferences ▸ Claude:

- *Allow Claude to control the CWatM GUI* (``claude/enabled``, default **off**) starts
  the local ``ControlServer`` (QtNetwork is imported only then).
- *Start the CWatM GUI when Claude needs it* (``claude/autostart``, default off) is
  written to ``control_settings.json``, which the MCP bridge reads (it has no Qt and
  cannot read QSettings).
- *Add to Claude Desktop* / *Add to Claude Code* register the bridge command
  (``control_tools.bridge_command``) with the two clients.

While Claude works, a small **● Claude** label sits in the menu bar's right
corner (shown for a while after the last call), and every call that changes
something is written to the output box.
"""

import json
import os
import shutil
import subprocess

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel

from src.gui.utils import control_tools as ct
from src.gui.utils.gui_log import get_logger

log = get_logger("claude_control")

_INDICATOR_MS = 90_000          # the label stays this long after Claude's last call


class ClaudeControlMixin:

    # ------------------------------------------------------------ settings

    def claude_control_enabled(self):
        return bool(self._settings.value("claude/enabled", False, type=bool))

    def claude_autostart(self):
        return bool(self._settings.value("claude/autostart", False, type=bool))

    def _init_claude_control(self):
        """Start-up: serve when enabled (after the window is up), and keep the
        bridge's settings file in step with QSettings."""
        self._claude_server = None
        self._write_claude_settings()
        if self.claude_control_enabled():
            QTimer.singleShot(0, self._start_claude_control)

    def _set_claude_control(self, enabled):
        self._settings.setValue("claude/enabled", bool(enabled))
        if enabled:
            self._start_claude_control()
        else:
            self._stop_claude_control()
        self._write_claude_settings()

    def _set_claude_autostart(self, enabled):
        self._settings.setValue("claude/autostart", bool(enabled))
        self._write_claude_settings()

    def _write_claude_settings(self):
        """control_settings.json for the bridge: may it start the GUI, and how."""
        try:
            program, args = ct.gui_command()
            ct.write_private_json(ct.settings_path(), {
                "autostart": self.claude_control_enabled() and self.claude_autostart(),
                "gui_command": [program] + list(args)})
        except OSError:
            log.warning("could not write %s", ct.settings_path(), exc_info=True)

    # ------------------------------------------------------------ server

    def _start_claude_control(self):
        if getattr(self, "_claude_server", None) is not None:
            return True
        try:
            from src.gui.components.control_server import ControlServer
            server = ControlServer(self, on_activity=self._claude_activity)
            if not server.start():
                server.stop()
                self.status_bar.showMessage(
                    "Claude control: another CWatM GUI is already serving Claude")
                return False
        except Exception:
            log.warning("Claude control could not start", exc_info=True)
            return False
        self._claude_server = server
        from PySide6.QtWidgets import QApplication
        QApplication.instance().aboutToQuit.connect(self._stop_claude_control)
        return True

    def _stop_claude_control(self):
        server = getattr(self, "_claude_server", None)
        self._claude_server = None
        if server is not None:
            try:
                server.stop()
                server.deleteLater()
            except RuntimeError:
                log.debug("Claude control server already gone", exc_info=True)
        self._show_claude_indicator(False)

    def claude_control_serving(self):
        server = getattr(self, "_claude_server", None)
        return server is not None and server.is_serving()

    # ------------------------------------------------------------ indicator

    def _create_claude_indicator(self):
        label = QLabel("● Claude")
        label.setObjectName("claudeIndicator")
        label.setToolTip("Claude is working with the CWatM GUI")
        label.setVisible(False)
        self._claude_indicator = label
        self._claude_timer = QTimer(self)
        self._claude_timer.setSingleShot(True)
        self._claude_timer.setInterval(_INDICATOR_MS)
        self._claude_timer.timeout.connect(lambda: self._show_claude_indicator(False))
        self._style_claude_indicator()
        return label

    def _style_claude_indicator(self):
        label = getattr(self, "_claude_indicator", None)
        if label is None:
            return
        from src.gui.utils import theme
        try:
            label.setStyleSheet(f"QLabel#claudeIndicator {{ color: {theme.c('accent')};"
                                " font-weight: 600; padding: 0 6px; }")
        except RuntimeError:
            log.debug("Claude indicator gone", exc_info=True)

    def _show_claude_indicator(self, visible):
        label = getattr(self, "_claude_indicator", None)
        if label is None:
            return
        try:
            if label.isVisible() != visible:
                label.setVisible(visible)
                if hasattr(self, "_resize_menu_corner"):
                    self._resize_menu_corner()
            if visible:
                self._claude_timer.start()
        except RuntimeError:
            log.debug("Claude indicator gone", exc_info=True)

    def _claude_activity(self, tool, args, ok):
        """Called after every Claude call: the indicator, and a line in the output
        box for each call that changes something."""
        self._show_claude_indicator(True)
        if tool not in ct.CHANGING:
            return
        from src.gui.components.gui_commands import activity_line
        self.append_to_cwatminfo(activity_line("Claude", tool, args, ok), not ok)

    # ------------------------------------------------------------ registration

    def add_to_claude_desktop(self):
        """Write our server into every Claude Desktop config found (or create the
        default one). Returns (paths written, error text)."""
        command = ct.bridge_command()
        dirs = ct.desktop_config_dirs() or [ct.default_desktop_config_dir()]
        written, errors = [], []
        for folder in dirs:
            path = os.path.join(folder, "claude_desktop_config.json")
            try:
                existing = None
                if os.path.exists(path):
                    with open(path, encoding="utf-8") as handle:
                        text = handle.read()
                    existing = json.loads(text) if text.strip() else {}
                    shutil.copy2(path, path + ".bak")
                os.makedirs(folder, exist_ok=True)
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(ct.merge_desktop_config(existing, command), handle, indent=2)
                written.append(path)
            except (OSError, ValueError) as exc:
                errors.append(f"{path}: {exc}")
        return written, "\n".join(errors)

    @staticmethod
    def _find_claude_cli():
        found = shutil.which("claude")
        if found:
            return found
        home = os.path.expanduser("~")
        for cand in (os.path.join(home, ".local", "bin", "claude.exe"),
                     os.path.join(home, ".local", "bin", "claude"),
                     os.path.join(os.environ.get("APPDATA", ""), "npm", "claude.cmd")):
            if cand and os.path.isfile(cand):
                return cand
        return None

    def add_to_claude_code(self):
        """``claude mcp add --scope user cwatm -- <bridge>``. Returns (ok, message);
        without the ``claude`` command the line to run is the message."""
        command = ct.bridge_command()
        cli = self._find_claude_cli()
        line = ct.claude_code_command_line(command)
        if not cli:
            return False, line
        kwargs = {"capture_output": True, "text": True, "timeout": 60}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            # an earlier registration (another install path) is replaced
            # B603 accepted: an argument list (no shell); the user clicked the button
            subprocess.run([cli, "mcp", "remove", "--scope", "user", ct.MCP_NAME], **kwargs)  # nosec B603
            add = [cli, *ct.claude_code_args(command)]
            # B603 accepted: an argument list (no shell); the user clicked the button
            done = subprocess.run(add, **kwargs)  # nosec B603
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"{line}\n\n{exc}"
        if done.returncode != 0:
            return False, f"{line}\n\n{(done.stderr or done.stdout or '').strip()}"
        return True, (done.stdout or "").strip()
