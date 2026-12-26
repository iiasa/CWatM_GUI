"""RUN CWATM > Run CWatM on Accelerator.

A non-modal window that runs CWatM **on IIASA's Accelerator**, on a settings file that
already lies in an Accelerator project (mounted in the job as ``/mnt/wdrv`` - nothing is
copied). Logic lives in ``src/gui/utils/accelerator_run.py`` (no Qt); this file is the
window and the worker thread that dispatches the job and watches its log.

Stop only stops *watching* - Accelerator offers no cancel call through the API used
here, so the job itself runs to its end or its timeout.
"""

import os
import time

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QFileDialog, QInputDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QVBoxLayout, QApplication, QToolButton,
)

from src.gui.utils import accelerator_auth, accelerator_mount, accelerator_run, i18n, theme
from src.gui.utils.gui_log import get_logger
from src.gui.utils.window_geometry import GeometryMemoryMixin, scaled_default_size

log = get_logger("accelerator_run_window")

# What was typed last, kept for the session only (on the main window) - the project and
# path are not written anywhere (no new stored data, see the privacy notice).
_LAST_ATTR = "_accelerator_run_last"


class AcceleratorRunWorker(QThread):
    """Dispatch the job, then poll its log until Accelerator says it is done."""

    dispatched = Signal(str)            # job id
    update = Signal(object, str)        # parsed state (dict), log text
    failed = Signal(str)                # readable reason
    finished_run = Signal(object, str)  # final parsed state, log text
    retrying = Signal(str, str, int, int)   # dead job id, reason, attempt, attempts

    def __init__(self, project, settings_path, name, timeout, content=None, parent=None,
                 wait=None, pause=None, attempts=None):
        super().__init__(parent)
        self._project, self._settings, self._name = project, settings_path, name
        self._timeout = timeout
        self._content = content
        # read at call time (not as defaults) so the module values stay adjustable
        self._wait = accelerator_run.DEFAULT_WAIT_SECONDS if wait is None else wait
        self._pause = accelerator_run.RETRY_PAUSE_SECONDS if pause is None else pause
        self._attempts = accelerator_run.MAX_ATTEMPTS if attempts is None else attempts
        self._stop = False

    def stop(self):
        self._stop = True

    def _sleep(self, seconds):
        for _ in range(int(seconds * 4)):            # stoppable sleep
            if self._stop:
                return
            self.msleep(250)

    def run(self):
        """Dispatch and watch; when the cluster ends the job before it starts (it was
        preempted and Accelerator does not retry), dispatch a new one - within the wait time."""
        began = time.monotonic()
        attempt = 0
        while True:
            attempt += 1
            try:
                job_id = accelerator_run.dispatch(self._project, self._name, self._settings,
                                                  self._timeout, content=self._content)
            except accelerator_run.AcceleratorRunError as exc:
                self.failed.emit(str(exc))
                return
            except Exception as exc:                    # never leave the window waiting
                log.warning("dispatch failed", exc_info=True)
                self.failed.emit(f"{type(exc).__name__}: {exc}")
                return
            self.dispatched.emit(job_id)
            lost = self._watch(job_id)
            if lost is None:
                return
            out_of_time = time.monotonic() - began + self._pause > self._wait
            if attempt >= self._attempts or out_of_time:
                log.info("job %s lost (%s), no more attempts", job_id, lost)
                self.failed.emit(f"Job {job_id} was ended by a busy cluster and not retried. "
                                 "Please try again later.")
                return
            self.retrying.emit(job_id, lost, attempt, self._attempts)
            self._sleep(self._pause)
            if self._stop:
                return

    def _watch(self, job_id):
        """Poll the job. Returns ``None`` when the run ended or was stopped, or the reason
        when the cluster lost the job before it started."""
        polls = accelerator_run.max_polls(self._timeout)
        for i in range(polls):
            if self._stop:
                return None
            try:
                parsed, text, completed = accelerator_run.fetch_job_log(self._project, job_id)
            except accelerator_run.AcceleratorRunError as exc:
                log.info("log poll failed (will retry): %s", exc)
                completed = False                   # transient - keep watching
            else:
                self.update.emit(parsed, text)
                if parsed.get("lost"):
                    return parsed["lost"]
                if completed:
                    self.finished_run.emit(parsed, text)
                    return None
            self._sleep(accelerator_run.POLL_INTERVAL_SECONDS)
        self.failed.emit("Stopped watching: the job did not report an end in time. "
                         "Check it in Accelerator.")
        return None


