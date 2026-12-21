"""
CWatM run control for the CWatM GUI main window.

Extracted verbatim from main_window.py: starting/stopping the threaded CWatM run,
progress/finished/error handling, run-log file handling, menu locking while a run
is active, RUN-button styling, and post-run resource cleanup. Mixed into
CWatMMainWindow - all state lives on the main window instance.
"""

import os
import sys
import gc
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.gui.utils.cwatm_worker import CWatMWorker
from src.gui.utils.cwatm_process_worker import CWatMProcessWorker
from src.gui.utils import display_format
from src.gui.utils import i18n
from src.gui.utils import model_launcher
from src.gui.utils import run_ledger
from src.gui.utils import theme
from src.gui.utils.gui_log import get_logger

log = get_logger("run_controller")


class RunControllerMixin:
    """Run/stop CWatM, track its progress and clean up afterwards."""

    # ------------------------------------------- user-defined model (Expert tick)
    def refresh_model_indicator(self):
        """Show in red next to RUN CWATM when the main run uses a USER-DEFINED CWatM
        (Windowed Run ▸ gear ▸ User defined + the Expert tick); hidden otherwise."""
        label = getattr(self, "model_indicator_label", None)
        if label is None:
            return
        try:
            cmd = model_launcher.main_run_user_command()
        except Exception:
            log.debug("reading the model choice failed", exc_info=True)
            cmd = None
        if cmd is None:
            label.setText("")
            label.setToolTip("")
            label.setVisible(False)
            self.run_cwatm_button.setToolTip("")
            return
        short = os.path.basename(cmd.strip().strip('"')) or cmd
        label.setText(f"⚠ User-defined CWatM: {short}")
        tip = ("RUN CWATM and Run CWatM + error message run a user-defined CWatM:\n"
               f"{cmd}\n\nChange it in RUN CWATM ▸ Windowed Run CWatM ▸ ⚙ "
               "(untick the red Expert box for the standard CWatM).")
        label.setToolTip(tip)
        self.run_cwatm_button.setToolTip(tip)
        label.setStyleSheet(
            f"QLabel {{ color: {theme.c('out_error')}; font-weight: bold; }}")
        label.setVisible(True)

    def _main_run_command(self):
        """``None`` = the standard CWatM, or ``(program, prefix_args)`` of the
        user-defined model. Raises ValueError (with the reason) when the user-defined
        model is chosen but cannot be started."""
        cmd = model_launcher.main_run_user_command()
        if cmd is None:
            return None
        if not getattr(self, "_run_subprocess_enabled", True):
            raise ValueError("'Run model in separate process' is off - an outside "
                             "CWatM can only run as its own process.")
        from src.gui.utils.cwatm_process_worker import _console_python
        return model_launcher.parse_command(cmd, _console_python())

    def open_hidden_run(self, settings_path=None):
        """RUN CWATM > Windowed Run CWatM: open an independent window that runs CWatM
        in its own OS process, pre-loaded with `settings_path` (default: the current
        settings file). It does not touch the main run or the main GUI, and several
        can be open/running at once."""
        # Lazy import (fast-startup rule): only pulls light Qt/subprocess modules.
        from src.gui.widgets.hidden_run_window import HiddenRunWindow
        if not hasattr(self, "_hidden_run_windows"):
            self._hidden_run_windows = []  # keep refs so the non-modal windows live
        win = HiddenRunWindow(self, settings_path or None)
        # Drop the reference when the window is closed so the list does not grow.
        win.destroyed.connect(
            lambda *_: self._hidden_run_windows.remove(win)
            if win in self._hidden_run_windows else None)
        self._hidden_run_windows.append(win)
        win.show()
        win.raise_()
        win.activateWindow()

    def open_accelerator_run(self):
        """RUN CWATM > Run CWatM on Accelerator: a non-modal window that dispatches the
        headless CWatM image as an Accelerator job on a settings file already in an
        Accelerator project (mounted in the job - nothing is copied)."""
        from src.gui.widgets.accelerator_run_window import AcceleratorRunWindow
        if not hasattr(self, "_accelerator_run_windows"):
            self._accelerator_run_windows = []
        win = AcceleratorRunWindow(self)
        win.destroyed.connect(
            lambda *_: self._accelerator_run_windows.remove(win)
            if win in self._accelerator_run_windows else None)
        self._accelerator_run_windows.append(win)
        win.show()
        win.raise_()
        win.activateWindow()

    def _run_guard_ok(self, file_path, title, what):
        """run_guard on the settings file on disk (what the model reads); True = the
        model may be started with it - i.e. CWatM would accept every output entry."""
        from src.gui.utils import run_guard
        try:
            with open(file_path, encoding="utf-8", errors="ignore") as f:
                content = f.read()
        except OSError:
            return True          # unreadable: the model reports that itself
        ok = run_guard.confirm_safe_to_run(self, content, title, what)
        if not ok:
            self.status_bar.showMessage(f"{title}: not started - see the message")
        return ok

    def create_run_batch_file(self):
        """RUN CWATM > Create batch: write a standalone .bat file that runs the
        current settings file with CWatM (CWatM_model.exe frozen, the venv python
        from source) and nothing else - no Qt, no GUI - so a run can be scheduled,
        handed to someone without the GUI, or launched from Explorer with a
        double-click. Same launch mechanism as a normal Run CWATM
        (cwatm_process_worker.model_command), plus '-l' and a trailing 'pause' so
        the console window stays open to show the result. Lets the user pick the
        destination filename (default: the working directory + the suggested
        name) and opens the containing folder afterwards."""
        if not self.file_manager.has_file_loaded():
            self.status_bar.showMessage("No settings file loaded")
            return
        file_path = self.file_manager.get_current_file_path()
        if not file_path:
            self.status_bar.showMessage("No settings file information available")
            return

        # The batch file runs the file on DISK (like Check Data) - warn the same
        # way if there are unsaved edits, so it does not silently run stale content.
        if getattr(self, "_is_dirty", False):
            answer = QMessageBox.question(
                self, "Create batch",
                "The settings file has unsaved changes.\n\n"
                "The batch file will run CWatM on the saved version on disk, not "
                "what you see.\n\nSave it first and then create the batch file?",
                QMessageBox.Save | QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Save)
            if answer == QMessageBox.Cancel:
                return
            if answer == QMessageBox.Save:
                try:
                    self.save_file()
                except Exception as e:  # noqa: BLE001
                    QMessageBox.warning(self, "Create batch", f"Saving failed:\n{e}")
                    return
                if getattr(self, "_is_dirty", False):
                    self.status_bar.showMessage(
                        "The file was not saved - batch file not created")
                    return

        # the .bat runs the model without the GUI - catch a bad output entry here
        if not self._run_guard_ok(file_path, "Create batch", "create the batch file"):
            return

        from src.gui.utils.batch_file_creator import (
            build_batch_script, suggested_batch_name)
        start_dir = self.working_dir() or os.path.dirname(os.path.abspath(file_path))
        default_path = os.path.join(start_dir, suggested_batch_name(file_path))
        batch_path, _filter = QFileDialog.getSaveFileName(
            self, "Create batch file", default_path, "Batch files (*.bat)")
        if not batch_path:
            return
        if not batch_path.lower().endswith(".bat"):
            batch_path += ".bat"

        try:
            content = build_batch_script(file_path, self.working_dir() or start_dir)
            with open(batch_path, "w", encoding="utf-8", newline="") as f:
                f.write(content)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(
                self, "Create batch",
                f"Could not write the batch file:\n{batch_path}\n\n{e}")
            return

        self.status_bar.showMessage(f"Batch file created: {batch_path}")
        self.append_to_cwatminfo(f"Batch file created: {batch_path}\n")

        from src.gui.utils.open_path import open_path
        folder = os.path.dirname(os.path.abspath(batch_path))
        if not open_path(folder):
            log.warning("could not open batch-file folder: %s", folder)

    def run_cwatm(self, *, extended_errors=False):
        """Handle CWatM button click - run or stop CWatM model.

        extended_errors: RUN CWATM > Run CWatM + error message - adds CWatM's '-e'
        flag (error messages with the code lines where the error occurred).
        Keyword-only so a button's clicked(bool) can never set it."""
        if self.cwatm_running:
            # If CWatM is running, stop it
            self.stop_cwatm_execution()
            return
            
        # Close open windows before starting CWatM
        self.close_subsidiary_windows()
            
        # If not running, start CWatM
        if not self.file_manager.has_file_loaded():
            self.status_bar.showMessage("No settings file loaded")
            return

        # Apply any pending (debounced) field changes before running
        self._flush_pending_field_changes()

        # Get current file path and name
        file_path = self.file_manager.get_current_file_path()
        
        if not file_path:
            self.status_bar.showMessage("No settings file information available")
            print("No settings file available for CWatM execution")
            return

        # Output entries CWatM would refuse (Error 135), named before the model
        # starts - checks the file on DISK, which is what the model reads.
        if not self._run_guard_ok(file_path, "Run CWatM", "run"):
            return

        # Which CWatM: the standard one, or (Expert tick) the user-defined model
        try:
            user_command = self._main_run_command()
        except ValueError as e:
            QMessageBox.warning(
                self, "Run CWatM",
                "The main run is set to a user-defined CWatM (RUN CWATM ▸ Windowed "
                f"Run CWatM ▸ ⚙), but it cannot be started:\n\n{e}")
            return

        # Clear previous output first
        self._pending_output.clear()
        self._last_was_progress = False
        self.cwatminfo_box.clear()  # placeholder text shows again

        # Setup output file if the Configure > "Write output" menu item is ticked.
        # Location is the custom file (Configure > Set output box file) or the default
        # <PathOut>/cwatm_out.txt. Read the mirrored bool so a deleted QAction C++
        # object can never crash the run. The file handle is opened once here and kept
        # open for the whole run (closed in _finalize_output_file) - per-line
        # open/append/flush was a real slowdown on network shares.
        try:
            _write_output = self.write_output_action.isChecked()
        except RuntimeError:
            _write_output = getattr(self, "_write_output_enabled", False)
        self._close_output_file_handle()  # safety: never leak a handle from a previous run
        if _write_output:
            self.output_file_path = self._output_file()
            # Make sure the target folder exists
            try:
                os.makedirs(os.path.dirname(self.output_file_path), exist_ok=True)
            except Exception:
                log.warning("could not create run-log directory", exc_info=True)
            # Append a header block to the output file (do not overwrite previous runs
            # and do not show these lines in the output box).
            try:
                self._output_file_handle = open(self.output_file_path, 'a', encoding='utf-8')
                self._output_file_handle.write("=================================\n")
                self._output_file_handle.write(time.strftime('%Y-%m-%d %H:%M:%S') + "\n")
                self._output_file_handle.write("---------------------------------\n")
                self._output_file_handle.flush()
                print(f"Writing output to file: {self.output_file_path}")
            except Exception as e:
                print(f"Error creating output file: {e}")
                self._close_output_file_handle()
                self.output_file_path = None
        else:
            self.output_file_path = None
        
        # Reset progress clock to 0 and start the elapsed/remaining display.
        # A 1-second timer keeps "elapsed" ticking between progress signals (which
        # only arrive once per model timestep and can be minutes apart).
        self.progress_clock.setValue(0)
        # Reset the live discharge sparkline for the new run
        spark = getattr(self, "discharge_sparkline", None)
        if spark is not None:
            spark.clear()
        self._run_start_time = time.time()
        # Capture facts for the Run Ledger (logged on finish/error/stop). The
        # settings content the run uses is the file on disk - snapshot it so Compare
        # settings can diff exactly what ran, even if the file is edited later.
        run_content = None
        try:
            with open(file_path, encoding="utf-8", errors="ignore") as _f:
                run_content = _f.read()
        except Exception:
            run_content = None
        self._run_ledger_ctx = {
            "settings": file_path,
            "title": self._current_settings_title(),
            "pathout": self._resolved_pathout_dir() or "",
            "started_at": self._run_start_time,
            "content": run_content,
        }
        self._last_progress_value = 0
        self.progress_clock.set_time_lines("elapsed 0:00:00")
        if getattr(self, "_run_time_timer", None) is None:
            self._run_time_timer = QTimer(self)
            self._run_time_timer.setInterval(1000)
            self._run_time_timer.timeout.connect(self._on_run_time_tick)
        self._run_time_timer.start()

        print(f"Starting CWatM with settings file: {file_path}")
        if user_command is None:
            self.status_bar.showMessage(f"Settings file: {file_path} - Starting run")
        else:
            # user-defined CWatM (Expert tick): name the whole model command
            self.status_bar.showMessage(
                "CWatM: %s   Settings file: %s - Starting run" % (
                    model_launcher.display(user_command[0], user_command[1]),
                    file_path))
        
        # Set running state
        self.cwatm_running = True
        self.set_cwatm_button_running_state()
        self._plugin_event("run_started", {"settings": file_path})

        # Disable the menu tools while CWatM runs (re-enabled on finish/error)
        self._set_tools_enabled(False)

        # Create and start the worker. Default: a separate OS process (report
        # §3.1 - real Stop, crash isolation, fresh interpreter each run); the
        # Configure > "Run model in separate process" toggle falls back to the
        # old in-process QThread worker.
        if user_command is None:
            flags = ['-lg', '-e'] if extended_errors else ['-lg']
        else:
            flags = model_launcher.USER_FLAGS + (['-e'] if extended_errors else [])
        if extended_errors:
            print("Extended error messages on (-e)")
        # A user-defined model sends no progress markers: the date in its
        # per-timestep line drives the clock (output_box.append_to_cwatminfo).
        self._user_model_window = (model_launcher.run_window(run_content or "")
                                   if user_command is not None else None)
        if user_command is not None:
            self.append_to_cwatminfo(
                "Model (user defined): %s\n" % model_launcher.display(
                    user_command[0], list(user_command[1]) + [file_path] + flags),
                True)
        run_path = self._local_run_copy(file_path, run_content)
        if getattr(self, "_run_subprocess_enabled", True):
            # Run from the working directory (File > Change Working Dir; by default
            # the settings file's own folder) so relative paths resolve from there.
            self.cwatm_worker = CWatMProcessWorker(
                run_path, self, working_dir=self.working_dir() or None,
                flags=flags, command=user_command)
        else:
            self.cwatm_worker = CWatMWorker(run_path, flags, self)
            self._in_process_run_used = True      # only then is there anything to clean up
        self.cwatm_worker.finished.connect(self.on_cwatm_finished)
        self.cwatm_worker.error.connect(self.on_cwatm_error)
        self.cwatm_worker.progress.connect(self.on_cwatm_progress)
        self.cwatm_worker.start()
    
    def _local_run_copy(self, file_path, content):
        """Settings written for Accelerator name their data ``/mnt/wdrv/...``. When the
        Accelerator project is mounted as drive W:, the local run reads a **temporary copy**
        next to the file with those paths turned into ``W:\\...`` - the user's file is not
        touched, and the Journal still names the original. Returns the path to run."""
        self._drop_local_run_copy()
        if not content or "/mnt/wdrv" not in content:
            return file_path
        try:
            from src.gui.utils import accelerator_mount, accelerator_run
            if not accelerator_mount.is_mounted():
                return file_path
            converted, count = accelerator_run.to_drive_paths(content)
            if not count:
                return file_path
            folder, name = os.path.split(file_path)
            copy = os.path.join(folder, f".{name}.local_run.ini")
            with open(copy, "w", encoding="utf-8", newline="") as handle:
                handle.write(converted)
        except Exception:
            log.warning("could not make the local copy with drive paths", exc_info=True)
            return file_path
        self._local_run_tmp = copy
        self.append_to_cwatminfo(
            i18n.tr(f"Paths /mnt/wdrv/... were turned into the mounted drive W: for this run "
                    f"(lines: {count}); your file is unchanged.") + "\n")
        return copy

    def _drop_local_run_copy(self):
        copy = getattr(self, "_local_run_tmp", None)
        self._local_run_tmp = None
        if copy:
            try:
                os.remove(copy)
            except OSError:
                log.debug("local run copy already gone", exc_info=True)

    def on_cwatm_progress(self, value):
        """Handle CWatM execution progress updates (queued signal on the GUI thread;
        the event loop repaints once this slot returns - no processEvents needed)."""
        self.progress_clock.setValue(value)
        self._last_progress_value = value
        self._update_run_time_label(value)

    # ------------------------------------------------------ elapsed / remaining time
    @staticmethod
    def _fmt_duration(seconds):
        """Format seconds as h:mm:ss."""
        seconds = max(0, int(seconds))
        return f"{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"

    def _on_run_time_tick(self):
        """1-second heartbeat: refresh elapsed/remaining with the last known progress."""
        self._update_run_time_label(getattr(self, "_last_progress_value", 0))

    def _update_run_time_label(self, value):
        """Refresh the 'elapsed' / 'remaining' lines shown INSIDE the progress
        clock face. The remaining time is a linear estimate from the completed
        fraction."""
        if self._run_start_time is None:
            return
        elapsed = time.time() - self._run_start_time
        lines = [f"elapsed {self._fmt_duration(elapsed)}"]
        if 0 < value < 100:
            remaining = elapsed * (100 - value) / value
            lines.append(f"remaining ~{self._fmt_duration(remaining)}")
        self.progress_clock.set_time_lines(*lines)

    def _finish_run_time_label(self, prefix):
        """Freeze the time display when the run ends (finished / failed / stopped)."""
        timer = getattr(self, "_run_time_timer", None)
        if timer is not None:
            timer.stop()
        if self._run_start_time is not None:
            elapsed = time.time() - self._run_start_time
            self.progress_clock.set_time_lines(f"{prefix} {self._fmt_duration(elapsed)}")
            self._run_start_time = None



    def _current_settings_title(self):
        """The settings ``Title`` value from the current editor content, or ""."""
        try:
            content = self.text_area.toPlainText()
        except Exception:
            return ""
        for line in content.split("\n"):
            s = line.strip()
            if not s or s[0] in "#;[" or "=" not in s:
                continue
            key, value = s.split("=", 1)
            if key.strip().lower() == "title":
                return value.strip()
        return ""

    def _log_run_to_ledger(self, success, last_dis, kind="run"):
        """Append this run to the Run Ledger (best-effort; never breaks the run)."""
        ctx = getattr(self, "_run_ledger_ctx", None)
        if not ctx:
            return
        self._run_ledger_ctx = None  # log a run only once
        try:
            last = None
            if last_dis is not None:
                try:
                    last = float(last_dis)
                except (TypeError, ValueError):
                    last = None
            # The run-log file, when this run wrote one (Preferences ▸ Output ▸ Write
            # output box) - the Journal of Runs offers it as "Show log".
            log_path = ctx.get("log")
            if not log_path:
                try:
                    if self.write_output_action.isChecked():
                        log_path = self._output_file_override or self._default_output_file()
                except Exception:
                    log_path = None
            run_ledger.add_entry(run_ledger.make_entry(
                ctx.get("settings"), ctx.get("title"), ctx.get("pathout"),
                ctx.get("started_at"), success, last, kind=kind,
                content=ctx.get("content"), log_path=log_path))
        except Exception:
            log.debug("run-ledger logging failed", exc_info=True)

    def _close_output_file_handle(self):
        """Close the run-log file handle if one is open. Safe to call at any time."""
        fh = self._output_file_handle
        self._output_file_handle = None
        if fh is not None:
            try:
                fh.close()
            except Exception:
                log.debug("run-log close failed", exc_info=True)

    def _open_output_file_note(self, label):
        """Open the output-box log file (append) for a non-run note - e.g. the
        Check settingsfile summary - so that, when Configure ▸ 'Write output box'
        is on, whatever is printed via append_to_cwatminfo is also written to the
        file. Writes the same header block as a run and returns True if a handle
        was opened (the caller must call _finalize_output_file afterwards).

        No-op (returns False) if a handle is already open (a run is writing the
        file): append_to_cwatminfo then just appends to that active log."""
        if self._output_file_handle is not None:
            return False
        self.output_file_path = self._output_file()
        try:
            os.makedirs(os.path.dirname(self.output_file_path), exist_ok=True)
            self._output_file_handle = open(self.output_file_path, 'a', encoding='utf-8')
            self._output_file_handle.write("=================================\n")
            self._output_file_handle.write(
                time.strftime('%Y-%m-%d %H:%M:%S') + f"  {label}\n")
            self._output_file_handle.write("---------------------------------\n")
            self._output_file_handle.flush()
            return True
        except Exception:
            log.warning("could not open output file for note", exc_info=True)
            self._close_output_file_handle()
            self.output_file_path = None
            return False

    def _finalize_output_file(self):
        """Append a trailing blank line to the output-box file after a run's content
        (not shown in the output box) and close the run-log file handle."""
        if self._output_file_handle is not None:
            try:
                self._output_file_handle.write("\n")
            except Exception:
                log.debug("run-log trailer not written", exc_info=True)
            self._close_output_file_handle()

    def on_cwatm_finished(self, success, last_dis):
        self._drop_local_run_copy()
        """Handle CWatM execution completion"""
        if success:
            # Format last discharge with the global display decimals
            try:
                last_dis_formatted = display_format.fmt(last_dis) if last_dis is not None else "N/A"
            except (ValueError, TypeError):
                last_dis_formatted = str(last_dis) if last_dis is not None else "N/A"

            print(f"CWatM completed successfully.")
            self.status_bar.showMessage(f"CWatM success: {success}  last discharge: {last_dis_formatted}")
        else:
            print("CWatM execution failed")
            self.status_bar.showMessage("CWatM execution failed")

        # Trailing blank line in the output file after the run's content
        self._finalize_output_file()
        self._log_run_to_ledger(success, last_dis)
        self._finish_run_time_label("run time")

        # Reset state but keep progress clock value
        self.cwatm_running = False
        self.cwatm_worker = None
        # Don't reset progress clock - keep final completion percentage
        self.set_cwatm_button_ready_state()

        self._set_tools_enabled(True)

    def on_cwatm_error(self, error_message):
        self._drop_local_run_copy()
        """Handle CWatM execution error"""
        print(f"CWatM execution error: {error_message}", file=sys.stderr)
        self.status_bar.showMessage(f"CWatM execution error: {error_message}")

        # Trailing blank line in the output file after the run's content
        self._finalize_output_file()
        self._log_run_to_ledger(False, None)
        self._finish_run_time_label("failed after")

        # Clean up file operations after error - only for the in-process worker
        # (a subprocess owns its files; the OS reclaims them when it exits)
        if not isinstance(self.cwatm_worker, CWatMProcessWorker):
            self.cleanup_file_operations()
        
        # Reset state but keep progress clock value
        self.cwatm_running = False
        self.cwatm_worker = None
        # Don't reset progress clock - keep progress where error occurred
        self.set_cwatm_button_ready_state()
        
        self._set_tools_enabled(True)

    def _set_tools_enabled(self, enabled):
        """While CWatM runs, keep all functionality available except **Save** (the
        run uses the file on disk, so overwriting it mid-run is disallowed). Only the
        Save button and the File > Save .ini menu action are greyed out; Save As stays
        available. Re-enabled when the run finishes, errors, or is stopped."""
        # Save button (left window) - grey out while running, restore afterwards.
        btn = getattr(self, "save_button", None)
        if btn is not None:
            try:
                btn.setEnabled(enabled)
            except RuntimeError:
                log.debug("_set_tools_enabled: ignored", exc_info=True)
        # File > Save .ini menu action.
        act = getattr(self, "_save_menu_action", None)
        if act is not None:
            try:
                act.setEnabled(enabled)
            except RuntimeError:
                log.debug("_set_tools_enabled: ignored", exc_info=True)

    def set_cwatm_button_running_state(self):
        """Set RUN CWatM button to running state (light red)"""
        self._run_btn_state = "running"
        self.run_cwatm_button.setText("STOP CWatM")
        self.run_cwatm_button.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, 
                    stop:0 #e74c3c, stop:1 #c0392b);
                border: 2px solid #c0392b;
                border-radius: 8px;
                color: white;
                font-weight: 600;
                font-size: 13px;
                padding: 8px 16px;
                min-height: 32px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, 
                    stop:0 #ec7063, stop:1 #a93226);
                border-color: #a93226;
            }
            QPushButton:pressed {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, 
                    stop:0 #c0392b, stop:1 #922b21);
                border-color: #922b21;
            }
        """)
        
    def set_cwatm_button_ready_state(self):
        """Set RUN CWatM button to ready state (blue)"""
        self._run_btn_state = "ready"
        self.run_cwatm_button.setText("RUN CWatM")
        self.run_cwatm_button.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, 
                    stop:0 #2980b9, stop:1 #3498db);
                border: 2px solid #3498db;
                border-radius: 8px;
                color: white;
                font-weight: 600;
                font-size: 13px;
                padding: 8px 16px;
                min-height: 32px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, 
                    stop:0 #3498db, stop:1 #5dade2);
                border-color: #5dade2;
            }
            QPushButton:pressed {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, 
                    stop:0 #2471a3, stop:1 #2980b9);
                border-color: #2471a3;
            }
            QPushButton:disabled {
                background: #bdc3c7;
                color: #7f8c8d;
                border: 2px solid #95a5a6;
            }
        """)
        
    def stop_cwatm_execution(self):
        """Stop CWatM execution and clean up file operations"""
        if self.cwatm_running and isinstance(self.cwatm_worker, CWatMProcessWorker):
            # Subprocess run: Stop is a real kill - immediate, works even when the
            # model hangs in C code, and needs no in-GUI file cleanup.
            try:
                self.cwatm_worker.stop()
                self._drop_local_run_copy()
                print("CWatM process stopped (killed) by user", file=sys.stderr)
                self.status_bar.showMessage("CWatM execution stopped by user")
            except Exception as e:
                print(f"Error stopping CWatM process: {e}", file=sys.stderr)
                self.status_bar.showMessage(f"Error stopping CWatM: {e}")
        elif self.cwatm_running and self.cwatm_worker:
            try:
                # Request worker thread to stop
                self.cwatm_worker.stop()
                print("CWatM execution stop requested by user", file=sys.stderr)
                self.status_bar.showMessage("Stopping CWatM execution...")
                
                # Clean up file operations immediately
                self.cleanup_file_operations()
                
                # Disconnect signals to prevent issues during termination
                try:
                    self.cwatm_worker.finished.disconnect()
                    self.cwatm_worker.error.disconnect() 
                    self.cwatm_worker.progress.disconnect()
                except Exception:
                    log.debug("worker signals already disconnected")
                
                # Wait a longer time for graceful stop
                if self.cwatm_worker.wait(5000):  # Wait up to 5 seconds
                    print("CWatM execution stopped gracefully", file=sys.stderr)
                else:
                    # Force terminate if not stopped gracefully
                    print("Forcing CWatM thread termination...", file=sys.stderr)
                    self.cwatm_worker.terminate()
                    
                    # Wait for termination to complete
                    if self.cwatm_worker.wait(2000):  # Wait 2 more seconds after terminate
                        print("CWatM execution terminated", file=sys.stderr)
                    else:
                        print("CWatM thread termination timed out", file=sys.stderr)
                    
                    # Additional cleanup after force termination
                    self.cleanup_file_operations()
                    
                self.status_bar.showMessage("CWatM execution stopped by user")
            except Exception as e:
                print(f"Error stopping CWatM: {str(e)}", file=sys.stderr)
                self.status_bar.showMessage(f"Error stopping CWatM: {str(e)}")

        # Close the run-log file (trailing blank line) - the run is over
        self._finalize_output_file()
        self._log_run_to_ledger(False, None, kind="stopped")
        self._finish_run_time_label("stopped after")

        # Reset state but keep progress clock value
        self.cwatm_running = False
        
        # Clear the worker reference safely
        if self.cwatm_worker:
            self.cwatm_worker.deleteLater()
            self.cwatm_worker = None
            
        # Don't reset progress clock - keep progress where execution was stopped
        self.set_cwatm_button_ready_state()

        # Re-enable the menu tools after the run is stopped
        self._set_tools_enabled(True)

    

    def cleanup_file_operations(self):
        """Clean up all open file operations including netCDF files.

        Only after a run in THIS process (the in-process fallback): the default subprocess
        run owns its files and the OS reclaims them. Without that, the walk over
        ``gc.get_objects()`` would close every open file of the GUI process - a viewer's
        NetCDF dataset, a log, and under pytest its own capture file, which later crashed the
        whole test session (access violation / heap corruption on Windows)."""
        if not getattr(self, "_in_process_run_used", False):
            return
        try:
            print("Cleaning up file operations...", file=sys.stderr)
            
            # 1. Close all netCDF files
            self._cleanup_netcdf_files()
            
            # 2. Close any other file handles
            self._cleanup_general_files()
            
            # 3. Force garbage collection to clean up unreferenced objects
            gc.collect()
            
            print("File cleanup completed", file=sys.stderr)
            
        except Exception as e:
            print(f"Error during file cleanup: {str(e)}", file=sys.stderr)
    
    def _cleanup_netcdf_files(self):
        """Specifically clean up netCDF4 files"""
        try:
            import netCDF4
            
            # Get all netCDF4 Dataset objects and close them
            for obj in gc.get_objects():
                if isinstance(obj, netCDF4.Dataset):
                    try:
                        if not obj._isopen:
                            continue
                        obj.close()
                    except Exception as e:
                        print(f"Error closing netCDF file: {str(e)}", file=sys.stderr)
                        
        except ImportError:
            # netCDF4 not available
            log.debug("_cleanup_netcdf_files: ignored", exc_info=True)
        except Exception as e:
            print(f"Error in netCDF cleanup: {str(e)}", file=sys.stderr)
    
    def _protected_file_objects(self):
        """File-like objects that must NEVER be closed by the generic cleanup:
        the process std streams, the GUI log-file stream and the run-log handle.
        (Closing sys.stdout/stderr kills all further output; closing the logging
        stream silently disables the diagnostic log.)"""
        import logging
        roots = [sys.stdin, sys.stdout, sys.stderr,
                 sys.__stdin__, sys.__stdout__, sys.__stderr__,
                 self._output_file_handle]
        for handler in logging.getLogger("cwatm_gui").handlers:
            roots.append(getattr(handler, "stream", None))
        # Include the wrapped layers (TextIOWrapper -> BufferedWriter -> FileIO):
        # closing an inner layer breaks the outer stream just the same.
        protected = set()
        for obj in roots:
            while obj is not None and obj not in protected:
                protected.add(obj)
                obj = getattr(obj, "buffer", None) or getattr(obj, "raw", None)
        return protected

    def _cleanup_general_files(self):
        """Close file handles left open by an interrupted CWatM run. Skips the
        process/log streams (see _protected_file_objects) - closing those broke all
        subsequent output and logging."""
        try:
            import io

            protected = self._protected_file_objects()
            for obj in gc.get_objects():
                if isinstance(obj, io.IOBase) and obj not in protected:
                    try:
                        if not obj.closed:
                            obj.close()
                    except Exception as e:
                        print(f"Error closing file handle: {str(e)}", file=sys.stderr)

        except Exception as e:
            print(f"Error in general file cleanup: {str(e)}", file=sys.stderr)
