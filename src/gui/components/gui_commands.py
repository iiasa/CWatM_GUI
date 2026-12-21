"""
The shared command layer - the GUI actions that **Claude control and plugins** both use.

Like the Preferences window this is a *second face on the existing behaviour*: every
handler goes through the main window's own code (``set_content_preserving`` +
``_sync_fields_from_editor``, ``save_file``, ``run_cwatm``, the ``open_*`` functions), so
the GUI behaves exactly as if the user had done it - undo, the Save colour, the gauge
check and the run guard included. One implementation, two callers:

- ``control_commands.ControlCommands`` (Claude): a subclass that adds the Claude-only
  tools and Claude's own wording of the refusals;
- the plugin host (``plan_plugins.md``, step 4): one ``GuiCommands`` per plugin, with
  the plugin's name as ``caller``.

Rules: handlers run on the **GUI thread**; they return a JSON-able value or raise
``CommandError``; **no handler opens a modal dialog before it returns** - a viewer is
opened right after the reply (``QTimer.singleShot``), and a question the GUI would ask
(unsaved changes, a run-guard refusal) is answered with an error instead.
"""

import fnmatch
import os
import time

from PySide6.QtCore import QTimer, Qt

from src.gui.utils import settings_text as st
from src.gui.utils.gui_log import get_logger

log = get_logger("gui_commands")

TEXT_EXT = (".csv", ".txt", ".ini", ".log", ".tss", ".json", ".md", ".xml")
NETCDF_EXT = (".nc", ".nc4")


class CommandError(Exception):
    """A refusal or failure. ``str(exc)`` is the neutral text; ``claude`` is the wording
    Claude gets instead (naming its tools), when that differs."""

    def __init__(self, message, claude=None):
        super().__init__(message)
        self.claude = claude


def set_key_in_text(text, key, value, section=None):
    """``settings_text.set_key_in_text`` with its refusal as a CommandError."""
    try:
        return st.set_key_in_text(text, key, value, section)
    except st.SettingsTextError as exc:
        raise CommandError(str(exc)) from None


def activity_line(caller, op, args, ok):
    """The output-box line for a call that changed something:
    ``Claude: set_value(key=StepStart, value=01/01/2000)`` (+ ``- refused``)."""
    shown = {k: v for k, v in (args or {}).items() if k != "text"}
    detail = ", ".join(f"{k}={v}" for k, v in shown.items())
    if len(detail) > 160:
        detail = detail[:157] + "..."
    return f"{caller}: {op}({detail})" + ("" if ok else "  - refused")