class _CommandWorker(QThread):
    """Run one ``accli`` command (the drive: mount, unmount, login) off the GUI thread."""

    done = Signal(bool, str)

    def __init__(self, command, stdin_text=None, parent=None):
        super().__init__(parent)
        self._command, self._stdin = command, stdin_text

    def run(self):
        ok, text = accelerator_mount.run(self._command, self._stdin)
        self.done.emit(ok, text)


class AcceleratorDownloadWorker(QThread):
    """Download every file of a project folder (the run's results) to a local folder."""

    progress = Signal(int, int, str)    # file number, number of files, name
    done = Signal(str, int)             # local folder, files saved
    failed = Signal(str)

    def __init__(self, project, folder, destination, parent=None):
        super().__init__(parent)
        self._project, self._folder, self._dest = project, folder, destination
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            files = accelerator_run.list_all_files(self._project, self._folder)
            if not files:
                self.failed.emit("No result files found in the output folder.")
                return
            for i, (path, _size) in enumerate(files, 1):
                if self._stop:
                    return
                self.progress.emit(i, len(files), os.path.basename(path))
                accelerator_run.download_file(
                    self._project, path,
                    accelerator_run.local_path(self._dest, self._folder, path),
                    lambda: self._stop)
        except accelerator_run.AcceleratorRunError as exc:
            self.failed.emit(str(exc))
            return
        except OSError as exc:                       # disk full, no permission, ...
            self.failed.emit(f"Could not save the results: {exc}")
            return
        except Exception as exc:
            log.warning("download failed", exc_info=True)
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.done.emit(self._dest, len(files))


