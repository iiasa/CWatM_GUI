"""
Claude control - one handler per tool of ``control_tools.TOOLS``.

Called by ``control_server.ControlServer`` on the **GUI thread**. The handlers Claude
shares with plugins live in ``gui_commands.GuiCommands`` (one implementation, a *second
face on the existing behaviour*); this subclass adds the Claude-only tools and gives
Claude its own wording of a refusal (naming its tools - ``CommandError.claude``).

A handler returns a JSON-able value (dict / list / str) or raises ``CommandError`` with
a message for Claude. No handler may open a modal dialog before it returns: a window that
would be modal is opened right after the reply (``QTimer.singleShot``), and a question the
GUI would ask (unsaved changes, a duplicate tab, a run-guard refusal) is answered with an
error message instead.
"""

import base64
import os
import re
import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtWidgets import QApplication

from src.gui.components.gui_commands import (   # noqa: F401 - re-exported for callers
    CommandError, GuiCommands, TEXT_EXT, set_key_in_text)
from src.gui.utils import control_tools as ct
from src.gui.utils import settings_text as st
from src.gui.utils.gui_log import get_logger
# the text helpers, importable from here as before
from src.gui.utils.settings_text import (       # noqa: F401
    find_key, section_range, strip_comment, key_line as _key_line)

log = get_logger("claude_control")

_DATE_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")
_TEXT_EXT = TEXT_EXT