class GuiCommands:
    """The shared handlers, bound to one main window and one caller."""

    def __init__(self, mw, caller):
        self.mw = mw
        self.caller = caller
        self._last_run = None
        from src.gui.utils import run_ledger
        run_ledger.add_listener(self._on_run_recorded)

    def close(self):
        from src.gui.utils import run_ledger
        run_ledger.remove_listener(self._on_run_recorded)

    def _on_run_recorded(self, entry):
        self._last_run = dict(entry)

    # ------------------------------------------------------------ helpers

    def _content(self):
        return self.mw.text_area.toPlainText()

    def _need_file(self):
        if not self.mw.file_manager.has_file_loaded():
            raise CommandError("No settings file is loaded.",
                               claude="No settings file is loaded - use load_settings first.")

    def _apply_text(self, text, what):
        """Put `text` into the active editor as ONE undo step and re-derive the
        left-window fields from it (dates, PathOut, MaskMap, Gauges) - the same
        route an undo/redo takes, so nothing is left stale."""
        mw = self.mw
        mw._flush_pending_field_changes()
        if text == self._content():
            return False
        mw.text_area.set_content_preserving(text)
        mw._sync_fields_from_editor()
        try:
            mw.status_bar.showMessage(f"{self.caller}: {what} (not saved)")
        except RuntimeError:
            log.debug("status bar gone", exc_info=True)
        return True

    def _pathout(self):
        path = self.mw._resolved_pathout_dir()
        if not path:
            raise CommandError("PathOut is not set or does not exist.",
                               claude="PathOut is not set or does not exist "
                                      "(create_pathout_folder creates it).")
        return path

    def _output_text(self):
        mw = self.mw
        try:
            mw._flush_cwatminfo_display()
        except Exception:
            log.debug("output flush failed", exc_info=True)
        return mw.cwatminfo_box.toPlainText()

    def _last_lines(self, n):
        n = max(1, min(int(n or 100), 2000))
        return "\n".join(self._output_text().splitlines()[-n:])

    def _dirty(self):
        return bool(getattr(self.mw, "_is_dirty", False))

    def _resolve(self, value):
        try:
            import configparser
            from src.gui.widgets.basin_viewer import _resolve_settings_placeholders
            config = configparser.ConfigParser(interpolation=None, strict=False)
            config.read_string(self._content())
            return _resolve_settings_placeholders(value, config)
        except Exception:
            log.debug("placeholder resolution failed", exc_info=True)
            return value

    def _in_pathout(self, path):
        """`path` (relative = inside PathOut) as an absolute path that lies inside
        PathOut, else CommandError."""
        base = os.path.abspath(self._pathout())
        full = os.path.abspath(path if os.path.isabs(path) else os.path.join(base, path))
        try:
            inside = os.path.commonpath([base, full]) == base
        except ValueError:                       # another drive
            inside = False
        if not inside:
            raise CommandError("The path must be inside PathOut.")
        return full

    def _run_info(self, lines=20):
        mw = self.mw
        running = bool(mw.cwatm_running)
        info = {"running": running}
        if running:
            info["percent"] = getattr(mw, "_last_progress_value", 0)
            start = getattr(mw, "_run_start_time", None)
            if start:
                info["elapsed_s"] = round(time.time() - start, 1)
        if self._last_run:
            last = self._last_run
            info["last_run"] = {k: last.get(k) for k in
                                ("kind", "settings", "title", "pathout", "duration_s",
                                 "success", "last_dis")}
        if lines:
            info["output"] = self._last_lines(lines)
        return info

    # ------------------------------------------------------------ read

    def cmd_get_state(self):
        mw = self.mw
        from src.gui import __version__
        from src.gui.utils import theme, i18n
        content = self._content()
        loaded = mw.file_manager.has_file_loaded()
        dates, fields = ({}, {})
        if content.strip():
            dates, fields = mw.config_parser.parse_content(mw._live_content())
        tabs = []
        for index, tab in enumerate(getattr(mw, "_tabs", [])):
            tabs.append({"index": index, "file": tab.file_path or "",
                         "unsaved": bool(getattr(tab, "is_dirty", False)),
                         "active": index == getattr(mw, "_active_tab_index", -1)})
        warnings = [w for w in mw.warning_label.text().split("\n") if w.strip()]
        return {
            "gui_version": __version__,
            "settings_file": mw.file_manager.get_current_file_path() if loaded else "",
            "title": mw._get_settings_title(content) if loaded else "",
            "unsaved_changes": self._dirty(),
            "working_dir": mw.working_dir() or "",
            "tabs": tabs,
            "StepStart": dates.get("stepstart", ""),
            "SpinUp": dates.get("spinup", ""),
            "StepEnd": dates.get("stepend", ""),
            "PathOut": fields.get("pathout", ""),
            "PathOut_resolved": (mw._resolved_pathout_dir() or "") if loaded else "",
            "MaskMap": fields.get("maskmap", ""),
            "Gauges": fields.get("gauges", ""),
            "warnings": warnings,
            "run": self._run_info(lines=0),
            "level": getattr(mw, "_experience_level", "Expert"),
            "theme": theme.current_theme(),
            "language": i18n.current_language(),
        }

    def cmd_get_settings(self, section=None, line_numbers=False):
        self._need_file()
        lines = self._content().split("\n")
        first, end = 0, len(lines)
        if section:
            rng = st.section_range(lines, section)
            if rng is None:
                raise CommandError(f"There is no [{section}] section.")
            first, end = rng[0] - 1, rng[1]
        part = lines[first:end]
        if line_numbers:
            return "\n".join(f"{first + i + 1:5d}  {line}" for i, line in enumerate(part))
        return "\n".join(part)

    def cmd_get_value(self, key, section=None):
        self._need_file()
        lines = self._content().split("\n")
        hits = st.find_key(lines, key, section)
        if not hits:
            raise CommandError(f"'{key}' is not in the settings"
                               + (f" section [{section}]" if section else "") + ".")
        out = []
        for i in hits:
            k, raw = st.key_line(lines[i])
            value = st.strip_comment(raw)
            item = {"key": k, "value": value, "line": i + 1}
            if "$(" in value:
                item["resolved"] = self._resolve(value)
            out.append(item)
        return out[0] if len(out) == 1 else out

    def cmd_list_pathout(self, pattern=None, subfolder=None, limit=200):
        base = self._pathout()
        folder = os.path.normpath(os.path.join(base, subfolder or ""))
        if os.path.commonpath([os.path.abspath(base), os.path.abspath(folder)]) != \
                os.path.abspath(base):
            raise CommandError("subfolder must be inside PathOut.")
        if not os.path.isdir(folder):
            raise CommandError(f"Not a folder: {folder}")
        rows = []
        for name in sorted(os.listdir(folder)):
            if pattern and not fnmatch.fnmatch(name.lower(), pattern.lower()):
                continue
            path = os.path.join(folder, name)
            try:
                stat = os.stat(path)
            except OSError:
                continue
            rows.append({"name": name, "folder": os.path.isdir(path),
                         "size": stat.st_size,
                         "modified": time.strftime("%Y-%m-%d %H:%M:%S",
                                                   time.localtime(stat.st_mtime))})
            if len(rows) >= max(1, min(int(limit or 200), 2000)):
                break
        return {"folder": folder, "files": rows}

    def cmd_read_output(self, path, max_rows=None, start=None):
        """A result file **inside PathOut**: lines of a text/csv file - at most 2000 from
        line `start` (0-based, default 0; page through a long file with it) - or a
        summary of a NetCDF file (variables, dimensions, units, time range)."""
        full = self._in_pathout(path)
        if not os.path.isfile(full):
            raise CommandError(f"File not found: {full}")
        low = full.lower()
        if low.endswith(NETCDF_EXT):
            return self._netcdf_summary(full)
        if not low.endswith(TEXT_EXT):
            raise CommandError("Only text and NetCDF files: "
                               + ", ".join(TEXT_EXT + NETCDF_EXT))
        limit = max(1, min(int(max_rows or 40), 2000))
        first = max(0, int(start or 0))
        rows, count = [], 0
        with open(full, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if first <= count < first + limit:
                    rows.append(line.rstrip("\n"))
                count += 1
        return {"path": full, "kind": "text", "lines_total": count, "start": first,
                "lines": rows}

    @staticmethod
    def _netcdf_summary(path):
        import netCDF4                                  # lazy: heavy, never at startup
        try:
            with netCDF4.Dataset(path) as ds:
                variables = {}
                for name, var in ds.variables.items():
                    variables[name] = {"dims": list(var.dimensions),
                                       "shape": [int(n) for n in var.shape],
                                       "units": str(getattr(var, "units", "")),
                                       "long_name": str(getattr(var, "long_name", ""))}
                info = {"path": path, "kind": "netcdf",
                        "dimensions": {n: len(d) for n, d in ds.dimensions.items()},
                        "variables": variables}
                time_var = ds.variables.get("time")
                if time_var is not None and time_var.size:
                    try:
                        first, last = netCDF4.num2date(
                            [time_var[0], time_var[-1]], time_var.units,
                            getattr(time_var, "calendar", "standard"))
                        info["time_range"] = [str(first), str(last)]
                    except Exception:
                        log.debug("time range unreadable: %s", path, exc_info=True)
                return info
        except OSError as exc:
            raise CommandError(f"Cannot read {path}: {exc}") from None

    def cmd_run_status(self, lines=20):
        return self._run_info(lines=lines)

    # ------------------------------------------------------------ change

    def cmd_set_value(self, key, value, section=None):
        self._need_file()
        text, line = set_key_in_text(self._content(), key, str(value), section)
        changed = self._apply_text(text, f"{key} = {value}")
        return {"key": key, "value": str(value), "line": line, "changed": changed,
                "saved": False}

    def cmd_run_cwatm(self, save_first=True, extended_errors=False):
        """Start RUN CWATM on the file on disk. With ``save_first`` false (the plugin
        rule) unsaved changes are a refusal - nothing is written to disk."""
        self._need_file()
        mw = self.mw
        if mw.cwatm_running:
            raise CommandError("CWatM is already running.",
                               claude="CWatM is already running (run_status / stop_run).")
        if self._dirty():
            if not save_first:
                raise CommandError("There are unsaved changes and CWatM runs the file "
                                   "on disk - save first.",
                                   claude="There are unsaved changes and CWatM runs the file "
                                          "on disk - save first or pass save_first=true.")
            mw.save_file()
            if self._dirty():
                raise CommandError("Saving before the run failed.")
        path = mw.file_manager.get_current_file_path()
        from src.gui.utils import run_guard
        try:
            with open(path, encoding="utf-8", errors="ignore") as handle:
                problems = run_guard.output_problems(handle.read())
        except OSError as exc:
            raise CommandError(f"Cannot read {path}: {exc}") from exc
        if problems:
            raise CommandError("CWatM would refuse these output entries (Error 135): "
                               + "; ".join(f"{p[1]}: '{p[2]}' ({p[3]})" for p in problems))
        mw.run_cwatm(extended_errors=bool(extended_errors))
        if not mw.cwatm_running:
            raise CommandError("The run did not start - see the output box.",
                               claude="The run did not start - see get_output.")
        return {"started": True, "settings": path,
                "next": "poll run_status every few seconds"}

    # ------------------------------------------------------------ show

    VIEWER_CLASSES = {
        "timeseries": ("src.gui.widgets.analysis_timeseries", "TimeseriesWindow"),
        "netcdf": ("src.gui.widgets.analysis_netcdf", "NetcdfWindow"),
        "watercycle": ("src.gui.widgets.analysis_watercycle", "WatercycleWindow"),
        "flowdiagram": ("src.gui.widgets.analysis_flowdiagram", "FlowDiagramWindow"),
    }

    def cmd_open_viewer(self, viewer, path=None):
        mw = self.mw
        plain = {"basin": mw.show_basin, "output_explorer": mw.open_output_explorer,
                 "journal": mw.open_run_ledger, "options": mw.open_options_window,
                 "pathout_folder": mw.open_pathout_folder}
        if viewer in plain:
            if viewer in ("basin", "options"):
                self._need_file()
            QTimer.singleShot(0, plain[viewer])
            return {"opened": viewer}
        if viewer not in self.VIEWER_CLASSES:
            raise CommandError(f"Unknown viewer: {viewer}")
        if not path:
            raise CommandError(f"The {viewer} viewer needs a path.")
        if not os.path.isabs(path):
            path = os.path.join(self._pathout(), path)
        if not os.path.isfile(path):
            raise CommandError(f"File not found: {path}")
        module_name, class_name = self.VIEWER_CLASSES[viewer]
        caller = self.caller

        def _open():
            try:
                import importlib
                cls = getattr(importlib.import_module(module_name), class_name)
                win = cls(path, mw)
                win.setAttribute(Qt.WA_DeleteOnClose)
                win.exec()
            except Exception as exc:
                log.warning("%s: opening %s failed", caller, viewer, exc_info=True)
                mw.append_to_cwatminfo(f"{caller}: could not open {path}: {exc}", True)

        QTimer.singleShot(0, _open)
        return {"opened": viewer, "path": path}