class AcceleratorRunWindow(GeometryMemoryMixin, QDialog):
    def __init__(self, main_window, settings_path=""):
        super().__init__(main_window)
        self._main = main_window
        self._worker = None
        self._downloader = None
        self._mounter = None
        self._started = None
        self._output_dir = ""
        self._project_used = ""
        self.setWindowTitle("Run CWatM on Accelerator")
        self.setModal(False)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(Qt.Dialog | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        # the key carries a version: an older, much taller remembered size is not restored
        if not self._init_geometry_memory("accelerator_run_v2"):
            self.resize(*scaled_default_size(self, 760, 560))
        project, path = getattr(main_window, _LAST_ATTR, (accelerator_run.DEFAULT_PROJECT, ""))
        self._build_ui(project or accelerator_run.DEFAULT_PROJECT, path)

    # ------------------------------------------------------------------ UI
    def _build_ui(self, project, path):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        for text, name in (
                ("Run CWatM on Accelerator. Log in with the account button first.", "accNote"),
                ("Settings from the GUI (nothing is uploaded) or from the project. "
                 "Paths: /mnt/wdrv/\u2026", "accNote"),
                ("Small tests: mount as W: and run here. Large runs: run on Accelerator.",
                 "accNote")):
            note = QLabel(text)
            note.setObjectName(name)
            note.setWordWrap(True)
            lay.addWidget(note)
        # card 1: where the settings come from - folded away: for now the one project and the
        # settings open in the GUI are all that is needed; it opens by itself when it is not
        self.source_toggle = QToolButton()
        self.source_toggle.setText("Project and settings source")
        self.source_toggle.setCheckable(True)
        self.source_toggle.setAutoRaise(True)
        self.source_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.source_toggle.setArrowType(Qt.RightArrow)
        self.source_toggle.setCursor(Qt.PointingHandCursor)
        self.source_toggle.toggled.connect(self._show_source)
        lay.addWidget(self.source_toggle, 0, Qt.AlignLeft)
        card = QFrame()
        self.source_card = card
        card.setObjectName("loginCard")
        grid = QGridLayout(card)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.addWidget(self._step_label("Accelerator project:"), 0, 0)
        self.project_edit = QLineEdit(project)
        grid.addWidget(self.project_edit, 0, 1)
        self.use_editor = QCheckBox("Use the settings open in the GUI (nothing to upload)")
        self.use_editor.setToolTip(
            "Sends the settings text of the active tab together with the job, so the file "
            "need not lie in the project. Its paths must point to data inside the project "
            "(/mnt/wdrv/...).")
        self.use_editor.setChecked(bool(self._editor_text()))
        self.use_editor.toggled.connect(self._sync_source)
        grid.addWidget(self.use_editor, 1, 1)
        grid.addWidget(self._step_label("Settings file in the project:"), 2, 0)
        self.settings_edit = QLineEdit(path)
        self.settings_edit.setPlaceholderText("for example inhale/settings_CWatM_Danube_30min.ini")
        self.settings_edit.setToolTip(
            "The path of the settings .ini inside the project. The PathOut line of it is "
            "replaced by a folder of the job; the other paths in the file must point to "
            "data inside the project (as /mnt/wdrv/... or relative to it).")
        grid.addWidget(self.settings_edit, 2, 1)
        grid.setColumnStretch(1, 1)
        lay.addWidget(card)
        self._sync_source()
        self.source_toggle.setChecked(not self.use_editor.isChecked())   # open when it is needed
        self._show_source(self.source_toggle.isChecked())
        # card 2: the project as a drive
        drive_card = QFrame()
        drive_card.setObjectName("loginCard")
        drive = QHBoxLayout(drive_card)
        drive.setContentsMargins(16, 10, 16, 10)
        self.drive_label = QLabel("")
        self.drive_label.setObjectName("loginStep")
        self.drive_label.setWordWrap(True)       # a failure reason can be long
        # the mount message can be selected and copied (mouse, Ctrl+C, right-click ▸ Copy),
        # e.g. to pass the accli command or the error on to IT
        self.drive_label.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.drive_label.setCursor(Qt.IBeamCursor)
        drive.addWidget(self.drive_label, 1)
        self.mount_btn = QPushButton("Mount")
        self.mount_btn.clicked.connect(self._mount_clicked)
        drive.addWidget(self.mount_btn)
        lay.addWidget(drive_card)
        self._refresh_drive()
        row = QHBoxLayout()
        row.setSpacing(14)
        from src.gui.utils.progress_clock import ProgressClock
        self.own_clock = ProgressClock()              # the same % circle as in the main window
        self.own_clock.setFixedSize(110, 110)
        row.addWidget(self.own_clock)
        self.run_btn = QPushButton("Run on Accelerator")
        self.run_btn.setObjectName("loginPrimary")
        self.run_btn.clicked.connect(self._toggle)
        row.addWidget(self.run_btn)
        self.status = QLabel("")
        self.status.setObjectName("accNote")
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(5000)
        self.log_box.setObjectName("accLog")
        self.log_box.setMinimumHeight(90)          # the log takes what the window has left
        lay.addWidget(self.log_box, 1)
        self.auto_download = QCheckBox("Download the results automatically when the run has finished")
        self.auto_download.toggled.connect(self._auto_download_toggled)
        lay.addWidget(self.auto_download)
        out = QHBoxLayout()
        self.out_label = QLabel("")
        self.out_label.setObjectName("loginStep")
        self.out_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        out.addWidget(self.out_label, 1)
        self.download_btn = QPushButton("Download and open the results")
        self.download_btn.clicked.connect(self._download_results)
        self.download_btn.setVisible(False)
        out.addWidget(self.download_btn)
        self.copy_btn = QPushButton("Copy output folder")
        self.copy_btn.clicked.connect(self._copy_output)
        self.copy_btn.setVisible(False)
        out.addWidget(self.copy_btn)
        lay.addLayout(out)
        self._apply_style()

    @staticmethod
    def _step_label(text):
        label = QLabel(text)
        label.setObjectName("loginStep")
        return label

    def _apply_style(self):
        from src.gui.widgets.account_dialogs import card_style_sheet
        c = theme.c
        # cleared first: in the Normal theme Qt keeps the first sheet and ignores a longer
        # one set a moment later (same as the login dialog)
        self.setStyleSheet("")
        # the card look only in the new design; elsewhere the plain window as before
        card = card_style_sheet() if theme.new_design() else (
            f"QDialog {{ background-color: {c('window_bg')}; }}")
        self.setStyleSheet(card + f"""
            QLabel#accNote {{ color: {c('text_muted')}; }}
            QPlainTextEdit#accLog {{
                background-color: {c('out_bg')}; color: {c('out_text')};
                border: 1px solid {c('out_border')}; border-radius: 10px; padding: 8px;
                font-family: Consolas, monospace;
            }}
        """)

    # ---- the project as a drive (W:) ------------------------------------------------
    def _refresh_drive(self, note=""):
        mounted = accelerator_mount.is_mounted()
        if not accelerator_mount.available():
            self.drive_label.setText(
                "W: is mounted, but the tool 'accli' is not available here. Unmount it where "
                "it was mounted: accli mount stop W:" if mounted else
                "The tool 'accli' is not available in this installation "
                "(install it with: pip install accli).")
            self.mount_btn.setEnabled(False)
            return
        self.mount_btn.setText("Unmount" if mounted else "Mount")
        self.mount_btn.setEnabled(self._mounter is None)
        if note:
            self.drive_label.setText(note)
        else:
            self.drive_label.setText("The project is mounted as drive W:." if mounted
                                     else "The project is not mounted as a drive (W:).")

    def _mount_clicked(self):
        self._auto_stopped = False
        self._queued_commands = []
        if accelerator_mount.is_mounted():
            self._run_mount_command(accelerator_mount.unmount_command(), None, "Unmounting…")
        else:
            project = self.project_edit.text().strip() or accelerator_run.DEFAULT_PROJECT
            self._run_mount_command(accelerator_mount.mount_command(project), None,
                                    "Mounting… (this can take a minute)")

    def _run_mount_command(self, command, stdin_text, note):
        self._mounter = _CommandWorker(command, stdin_text, self)
        self._mounter.done.connect(lambda ok, text, c=command: self._mount_done(ok, text, c))
        self._mounter.finished.connect(self._mounter_gone)
        self.mount_btn.setEnabled(False)
        self.drive_label.setText(note)
        self._mounter.start()

    def _mounter_gone(self):
        self._mounter = None
        queued = getattr(self, "_queued_commands", [])
        if queued:                              # e.g. stop an old mount daemon, then mount again
            command, note = queued.pop(0)
            self._run_mount_command(command, None, note)
            return
        # the worker finishing must not wipe the reason a mount failed (it comes after done)
        note, self._mount_note = getattr(self, "_mount_note", ""), ""
        self._refresh_drive(note)

    def _mount_done(self, ok, text, command):
        if ok:
            self._mount_note = ""
            self._refresh_drive()
            return
        if accelerator_mount.needs_login(text) and "login" not in command:
            self._ask_accli_login(command)
            return
        log.warning("accli mount failed: %s", text)
        if "stop" in command and getattr(self, "_queued_commands", None):
            return                               # nothing to stop: go on to the queued mount
        if ("already running" in text.lower() and "stop" not in command
                and not getattr(self, "_auto_stopped", False)):
            # an earlier mount daemon (e.g. started in a terminal) still holds the drive: stop it
            # and mount again, instead of asking the user to do it (once per click)
            self._auto_stopped = True
            self._queued_commands = [
                (accelerator_mount.unmount_command(), "Stopping the earlier mount…"),
                (command, "Mounting… (this can take a minute)")]
            return                               # the worker's end (_mounter_gone) runs them
        if accelerator_mount.needs_admin(text):
            # accli's one-time Windows setup needs an administrator; the raw PowerShell error is
            # in gui.log (above) - say what it means and what does not need the drive
            project = self.project_edit.text().strip() or accelerator_run.DEFAULT_PROJECT
            self._mount_note = i18n.tr(
                f"Mounting W: needs a one-time Windows setup with administrator rights (NFS "
                f"client and storage certificate), and the administrator prompt was cancelled "
                f"or not allowed. Ask your IT to run once, as administrator: accli mount start "
                f"{project} W: - Run CWatM on Accelerator works without W:.")
            self._refresh_drive(self._mount_note)
            return
        hint = ""
        if "1222" in text:                       # Windows: "no network / network not started"
            hint = " " + i18n.tr("Windows' NFS client is not active yet: restart Windows "
                                 "(Restart, not Shut down), then try again.")
        self._mount_note = f"Could not mount: {text}{hint}"
        self._refresh_drive(self._mount_note)

    def _ask_accli_login(self, then):
        """accli keeps its own login: ask for the code once and pass it to ``accli login``."""
        code, ok = QInputDialog.getText(
            self, i18n.tr("Log in for the drive"),
            i18n.tr("One-time login for the drive: open the Accelerator login page "
                    "(accelerator.iiasa.ac.at/acli-auth-code), copy the code and enter it here."))
        if not ok or not code.strip():
            self._refresh_drive("Mounting needs a one-time login.")
            return
        login = _CommandWorker(accelerator_mount.login_command(), code.strip() + "\n", self)

        def after(ok_login, text):
            self._mounter = None
            if ok_login:
                self._run_mount_command(then, None, "Mounting… (this can take a minute)")
            else:
                self._mount_note = f"Could not mount: {text}"
                self._refresh_drive(self._mount_note)
        self._mounter = login
        login.done.connect(after)
        self.mount_btn.setEnabled(False)
        login.start()

    def _editor_text(self):
        """The settings text of the main window's active tab ("" when none is loaded)."""
        try:
            return self._main.text_area.toPlainText() or ""
        except AttributeError:
            return ""

    def _show_source(self, shown):
        self.source_card.setVisible(bool(shown))
        self.source_toggle.setArrowType(Qt.DownArrow if shown else Qt.RightArrow)

    def _sync_source(self):
        self.settings_edit.setEnabled(not self.use_editor.isChecked() and self._worker is None)

    # ------------------------------------------------------------------ run
    def _toggle(self):
        if self._worker is not None:
            self._stop_watching()
        else:
            self._start()

    def _start(self):
        project = self.project_edit.text().strip()
        path = self.settings_edit.text().strip()
        content = None
        converted = 0
        if self.use_editor.isChecked():
            content = self._editor_text()
            if not content.strip():
                self._set_status("No settings are open in the GUI.", error=True)
                self.source_toggle.setChecked(True)
                return
            content, converted = accelerator_run.to_job_paths(content)
        if not project or (content is None
                           and not accelerator_run.project_relative_path(project, path)):
            self._set_status("Enter the project and the settings file's path in it.", error=True)
            self.source_toggle.setChecked(True)
            return
        if not accelerator_auth.is_logged_in():
            self._set_status("Log in first - the account button at the top right.", error=True)
            return
        try:
            setattr(self._main, _LAST_ATTR, (project, path))
        except AttributeError:
            log.debug("could not remember the last project and path", exc_info=True)
        self.log_box.clear()
        if content is not None and converted:
            self.log_box.appendPlainText(
                i18n.tr(f"Paths on drive W: were converted for the job (lines: {converted})."))
        self.out_label.setText("")
        self.copy_btn.setVisible(False)
        self.download_btn.setVisible(False)
        self._project_used = project
        self._output_dir = ""
        self._started = time.time()
        # the settings as the user wrote them (not the job-path version): the run's identity
        # for the CWatM account's points
        self._points_content = self._editor_text() if content is not None else None
        self._points_title = self._title() if content is not None else ""
        self._points_path = path
        self.own_clock.setValue(0)
        self.own_clock.set_time_lines()
        self._show_progress(0)
        shown = (self._title() if content is not None
                 else accelerator_run.project_relative_path(project, path).rsplit("/", 1)[-1])
        name = "CWatM run " + shown
        self._worker = AcceleratorRunWorker(project, path, name,
                                            accelerator_run.DEFAULT_TIMEOUT_SECONDS,
                                            content, self)
        self._worker.dispatched.connect(self._on_dispatched)
        self._worker.retrying.connect(self._on_retrying)
        self._worker.update.connect(self._on_update)
        self._worker.finished_run.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._worker_gone)
        self.run_btn.setText("Stop watching")
        self.project_edit.setEnabled(False)
        self.settings_edit.setEnabled(False)
        self.use_editor.setEnabled(False)
        self._set_status("Starting the job on Accelerator…")
        self._worker.start()

    def _title(self):
        try:
            import os
            return os.path.basename(self._main.file_manager.get_current_file_path() or "") \
                or "settings"
        except AttributeError:
            return "settings"

    def _stop_watching(self):
        if self._worker is not None:
            self._worker.stop()
        self._set_status("Stopped watching. The job itself keeps running on Accelerator "
                         "until it ends.")

    def _worker_gone(self):
        self._worker = None
        self.run_btn.setText("Run on Accelerator")
        self.project_edit.setEnabled(True)
        self.use_editor.setEnabled(True)
        self._sync_source()

    def _on_dispatched(self, job_id):
        self._set_status(f"Job {job_id} started on Accelerator - building and running, "
                         f"this can take a few minutes.")

    def _on_retrying(self, job_id, reason, attempt, attempts):
        log.info("job %s lost (%s): attempt %s of %s", job_id, reason, attempt, attempts)
        self._set_status(f"Job {job_id} was ended by a busy cluster. Please stop it in the "
                         f"job list. Trying again ({attempt}/{attempts}).")

    def _show_log(self, text):
        if text != self.log_box.toPlainText():
            self.log_box.setPlainText(text)
            bar = self.log_box.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _show_output(self, parsed):
        out = parsed.get("output_dir") or ""
        if out and out != self._output_dir:
            self._output_dir = out
            self.out_label.setText(f"Output folder in the project: {out}")
            self.copy_btn.setVisible(True)
            self.download_btn.setVisible(True)

    # ---- the main window's % circle shows the remote run too (unless a local run owns it)
    def _clock(self):
        clock = getattr(self._main, "progress_clock", None)
        local_run = getattr(self._main, "_run_start_time", None) is not None
        return None if clock is None or local_run else clock

    @staticmethod
    def _fmt(seconds):
        seconds = max(0, int(seconds))
        return f"{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"

    def _show_progress(self, pct, final=None):
        """Percentage + elapsed/remaining in the circle; ``final`` = 'run time' /
        'failed after' freezes the time line like a local run does."""
        if self._started is None:
            return
        clocks = [c for c in (getattr(self, "own_clock", None), self._clock()) if c is not None]
        elapsed = time.time() - self._started
        if final:
            for clock in clocks:
                clock.set_time_lines(f"{final} {self._fmt(elapsed)}")
            return
        if pct is None:
            return
        lines = [f"elapsed {self._fmt(elapsed)}"]
        if 0 < pct < 100:
            lines.append(f"remaining ~{self._fmt(elapsed * (100 - pct) / pct)}")
        for clock in clocks:
            clock.setValue(pct)
            clock.set_time_lines(*lines)

    def _on_update(self, parsed, text):
        self._show_log(text)
        self._show_output(parsed)
        self._show_progress(parsed.get("progress"))

    def _elapsed(self):
        s = int(time.time() - (self._started or time.time()))
        return f"{s // 60}:{s % 60:02d}"

    def _log_run(self, parsed):
        """Record the finished job in the Journal of Runs (kind ``accelerator``): that is
        also what counts it for the CWatM account's points, like a local run. Without the
        settings text (a file inside the project) there is no fingerprint, so no point."""
        try:
            from src.gui.utils import run_ledger
            dis = parsed.get("last_discharge")
            run_ledger.add_entry(run_ledger.make_entry(
                getattr(self, "_points_path", ""), getattr(self, "_points_title", ""),
                f"{self._project_used}/{self._output_dir}" if self._output_dir else "",
                self._started, bool(parsed.get("success")),
                float(dis) if dis is not None else None,
                kind="accelerator", content=getattr(self, "_points_content", None)))
        except Exception:
            log.debug("accelerator run ledger logging failed", exc_info=True)

    def _on_done(self, parsed, text):
        self._log_run(parsed)
        self._show_log(text)
        self._show_output(parsed)
        if parsed.get("success"):
            if self.auto_download.isChecked() and self._output_dir:
                QTimer.singleShot(0, lambda: self._download_results(automatic=True))
            self._show_progress(100)
            self._show_progress(None, final="run time")
            dis = parsed.get("last_discharge")
            elapsed = self._elapsed()
            if dis is not None:
                self._set_status(f"Finished successfully ({elapsed}) - last discharge {dis:g}.")
            else:
                self._set_status(f"Finished successfully ({elapsed}).")
        else:
            self._show_progress(None, final="failed after")
            why = parsed.get("error") or i18n.tr("The job ended without a result.")
            self._set_status(f"The run failed ({self._elapsed()}): {why}", error=True)

    def _on_failed(self, reason):
        self._set_status(i18n.tr(reason), error=True)

    def _results_folder(self, ask=True):
        """The local folder for downloaded results: the one used before (this session),
        else - when ``ask`` - one the user picks. "" = none."""
        folder = getattr(self._main, "_accelerator_results_dir", "")
        if folder or not ask:
            return folder
        start = os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(
            self, i18n.tr("Folder for the downloaded results"), start)
        if folder:
            try:
                setattr(self._main, "_accelerator_results_dir", folder)
            except AttributeError:
                log.debug("could not remember the results folder", exc_info=True)
        return folder

    def _auto_download_toggled(self, on):
        if on and not self._results_folder(ask=True):
            self.auto_download.blockSignals(True)
            self.auto_download.setChecked(False)          # no folder chosen: stay off
            self.auto_download.blockSignals(False)

    def _download_results(self, automatic=False):
        if self._downloader is not None:
            if not automatic:
                self._downloader.stop()
            return
        if not self._output_dir:
            return
        folder = self._results_folder(ask=not automatic)
        if not folder:
            return
        dest = os.path.join(folder, os.path.basename(self._output_dir.rstrip("/")))
        project = self._project_used or self.project_edit.text().strip()
        self._downloader = AcceleratorDownloadWorker(project, self._output_dir, dest, self)
        self._downloader.progress.connect(self._on_download_progress)
        self._downloader.done.connect(self._on_download_done)
        self._downloader.failed.connect(self._on_download_failed)
        self._downloader.finished.connect(self._downloader_gone)
        self.download_btn.setText("Stop downloading")
        self._set_status("Downloading the results…")
        self._downloader.start()

    def _on_download_progress(self, i, n, name):
        self._set_status(f"Downloading file {i} of {n}: {name}")

    def _on_download_done(self, folder, count):
        self._set_status(f"Results saved: {folder} (files: {count})")
        try:
            from src.gui.widgets.output_explorer import OutputExplorerWindow
            win = OutputExplorerWindow(folder, self._main)
            win.setAttribute(Qt.WA_DeleteOnClose)
            win.show()
            win.raise_()
            self._explorer = win                  # keep it alive
        except Exception:
            log.warning("could not open the Output Explorer", exc_info=True)

    def _on_download_failed(self, reason):
        self._set_status(i18n.tr(reason), error=True)

    def _downloader_gone(self):
        self._downloader = None
        self.download_btn.setText("Download and open the results")

    def _copy_output(self):
        QApplication.clipboard().setText(self._output_dir)

    def _set_status(self, text, error=False):
        self.status.setText(text)
        color = theme.c("out_error") if error else theme.c("text")
        self.status.setStyleSheet(f"color: {color};")

    def closeEvent(self, event):
        for thread in (self._worker, self._downloader):
            if thread is not None:
                thread.stop()
                thread.wait(2000)
        if self._mounter is not None:
            self._mounter.wait(2000)
        super().closeEvent(event)