class ControlCommands(GuiCommands):
    """The Claude handlers, bound to one main window."""

    def __init__(self, mw):
        super().__init__(mw, "Claude")

    def handle(self, tool, args):
        if tool not in ct.TOOL_NAMES:
            raise CommandError(f"Unknown tool: {tool}")
        try:
            return getattr(self, "tool_" + tool)(**(args or {}))
        except CommandError as exc:
            if exc.claude:
                raise CommandError(exc.claude) from None
            raise

    # ------------------------------------------------------------ shared with plugins

    tool_get_state = GuiCommands.cmd_get_state
    tool_get_settings = GuiCommands.cmd_get_settings
    tool_get_value = GuiCommands.cmd_get_value
    tool_list_pathout = GuiCommands.cmd_list_pathout
    tool_run_status = GuiCommands.cmd_run_status
    tool_set_value = GuiCommands.cmd_set_value
    tool_run_cwatm = GuiCommands.cmd_run_cwatm
    tool_open_viewer = GuiCommands.cmd_open_viewer

    # ------------------------------------------------------------ helpers

    def _windows(self):
        out = []
        for widget in QApplication.topLevelWidgets():
            if widget.isVisible() and widget.windowTitle():
                out.append(widget)
        return out

    @staticmethod
    def _section_of(lines, index):
        return st.section_of(lines, index)

    # ------------------------------------------------------------ read (Claude only)

    def tool_get_cursor_line(self, context=3):
        """The line under the text cursor of the active editor, with its section, key and
        value - what the user means by "this line"."""
        self._need_file()
        cursor = self.mw.text_area.textCursor()
        lines = self._content().split("\n")
        index = max(0, min(cursor.blockNumber(), len(lines) - 1))
        text = lines[index]
        out = {"line": index + 1, "text": text,
               "section": st.section_of(lines, index) or None}
        key, raw = _key_line(text)
        if key is not None:
            value = strip_comment(raw)
            out["key"], out["value"] = key, value
            if "$(" in value:
                out["resolved"] = self._resolve(value)
        elif not text.strip():
            out["note"] = "The cursor is on an empty line."
        elif text.strip()[0] in "#;":
            out["note"] = "The cursor is on a comment line."
        elif text.strip().startswith("["):
            out["note"] = "The cursor is on a section header."
        selected = cursor.selectedText().replace("\u2029", "\n")
        if selected:
            out["selected_text"] = selected
        around = max(0, min(int(context or 0), 50))
        if around:
            first, last = max(0, index - around), min(len(lines), index + around + 1)
            out["context"] = "\n".join(f"{i + 1:5d}  {lines[i]}" for i in range(first, last))
        return out

    def tool_list_options(self):
        self._need_file()
        lines = self._content().split("\n")
        rng = section_range(lines, "OPTIONS")
        if rng is None:
            raise CommandError("There is no [OPTIONS] section.")
        options = {}
        for line in lines[rng[0]:rng[1]]:
            k, v = _key_line(line)
            if k is None:
                continue
            value = strip_comment(v)
            low = value.lower()
            options[k] = (True if low in ("true", "1", "yes", "on") else
                          False if low in ("false", "0", "no", "off") else value)
        return options

    def tool_describe_variable(self, name):
        from src.gui.utils import meta_netcdf
        meta = meta_netcdf.get_meta(name)
        if not meta:
            raise CommandError(f"'{name}' is not in metaNetcdf.xml.")
        unit, long_name, description = meta
        return {"name": name, "unit": unit, "long_name": long_name,
                "description": description}

    def tool_check_settings(self):
        self._need_file()
        mw = self.mw
        mw.check_settingsfile()
        try:
            mw._refresh_check_settings_label()
        except Exception:
            log.debug("check label refresh failed", exc_info=True)
        text = self._output_text()
        marker = "==== Check settingsfile ===="
        summary = text[text.rfind(marker):] if marker in text else ""
        editor = mw.text_area
        return {"summary": summary.strip(),
                "problem_lines": sorted(r + 1 for r in getattr(editor, "_error_rows", ())),
                "inactive_lines": sorted(r + 1 for r in getattr(editor, "_inactive_rows", ())),
                "note": "Problem lines are marked red and bookmarked in the editor "
                        "(F4 again clears them)."}

    def tool_get_output(self, lines=200):
        return self._last_lines(lines)

    def tool_get_journal(self, limit=10):
        from src.gui.utils import run_ledger
        entries = run_ledger.load_entries()
        entries = sorted(entries, key=lambda e: e.get("ts", 0), reverse=True)
        keep = ("kind", "settings", "title", "pathout", "duration_s", "success",
                "last_dis", "timesteps", "note", "log")
        out = []
        for entry in entries[:max(1, min(int(limit or 10), 200))]:
            item = {k: entry[k] for k in keep if k in entry}
            item["time"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                         time.localtime(entry.get("ts", 0)))
            out.append(item)
        return out

    def tool_read_text_file(self, path, head=40, tail=20):
        if not os.path.isabs(path):
            path = os.path.join(self._pathout(), path)
        if not os.path.isfile(path):
            raise CommandError(f"File not found: {path}")
        if not path.lower().endswith(_TEXT_EXT):
            raise CommandError("Only text files: " + ", ".join(_TEXT_EXT))
        head = max(0, min(int(head if head is not None else 40), 2000))
        tail = max(0, min(int(tail if tail is not None else 20), 2000))
        first, last, count = [], [], 0
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                count += 1
                if count <= head:
                    first.append(line.rstrip("\n"))
                elif tail:
                    last.append(line.rstrip("\n"))
                    if len(last) > tail:
                        last.pop(0)
        return {"path": path, "lines_total": count, "head": first,
                "tail": last if count > head else []}

    def tool_list_windows(self):
        active = QApplication.activeWindow()
        return [{"title": w.windowTitle(), "class": type(w).__name__,
                 "active": w is active, "main": w is self.mw}
                for w in self._windows()]

    def tool_screenshot(self, window="main"):
        target = self.mw
        wanted = (window or "main").strip()
        if wanted.lower() == "active":
            target = QApplication.activeWindow() or self.mw
        elif wanted.lower() != "main":
            matches = [w for w in self._windows()
                       if wanted.lower() in w.windowTitle().lower()]
            if not matches:
                raise CommandError(f"No open window has '{wanted}' in its title "
                                   "(see list_windows).")
            target = matches[0]
        pixmap = target.grab()
        if pixmap.width() > 1600:                   # keep the picture a sensible size
            pixmap = pixmap.scaledToWidth(1600, Qt.SmoothTransformation)
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        pixmap.save(buf, "PNG")
        buf.close()
        return {"_image_png": base64.b64encode(bytes(data)).decode("ascii"),
                "window": target.windowTitle()}

    # ------------------------------------------------------------ change (Claude only)

    def tool_load_settings(self, path, new_tab=False, discard_changes=False):
        mw = self.mw
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(path):
            raise CommandError(f"File not found: {path}")
        index = mw.tab_index_with_file(path)
        if index >= 0:
            mw.switch_to_tab(index)
            return {"loaded": path, "note": "already open - switched to its tab",
                    "tab": index}
        tabs_on = mw.tabs_enabled()
        if (new_tab or self._dirty()) and tabs_on and mw.file_manager.has_file_loaded():
            mw.add_settings_tab()
        elif self._dirty() and not discard_changes:
            raise CommandError("The active settings file has unsaved changes. Save it "
                               "(save_settings), or pass discard_changes=true.")
        mw.load_recent_file(path)
        if not mw.file_manager.has_file_loaded():
            raise CommandError(f"Could not load {path}.")
        return {"loaded": mw.file_manager.get_current_file_path(),
                "tab": getattr(mw, "_active_tab_index", 0),
                "title": mw._get_settings_title(self._content())}

    def tool_set_option(self, option, enabled, add=False):
        """Switch an existing [OPTIONS] entry. A key that is not in [OPTIONS] is
        refused - never silently appended: CWatM reads some switches from other
        sections (load_initial from [INITITIAL CONDITIONS]), so a copy appended to
        [OPTIONS] would be a dead or duplicate key. `add` creates a new option,
        and only when the key is nowhere in the file."""
        self._need_file()
        word = "True" if enabled else "False"
        content = self._content()
        lines = content.split("\n")
        if not find_key(lines, option, "OPTIONS"):
            elsewhere = find_key(lines, option)
            if elsewhere:
                where = ", ".join(f"line {i + 1} in [{self._section_of(lines, i)}]"
                                  for i in elsewhere)
                raise CommandError(
                    f"'{option}' is not an [OPTIONS] entry - it is at {where}. "
                    f"Use set_value with that section.")
            if not add:
                raise CommandError(
                    f"'{option}' is not in [OPTIONS]. Check the name (list_options), "
                    f"or pass add=true to add it as a new option.")
        text, line = set_key_in_text(content, option, word, "OPTIONS")
        changed = self._apply_text(text, f"{option} = {word}")
        return {"option": option, "enabled": bool(enabled), "line": line,
                "changed": changed, "saved": False}

    def tool_set_dates(self, start=None, spinup=None, end=None):
        self._need_file()
        wanted = {"StepStart": start, "SpinUp": spinup, "StepEnd": end}
        wanted = {k: str(v).strip() for k, v in wanted.items() if v not in (None, "")}
        if not wanted:
            raise CommandError("Give at least one of start, spinup, end.")
        if "StepStart" in wanted and not _DATE_RE.match(wanted["StepStart"]):
            raise CommandError("start must be a date dd/mm/yyyy.")
        for key in ("SpinUp", "StepEnd"):
            if key in wanted and not (_DATE_RE.match(wanted[key]) or wanted[key].isdigit()):
                raise CommandError(f"{key} must be a date dd/mm/yyyy or a number of steps.")
        text = self._content()
        for key, value in wanted.items():
            text, _line = set_key_in_text(text, key, value)
        changed = self._apply_text(text, "dates")
        return {"set": wanted, "changed": changed, "saved": False}

    def tool_replace_settings(self, text):
        self._need_file()
        if not text.strip():
            raise CommandError("Refusing to replace the settings with an empty text.")
        changed = self._apply_text(text.replace("\r\n", "\n"), "settings replaced")
        return {"changed": changed, "lines": text.count("\n") + 1, "saved": False}

    def tool_undo(self, steps=1):
        self._need_file()
        steps = max(1, min(int(steps or 1), 100))
        editor = self.mw.text_area
        done = 0
        for _ in range(steps):
            if not editor.document().isUndoAvailable():
                break
            editor.undo()
            done += 1
        return {"undone": done}

    def tool_save_settings(self, path=None, overwrite=False):
        self._need_file()
        mw = self.mw
        if not path:
            if mw.cwatm_running:
                raise CommandError("CWatM is running on this file - it cannot be saved "
                                   "now (save_settings with a new path works).")
            mw.save_file()
            if self._dirty():
                raise CommandError("Saving failed - see the status bar / get_output.")
            return {"saved": mw.file_manager.get_current_file_path()}
        path = os.path.abspath(os.path.expanduser(path))
        if os.path.exists(path) and not overwrite:
            raise CommandError(f"{path} exists - pass overwrite=true to replace it.")
        if mw.tab_index_with_file(path, exclude=mw._active_tab_index) >= 0:
            raise CommandError(f"{path} is open in another tab.")
        original = mw.file_manager.choose_save_path
        mw.file_manager.choose_save_path = lambda *a, **k: path
        try:
            mw.save_file(new=True)
        finally:
            mw.file_manager.choose_save_path = original
        if not os.path.exists(path):
            raise CommandError("Save As failed - see the status bar / get_output.")
        return {"saved": path}

    def tool_create_pathout_folder(self):
        self._need_file()
        self.mw.create_pathout_folder()
        return {"pathout": self.mw._resolved_pathout_dir() or "",
                "status": self.mw.status_bar.currentMessage()}

    def tool_stop_run(self):
        if not self.mw.cwatm_running:
            return {"stopped": False, "note": "CWatM was not running"}
        self.mw.stop_cwatm_execution()
        return {"stopped": True}

    def tool_set_preference(self, name, value):
        mw = self.mw
        from src.gui.utils import i18n, theme
        if name == "theme":
            value = value.strip().lower()
            if value not in ("normal", "dark", "mikhail"):
                raise CommandError("theme is one of normal, dark, mikhail.")
            mw._set_theme_mode(value)
            return {"theme": theme.current_theme()}
        if name == "language":
            codes = {c for _n, c in i18n.LANGUAGES}
            if value not in codes:
                raise CommandError("language is one of " + ", ".join(sorted(codes)))
            i18n.set_language(value)
            return {"language": i18n.current_language()}
        if name == "level":
            level = value.strip().capitalize()
            if level not in ("Beginner", "Advanced", "Expert"):
                raise CommandError("level is one of Beginner, Advanced, Expert.")
            if hasattr(mw, "level_allowed") and not mw.level_allowed(level):
                raise CommandError(f"The {level} level is not unlocked (Shop, or the "
                                   "Cheat tick in Preferences > Account).")
            mw.set_experience_level(level)
            return {"level": getattr(mw, "_experience_level", level)}
        raise CommandError(f"Unknown preference: {name}")
