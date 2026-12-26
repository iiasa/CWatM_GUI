"""Run CWatM on Accelerator: the pure logic (job script, payload, log parsing, paths)."""
import pytest

from src.gui.utils import accelerator_run as ar


pytestmark = pytest.mark.qt


def _dispose(app, *widgets):
    """Close the windows and run their deletion now, parent and child in a known order
    (the same rule as ``test_account_ui._dispose``: a pending deleteLater or a parent freed
    by Python before its child corrupted the heap in a later test)."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget
    for w in widgets:
        for child in w.findChildren(QWidget):
            if child.isWindow():
                child.close()
        w.close()
        w.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)


class TestPaths:
    @pytest.mark.parametrize("given", [
        "inhale/s.ini", "cwatm-gui-dev/inhale/s.ini", "/mnt/wdrv/inhale/s.ini",
        "\\inhale\\s.ini", "  inhale/s.ini  "])
    def test_project_relative_path(self, given):
        assert ar.project_relative_path("cwatm-gui-dev", given) == "inhale/s.ini"

    def test_empty_stays_empty(self):
        assert ar.project_relative_path("p", "") == ""

    def test_wdrv_to_project_path(self):
        assert ar.wdrv_path_to_project_path("p", "/mnt/wdrv/output/run-1") == "p/output/run-1"
        assert ar.wdrv_path_to_project_path("p", "/mnt/wdrv") == "p"


class TestJobScript:
    def test_the_script_is_valid_python(self):
        compile(ar.job_script("p", "p/inhale/s.ini"), "<job>", "exec")

    def test_it_reads_the_mounted_file_and_patches_pathout(self):
        script = ar.job_script("p", "p/inhale/s.ini")
        assert '"/mnt/wdrv/inhale/s.ini"' in script
        assert "PathOut" in script and "/mnt/wdrv/output/run-" in script
        assert "@@CWATM_GUI:RESULT:False:None@@" in script   # a failure before the model

    def test_command_is_one_quoted_python_c_argument(self):
        cmd = ar.build_command("p", "inhale/s.ini")
        assert cmd.startswith('python -c "') and cmd.endswith('"')
        assert "\n" in cmd                               # real newlines survive the quoting

    def test_quote_escapes_only_backslash_and_quote(self):
        assert ar.shell_double_quote('a\\b"c\nd') == '"a\\\\b\\"c\nd"'


class TestContentMode:
    """The settings text travels with the job (nothing to upload)."""

    def test_the_script_is_valid_python(self):
        compile(ar.job_script("p", "", "PathOut = x\n"), "<job>", "exec")

    def test_the_content_is_in_the_command_compressed(self):
        text = "[FILE_PATHS]\nPathOut = a\n" + "# padding\n" * 2000
        assert len(ar.build_command("p", "", text)) < len(text)

    def test_it_runs_end_to_end_with_a_stub_model(self, tmp_path):
        import subprocess, sys
        (tmp_path / "cwatm_model.py").write_text(
            "import sys\nprint('MODEL', open(sys.argv[1]).read())\n")
        script = ar.job_script("p", "", "[X]\nPathOut = old\nKeep = 1\n")
        script = script.replace("/mnt/wdrv/output", (tmp_path / "out").as_posix())   # no "\\U" in a string literal
        res = subprocess.run([sys.executable, "-c", script], cwd=tmp_path,
                             capture_output=True, text=True)
        assert "@@CWATM_GUI:OUTPUT_DIR:" in res.stdout
        assert f"PathOut = {(tmp_path / 'out').as_posix()}" in res.stdout and "Keep = 1" in res.stdout
        assert "PathOut = old" not in res.stdout

    def test_a_file_without_pathout_reports_the_failure_marker(self, tmp_path):
        import subprocess, sys
        (tmp_path / "cwatm_model.py").write_text("print('never')\n")
        script = ar.job_script("p", "", "[X]\nNoPath = 1\n").replace(
            "/mnt/wdrv/output", (tmp_path / "out").as_posix())
        res = subprocess.run([sys.executable, "-c", script], cwd=tmp_path,
                             capture_output=True, text=True)
        assert "@@CWATM_GUI:RESULT:False:None@@" in res.stdout

    def test_dispatch_needs_no_path_with_content(self, monkeypatch):
        calls = {}

        class R:
            ok = True
            status_code = 200
            def json(self): return {"job_id": 7}
        monkeypatch.setattr(ar, "_request", lambda m, u, **k: calls.update(k) or R())
        assert ar.dispatch("p", "n", "", content="PathOut = x\n") == "7"
        assert "json" in calls


class TestJobPaths:
    """One .ini for both ways: W: paths become /mnt/wdrv for the job."""

    INI = ("[FILE_PATHS]\nPathRoot = W:\\CWatM-Earth-30min\nPathMeteo = W:\\CWatM-Earth-30min\\Danube\n"
           "PathOut = W:\\output\\x\nPathMaps = $(PathRoot)\nA = $(PathMaps)/fine\n"
           "Excel_settings_file = $(PathMaps)\\settings\\c.xlsx\n# W:\\a comment\nOther = C:\\Users\\me\\x\n")

    def test_drive_paths_and_placeholder_backslashes_are_converted(self):
        new, n = ar.to_job_paths(self.INI)
        assert "PathRoot = /mnt/wdrv/CWatM-Earth-30min\n" in new
        assert "PathMeteo = /mnt/wdrv/CWatM-Earth-30min/Danube\n" in new
        assert "PathOut = /mnt/wdrv/output/x\n" in new
        assert "Excel_settings_file = $(PathMaps)/settings/c.xlsx\n" in new
        assert n == 4

    def test_comments_and_other_values_stay(self):
        new, _ = ar.to_job_paths(self.INI)
        assert "# W:\\a comment" in new and "Other = C:\\Users\\me\\x" in new
        assert "A = $(PathMaps)/fine" in new and "PathMaps = $(PathRoot)" in new

    def test_nothing_to_convert_changes_nothing(self):
        text = "[X]\nPathRoot = /mnt/wdrv/a\n"
        assert ar.to_job_paths(text) == (text, 0)

    def test_windows_line_endings_survive(self):
        new, n = ar.to_job_paths("PathRoot = W:\\a\r\nB = 1\r\n")
        assert new == "PathRoot = /mnt/wdrv/a\r\nB = 1\r\n" and n == 1


class TestPayload:
    def test_shape(self):
        p = ar.build_dispatch_payload("p", "n", "inhale/s.ini", timeout=100)
        assert p["execute_cluster"] == "WKUBE" and p["timeout"] == 100
        assert p["job_location"] == "acc_native_jobs.dispatch_wkube_task"
        assert p["job_kwargs"]["docker_filename"] == "Dockerfile"
        assert p["job_kwargs"]["repo_url"].endswith("CWatM_GUI")
        assert p["job_kwargs"]["build_timeout"] == ar.DEFAULT_WAIT_SECONDS
        assert p["job_secrets"] == {} and p["children"] == []


class TestParseLog:
    OUT = "@@CWATM_GUI:OUTPUT_DIR:/mnt/wdrv/output/run-9-1@@"

    def test_still_running(self):
        r = ar.parse_job_log("working…", "p", False)
        assert r["success"] is None and r["output_dir"] is None

    def test_success(self):
        r = ar.parse_job_log(self.OUT + "\n@@CWATM_GUI:RESULT:True:12.5@@", "p", True)
        assert r["success"] is True and r["last_discharge"] == 12.5
        assert r["output_dir"] == "p/output/run-9-1"

    def test_failure_with_none_discharge(self):
        r = ar.parse_job_log("@@CWATM_GUI:RESULT:False:None@@", "p", True)
        assert r["success"] is False and r["last_discharge"] is None

    def test_file_error_block_is_the_reason(self):
        log = ("======= CWATM FILE ERROR =======\nfile x missing\n\n"
               "@@CWATM_GUI:RESULT:False:None@@")
        assert ar.parse_job_log(log, "p", True)["error"] == "file x missing"

    def test_the_models_own_percentage_is_read_from_the_log(self):
        log = "@@CWATM_GUI:PROGRESS:10@@\n@@CWATM_GUI:PROGRESS:42@@\n"
        r = ar.parse_job_log(log, "p", False)
        assert r["success"] is None and r["progress"] == 42.0
        assert ar.parse_job_log("nothing yet", "p", False)["progress"] is None

    def test_the_last_error_line_of_the_log_is_the_reason(self):
        log = ("Traceback (most recent call last):\n  File \"x\", line 1\n"
               "FileNotFoundError: [Errno 2] No such file: '/mnt/wdrv/a.ini'\n"
               "@@CWATM_GUI:RESULT:False:None@@")
        assert "FileNotFoundError" in ar.parse_job_log(log, "p", True)["error"]
        assert "Error 215" in ar.parse_job_log(
            "2026-12-09T15:00:00Z Error 215: Cannot find precipitation maps\n", "p", True)["error"]

    def test_completed_without_a_result_is_a_failure(self):
        assert ar.parse_job_log("", "p", True)["success"] is False

    def test_a_retry_that_succeeds_wins_over_the_first_failure(self):
        log = ("@@CWATM_GUI:OUTPUT_DIR:/mnt/wdrv/output/run-1-1@@\n@@CWATM_GUI:RESULT:False:None@@\n"
               "[Agent] Refreshing the mount and retrying\n"
               "@@CWATM_GUI:OUTPUT_DIR:/mnt/wdrv/output/run-2-2@@\n@@CWATM_GUI:RESULT:True:7.0@@")
        r = ar.parse_job_log(log, "p", True)
        assert r["success"] is True and r["output_dir"] == "p/output/run-2-2"

    def test_markers_inside_timestamped_lines_are_found(self):
        r = ar.parse_job_log("2026-11-02T10:00:00Z @@CWATM_GUI:RESULT:True:1e3@@", "p", True)
        assert r["success"] is True and r["last_discharge"] == 1000.0


class TestLogSources:
    def test_primary_source_prefers_wkube(self):
        src = [{"name": "celery", "kind": "stream"}, {"name": "wkube", "kind": "stream"},
               {"name": "podevents", "kind": "events"}]
        assert ar.pick_primary_source(src) == "wkube"
        assert ar.pick_primary_source([{"name": "a", "kind": "stream"}]) == "a"
        assert ar.pick_primary_source([{"name": "e", "kind": "events"}]) is None

    def test_events_summary(self):
        assert ar.summarize_events([]) is None
        s = ar.summarize_events([{"time": "t", "kind": "Pod", "reason": "Evicted", "message": "m"}])
        assert "Pod/Evicted: m" in s

    def test_polls_cover_the_timeout_plus_grace(self):
        assert ar.max_polls(3600, 15) * 15 >= 3600 + ar.POLL_GRACE_SECONDS


class TestWindow:
    """The window end to end, the network replaced by fakes."""

    @pytest.fixture
    def win(self, monkeypatch):
        import os, time
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QWidget
        from src.gui.utils import accelerator_auth
        from src.gui.widgets import accelerator_run_window as w
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        win = w.AcceleratorRunWindow(parent)
        yield app, win
        for thread in (win._worker, win._downloader, win._mounter):
            if thread is not None:
                thread.wait(3000)
        _dispose(app, win, parent)

    def _wait(self, app, win):
        import time
        t = time.time()
        while win._worker is not None and time.time() - t < 10:
            app.processEvents()
            time.sleep(0.02)
        for _ in range(5):
            app.processEvents()

    def test_a_run_from_dispatch_to_result(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_auth
        monkeypatch.setattr(accelerator_auth, "is_logged_in", lambda: True)
        monkeypatch.setattr(ar, "dispatch", lambda *a, **k: "26290")
        monkeypatch.setattr(ar, "POLL_INTERVAL_SECONDS", 0)
        states = [({"success": None, "output_dir": "p/output/run-1", "last_discharge": None,
                    "error": None}, "a", False),
                  ({"success": True, "output_dir": "p/output/run-1", "last_discharge": 3.5,
                    "error": None}, "a\nb", True)]
        monkeypatch.setattr(ar, "fetch_job_log", lambda *a: states.pop(0))
        w.settings_edit.setText("inhale/s.ini")
        w._start()
        self._wait(app, w)
        assert "Finished successfully" in w.status.text() and "3.5" in w.status.text()
        assert w._output_dir == "p/output/run-1" and w.log_box.toPlainText() == "a\nb"
        assert w.run_btn.text() == "Run on Accelerator"        # ready for the next run

    def test_a_job_the_cluster_drops_is_dispatched_again(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_auth
        monkeypatch.setattr(accelerator_auth, "is_logged_in", lambda: True)
        ids = iter(["1", "2"])
        monkeypatch.setattr(ar, "dispatch", lambda *a, **k: next(ids))
        monkeypatch.setattr(ar, "POLL_INTERVAL_SECONDS", 0)
        monkeypatch.setattr(ar, "RETRY_PAUSE_SECONDS", 0)
        lost = {"success": None, "output_dir": None, "last_discharge": None, "error": None,
                "lost": "preempted by another job"}
        done = {"success": True, "output_dir": "p/output/run-2", "last_discharge": 1.5,
                "error": None, "lost": None}
        by_job = {"1": (lost, "", False), "2": (done, "ok", True)}
        monkeypatch.setattr(ar, "fetch_job_log", lambda project, job: by_job[job])
        seen = []
        w.settings_edit.setText("inhale/s.ini")
        w._start()
        w._worker.retrying.connect(lambda *a: seen.append(a))
        self._wait(app, w)
        assert seen and seen[0][0] == "1" and seen[0][2:] == (1, ar.MAX_ATTEMPTS)
        assert "Finished successfully" in w.status.text()

    def test_it_gives_up_after_the_attempts(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_auth
        monkeypatch.setattr(accelerator_auth, "is_logged_in", lambda: True)
        n = iter(range(1, 50))
        monkeypatch.setattr(ar, "dispatch", lambda *a, **k: str(next(n)))
        monkeypatch.setattr(ar, "POLL_INTERVAL_SECONDS", 0)
        monkeypatch.setattr(ar, "RETRY_PAUSE_SECONDS", 0)
        monkeypatch.setattr(ar, "MAX_ATTEMPTS", 2)
        lost = {"success": None, "output_dir": None, "last_discharge": None, "error": None,
                "lost": "stopped by the cluster"}
        monkeypatch.setattr(ar, "fetch_job_log", lambda *a: (lost, "", False))
        w.settings_edit.setText("inhale/s.ini")
        w._start()
        self._wait(app, w)
        assert "not retried" in w.status.text() and "Job 2" in w.status.text()

    def test_not_logged_in_says_so_and_starts_nothing(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_auth
        monkeypatch.setattr(accelerator_auth, "is_logged_in", lambda: False)
        w.settings_edit.setText("inhale/s.ini")
        w._start()
        assert w._worker is None and "Log in first" in w.status.text()

    def test_a_dispatch_failure_is_shown(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_auth
        monkeypatch.setattr(accelerator_auth, "is_logged_in", lambda: True)

        def boom(*a, **k):
            raise ar.AcceleratorRunError("Not allowed for this Accelerator project.")
        monkeypatch.setattr(ar, "dispatch", boom)
        w.settings_edit.setText("inhale/s.ini")
        w._start()
        self._wait(app, w)
        assert "Not allowed" in w.status.text()

    def test_the_settings_open_in_the_gui_are_sent_with_the_job(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_auth
        monkeypatch.setattr(accelerator_auth, "is_logged_in", lambda: True)
        got = {}
        monkeypatch.setattr(ar, "dispatch", lambda *a, **k: got.update(k) or "1")
        monkeypatch.setattr(ar, "POLL_INTERVAL_SECONDS", 0)
        monkeypatch.setattr(ar, "fetch_job_log", lambda *a: (
            {"success": True, "output_dir": None, "last_discharge": None, "error": None}, "", True))
        w._editor_text = lambda: "[X]\nPathOut = a\n"
        w.use_editor.setChecked(True)
        w._start()
        self._wait(app, w)
        assert got["content"] == "[X]\nPathOut = a\n"

    def test_the_percent_circle_follows_the_remote_run(self, win):
        app, w = win

        class Clock:
            def __init__(self): self.value, self.lines = 0, ()
            def setValue(self, v): self.value = v
            def set_time_lines(self, *l): self.lines = l
        clock = Clock()
        w._main.progress_clock = clock
        w._main._run_start_time = None            # no local run owns the circle
        import time
        w._started = time.time() - 10
        w._on_update({"progress": 50.0, "output_dir": None}, "log")
        assert clock.value == 50.0 and clock.lines[0].startswith("elapsed")
        assert clock.lines[1].startswith("remaining")
        w._show_progress(None, final="run time")
        assert clock.lines[0].startswith("run time")

    def test_a_local_run_keeps_the_circle(self, win):
        app, w = win

        class Clock:
            value = 7
            def setValue(self, v): self.value = v
            def set_time_lines(self, *l): pass
        clock = Clock()
        w._main.progress_clock = clock
        w._main._run_start_time = 123.0           # a local run is in progress
        import time
        w._started = time.time()
        w._on_update({"progress": 50.0, "output_dir": None}, "log")
        assert clock.value == 7


class TestResults:
    def test_local_path_keeps_the_subfolders_below_the_run_folder(self):
        import os
        assert ar.local_path("D", "p/output/run-1", "p/output/run-1/a/b.nc") == \
            os.path.join("D", "a", "b.nc")
        assert ar.local_path("D", "p/output/run-1", "p/output/run-1/discharge.nc") == \
            os.path.join("D", "discharge.nc")

    def test_every_file_below_a_folder_is_listed_recursively(self, monkeypatch):
        tree = {"p/out": (["p/out/sub"], [("p/out/a.nc", 5)]),
                "p/out/sub": ([], [("p/out/sub/b.csv", 7)])}
        monkeypatch.setattr(ar, "list_folder", lambda project, path: tree[path])
        assert sorted(ar.list_all_files("p", "p/out/")) == [("p/out/a.nc", 5), ("p/out/sub/b.csv", 7)]

    def test_the_folder_listing_asks_for_a_path_without_a_trailing_slash(self, monkeypatch):
        import base64
        seen = {}

        class R:
            def json(self): return {"nodes": [{"absolute_node_name": "p/o/x"}],
                                    "objects": [{"filename": "p/o/f.nc", "file_size": 3}]}
        monkeypatch.setattr(ar, "_request", lambda m, u, **k: seen.update(url=u) or R())
        folders, files = ar.list_folder("p", "p/o")
        assert folders == ["p/o/x"] and files == [("p/o/f.nc", 3)]
        assert base64.b64encode(b"p/o").decode() in seen["url"]

    def test_the_download_worker_saves_every_file(self, tmp_path, monkeypatch):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from src.gui.widgets import accelerator_run_window as w
        app = QApplication.instance() or QApplication([])
        monkeypatch.setattr(ar, "list_all_files",
                            lambda p, f: [("p/out/a.nc", 1), ("p/out/s/b.csv", 1)])
        saved = []
        monkeypatch.setattr(ar, "download_file", lambda p, path, dest, stop: saved.append(dest))
        got = {}
        worker = w.AcceleratorDownloadWorker("p", "p/out", str(tmp_path))
        worker.done.connect(lambda folder, n: got.update(folder=folder, n=n))
        worker.start()
        worker.wait(5000)
        app.processEvents()
        assert got == {"folder": str(tmp_path), "n": 2}
        assert [os.path.relpath(s, tmp_path) for s in saved] == ["a.nc", os.path.join("s", "b.csv")]


class TestMount:
    """The project as a drive: the accli command line and the window's button."""

    @pytest.fixture
    def win(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QWidget
        from src.gui.widgets import accelerator_run_window as w
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        win = w.AcceleratorRunWindow(parent)
        yield app, win
        for thread in (win._worker, win._downloader, win._mounter):
            if thread is not None:
                thread.wait(3000)
        _dispose(app, win, parent)

    @pytest.mark.parametrize("module_installed", [True, False])
    def test_commands_are_argument_lists_never_a_shell(self, monkeypatch, module_installed):
        # accli is started as a module when it is installed next to the GUI, else as the
        # accli program on the PATH - force each, so the test does not depend on this PC
        import importlib.util
        import shutil
        import sys
        from src.gui.utils import accelerator_mount as am
        monkeypatch.setattr(importlib.util, "find_spec",
                            lambda name, *a: object() if module_installed else None)
        monkeypatch.setattr(shutil, "which", lambda name: r"C:\tools\accli.exe")
        base = [sys.executable, "-m", "accli"] if module_installed else [r"C:\tools\accli.exe"]
        assert am.mount_command("cwatm-gui-dev") == base + ["mount", "start",
                                                            "cwatm-gui-dev", "W:"]
        assert am.unmount_command() == base + ["mount", "stop", "W:"]
        assert am.login_command() == base + ["login"]

    def test_run_reports_success_and_the_last_lines_of_a_failure(self):
        from src.gui.utils import accelerator_mount as am

        class Done:
            def __init__(self, code, out="", err=""):
                self.returncode, self.stdout, self.stderr = code, out, err
        assert am.run(["x"], runner=lambda *a, **k: Done(0)) == (True, "ok")
        ok, text = am.run(["x"], runner=lambda *a, **k: Done(1, "a\nb", "boom\nlast"))
        assert ok is False and "boom" in text and "last" in text

        def gone(*a, **k):
            raise OSError("no such file")
        assert am.run(["x"], runner=gone) == (False, "no such file")

    def test_run_tells_accli_a_person_is_at_the_gui(self, monkeypatch):
        """Without ACCLI_GUI accli 2.3+ refuses the one-time mount setup (exit code 3)."""
        from src.gui.utils import accelerator_mount as am
        monkeypatch.setenv("ACCLI_NO_PROMPT", "1")
        seen = {}

        class Done:
            returncode, stdout, stderr = 3, "", "noise\nACTION REQUIRED: run accli cert install\nmore"

        def runner(*a, **k):
            seen.update(k["env"])
            return Done()
        ok, text = am.run(["x"], runner=runner)
        assert seen["ACCLI_GUI"] == "1" and "ACCLI_NO_PROMPT" not in seen
        assert seen["PYTHONUTF8"] == "1" and seen["PYTHONIOENCODING"] == "utf-8"
        assert ok is False and text.startswith("ACTION REQUIRED")

    def test_accli_on_the_path_is_used_when_the_module_is_not_installed(self, monkeypatch):
        from src.gui.utils import accelerator_mount as am
        monkeypatch.setattr(am.importlib.util, "find_spec", lambda name: None)
        monkeypatch.setattr(am.shutil, "which", lambda name: "/opt/bin/accli")
        assert am.available()
        assert am.unmount_command() == ["/opt/bin/accli", "mount", "stop", "W:"]
        monkeypatch.setattr(am.shutil, "which", lambda name: None)
        assert not am.available()

    def test_a_missing_login_is_recognised(self):
        from src.gui.utils import accelerator_mount as am
        assert am.needs_login("ERROR: No token found. Please run 'accli login' first.")
        assert not am.needs_login("Mounted W:")

    def test_a_refused_administrator_setup_is_explained(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_mount as am
        text = ("could not mount: Administrative configuration failed or UAC prompt was "
                "denied. Start-Process : This command cannot be run due to the error: The "
                "operation was canceled by the user.")
        assert am.needs_admin(text)
        assert not am.needs_admin("Mounted W:") and not am.needs_admin("error 1222")
        monkeypatch.setattr(am, "available", lambda: True)
        monkeypatch.setattr(am, "is_mounted", lambda drive=am.DRIVE: False)
        w._mount_done(False, text, am.mount_command("cwatm-gui-dev"))
        note = w.drive_label.text()
        assert "administrator" in note and "accli mount start cwatm-gui-dev W:" in note
        assert "works without W:" in note and "Start-Process" not in note
        from PySide6.QtCore import Qt
        assert w.drive_label.textInteractionFlags() & Qt.TextSelectableByMouse   # copyable

    def test_the_button_mounts_then_shows_the_drive(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_mount as am
        state = {"mounted": False}
        monkeypatch.setattr(am, "available", lambda: True)
        monkeypatch.setattr(am, "is_mounted", lambda drive=am.DRIVE: state["mounted"])
        seen = []

        def fake_run(command, stdin_text=None, timeout=0, runner=None):
            seen.append(command)
            state["mounted"] = "start" in command
            return True, "ok"
        monkeypatch.setattr(am, "run", fake_run)
        w._refresh_drive()
        assert w.mount_btn.text() == "Mount"
        w._mount_clicked()
        import time
        t = time.time()
        while w._mounter is not None and time.time() - t < 5:
            app.processEvents()
            time.sleep(0.02)
        for _ in range(5):
            app.processEvents()
        assert seen and seen[0][-2:] == ["cwatm-gui-dev", "W:"]
        assert w.mount_btn.text() == "Unmount" and "mounted as drive" in w.drive_label.text()

    def test_run_keeps_the_error_lines_not_only_the_tail(self):
        from src.gui.utils import accelerator_mount as am

        class Done:
            returncode, stdout = 1, "start\n[ERROR] NFS daemon started, but failed to map drive W:\nSystemfehler 53 aufgetreten.\nlog line\nunavailable for this source\nTip: restart"
            stderr = ""
        ok, text = am.run(["x"], runner=lambda *a, **k: Done())
        assert not ok and "failed to map drive" in text and "Systemfehler 53" in text
        assert "Tip: restart" in text

    def test_a_failed_mount_keeps_its_reason_on_screen(self, win, monkeypatch):
        """The worker finishing after ``done`` must not reset the label to 'not mounted'."""
        app, w = win
        from src.gui.utils import accelerator_mount as am
        monkeypatch.setattr(am, "available", lambda: True)
        monkeypatch.setattr(am, "is_mounted", lambda drive=am.DRIVE: False)
        monkeypatch.setattr(am, "run", lambda *a, **k: (False, "ACTION REQUIRED: run accli cert install"))
        w._mount_clicked()
        import time
        t = time.time()
        while w._mounter is not None and time.time() - t < 5:
            app.processEvents()
            time.sleep(0.02)
        for _ in range(5):
            app.processEvents()
        assert "ACTION REQUIRED" in w.drive_label.text()

    def test_an_earlier_mount_daemon_is_stopped_and_the_mount_retried(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_mount as am
        state = {"mounted": False}
        monkeypatch.setattr(am, "available", lambda: True)
        monkeypatch.setattr(am, "is_mounted", lambda drive=am.DRIVE: state["mounted"])
        seen = []

        def fake_run(command, stdin_text=None, timeout=0, runner=None):
            word = "stop" if "stop" in command else "start"
            seen.append(word)
            if word == "start" and seen.count("start") == 1:
                return False, "ERROR: A mount daemon is already running for project 'x' at 'W:'."
            state["mounted"] = word == "start"
            return True, "ok"
        monkeypatch.setattr(am, "run", fake_run)
        w._mount_clicked()
        import time
        t = time.time()
        while time.time() - t < 6 and not (w._mounter is None and state["mounted"]):
            app.processEvents()
            time.sleep(0.02)
        for _ in range(5):
            app.processEvents()
        assert seen == ["start", "stop", "start"]
        assert "mounted as drive" in w.drive_label.text()

    def test_network_error_1222_says_to_restart_windows(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_mount as am
        monkeypatch.setattr(am, "available", lambda: True)
        monkeypatch.setattr(am, "is_mounted", lambda drive=am.DRIVE: False)
        monkeypatch.setattr(am, "run", lambda *a, **k: (False, "failed to map drive W: Netzwerkfehler - 1222"))
        w._mount_clicked()
        import time
        t = time.time()
        while w._mounter is not None and time.time() - t < 5:
            app.processEvents()
            time.sleep(0.02)
        for _ in range(5):
            app.processEvents()
        assert "restart Windows" in w.drive_label.text()

    def test_without_accli_the_button_is_off_and_says_why(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import accelerator_mount as am
        monkeypatch.setattr(am, "available", lambda: False)
        w._refresh_drive()
        assert not w.mount_btn.isEnabled() and "accli" in w.drive_label.text()


class TestPointsAndCircle:
    """A finished Accelerator job is a Journal entry (so it counts for the account) and the
    window has its own % circle."""

    @pytest.fixture
    def win(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QWidget
        from src.gui.widgets import accelerator_run_window as w
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        win = w.AcceleratorRunWindow(parent)
        yield app, win
        _dispose(app, win, parent)

    def test_a_successful_job_is_recorded_as_a_counted_run(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import account_runs, run_ledger
        seen = []
        monkeypatch.setattr(run_ledger, "add_entry", lambda e: seen.append(e))
        w._started = 1000.0
        w._project_used = "cwatm-gui-dev"
        w._output_dir = "/mnt/wdrv/output/run-1"
        w._points_content = ("[TIME-RELATED_CONSTANTS]\nStepStart = 01/01/2014\n"
                             "SpinUp = 01/01/2014\nStepEnd = 31/12/2015\n")
        w._log_run({"success": True, "last_discharge": 12.5})
        assert seen and seen[0]["kind"] == "accelerator" and seen[0]["success"]
        assert account_runs.qualifies(seen[0])

    def test_a_job_without_the_settings_text_is_recorded_but_not_counted(self, win, monkeypatch):
        app, w = win
        from src.gui.utils import account_runs, run_ledger
        seen = []
        monkeypatch.setattr(run_ledger, "add_entry", lambda e: seen.append(e))
        w._started = 1000.0
        w._project_used = "p"
        w._points_content = None
        w._log_run({"success": True})
        assert seen and not account_runs.qualifies(seen[0])

    def test_the_window_circle_follows_the_progress(self, win):
        app, w = win
        import time
        w._started = time.time() - 60
        w._show_progress(40)
        assert w.own_clock.progress_value == 40


class TestLocalRunOnTheMountedDrive:
    INI = "[FILE_PATHS]\nPathRoot = /mnt/wdrv/CWatM-Earth-30min\nPathOut = /mnt/wdrv/output/x\nA = 1\n# /mnt/wdrv/c\n"

    def test_to_drive_paths_is_the_reverse(self):
        new, n = ar.to_drive_paths(self.INI)
        assert "PathRoot = W:\\CWatM-Earth-30min\n" in new and "PathOut = W:\\output\\x\n" in new
        assert "# /mnt/wdrv/c" in new and "A = 1" in new and n == 2
        # and back again
        back, _ = ar.to_job_paths(new)
        assert back == self.INI

    def test_a_local_run_reads_a_converted_copy_and_the_original_is_untouched(self, tmp_path, monkeypatch):
        import os
        from src.gui.components.run_controller import RunControllerMixin
        from src.gui.utils import accelerator_mount
        monkeypatch.setattr(accelerator_mount, "is_mounted", lambda drive="W:": True)
        ini = tmp_path / "s.ini"
        ini.write_text(self.INI, encoding="utf-8")

        class Host:
            notes = []
            _local_run_tmp = None

            def append_to_cwatminfo(self, text, *a):
                self.notes.append(text)
            _drop_local_run_copy = RunControllerMixin._drop_local_run_copy
        host = Host()
        copy = RunControllerMixin._local_run_copy(host, str(ini), self.INI)
        assert copy != str(ini) and os.path.dirname(copy) == str(tmp_path)
        assert "PathRoot = W:" in open(copy, encoding="utf-8").read()
        assert ini.read_text(encoding="utf-8") == self.INI          # unchanged
        assert any("unchanged" in n or "unverändert" in n for n in host.notes)
        host._drop_local_run_copy()
        assert not os.path.exists(copy)

    def test_without_the_drive_or_without_wdrv_paths_the_file_runs_as_it_is(self, tmp_path, monkeypatch):
        from src.gui.components.run_controller import RunControllerMixin
        from src.gui.utils import accelerator_mount

        class Host:
            _local_run_tmp = None
            def append_to_cwatminfo(self, *a): pass
            _drop_local_run_copy = RunControllerMixin._drop_local_run_copy
        ini = tmp_path / "s.ini"
        ini.write_text(self.INI, encoding="utf-8")
        monkeypatch.setattr(accelerator_mount, "is_mounted", lambda drive="W:": False)
        assert RunControllerMixin._local_run_copy(Host(), str(ini), self.INI) == str(ini)
        monkeypatch.setattr(accelerator_mount, "is_mounted", lambda drive="W:": True)
        assert RunControllerMixin._local_run_copy(Host(), str(ini), "PathRoot = W:\\a\n") == str(ini)


class TestAutoDownload:
    @pytest.fixture
    def win(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QWidget
        from src.gui.widgets import accelerator_run_window as w
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        win = w.AcceleratorRunWindow(parent)
        yield app, win, parent
        _dispose(app, win, parent)

    def test_a_finished_run_downloads_by_itself_when_ticked_and_a_folder_is_known(self, win, monkeypatch, tmp_path):
        app, w, parent = win
        parent._accelerator_results_dir = str(tmp_path)
        started = []
        monkeypatch.setattr(w, "_download_results", lambda automatic=False: started.append(automatic))
        w._output_dir = "p/output/run-1"
        w.auto_download.setChecked(True)
        w._on_done({"success": True, "output_dir": "p/output/run-1", "last_discharge": 1.0,
                    "error": None}, "log")
        app.processEvents()
        assert started == [True]

    def test_not_ticked_or_a_failed_run_downloads_nothing(self, win, monkeypatch, tmp_path):
        app, w, parent = win
        parent._accelerator_results_dir = str(tmp_path)
        started = []
        monkeypatch.setattr(w, "_download_results", lambda automatic=False: started.append(automatic))
        w._output_dir = "p/output/run-1"
        w._on_done({"success": True, "output_dir": "p/output/run-1", "last_discharge": 1.0,
                    "error": None}, "log")
        w.auto_download.setChecked(True)
        w._on_done({"success": False, "output_dir": "p/output/run-1", "last_discharge": None,
                    "error": "x"}, "log")
        app.processEvents()
        assert started == []

    def test_ticking_without_a_folder_asks_and_stays_off_when_cancelled(self, win, monkeypatch):
        app, w, parent = win
        from src.gui.widgets import accelerator_run_window as mod
        monkeypatch.setattr(mod.QFileDialog, "getExistingDirectory", lambda *a, **k: "")
        w.auto_download.setChecked(True)
        assert not w.auto_download.isChecked()



class TestLostReason:
    def test_preempted_then_backoff_is_lost(self):
        events = [{"reason": "Scheduled"}, {"reason": "Preempted"}, {"reason": "BackoffLimitExceeded"}]
        assert ar.lost_reason(events) == "preempted by another job"

    def test_backoff_alone(self):
        assert ar.lost_reason([{"reason": "BackoffLimitExceeded"}]) == "stopped by the cluster"

    def test_a_mount_error_alone_is_not_lost(self):
        assert ar.lost_reason([{"reason": "FailedMount"}, {"reason": "Preempted"}]) is None
        assert ar.lost_reason(None) is None


class TestDrivePath:
    def test_wdrv_paths_become_the_drive_only_when_it_is_mounted(self):
        assert ar.drive_path("/mnt/wdrv/CWatM-Earth-30min/routing\\ups.nc", True) == \
            "W:\\CWatM-Earth-30min\\routing\\ups.nc"
        assert ar.drive_path("/mnt/wdrv/x", False) == "/mnt/wdrv/x"
        assert ar.drive_path("C:\\data\\x", True) == "C:\\data\\x"
        assert ar.drive_path("/mnt/wdrvother/x", True) == "/mnt/wdrvother/x"


def test_settings_for_a_local_read_use_the_drive_when_mounted(monkeypatch):
    from src.gui.utils import accelerator_mount
    from src.gui.widgets import basin_viewer as bv
    text = "[FILE_PATHS]\nPathRoot = /mnt/wdrv/CWatM-Earth-30min\nA = 1\n"
    monkeypatch.setattr(accelerator_mount, "is_mounted", lambda drive="W:": True)
    assert "PathRoot = W:\\CWatM-Earth-30min" in bv._content_for_local_read(text)
    monkeypatch.setattr(accelerator_mount, "is_mounted", lambda drive="W:": False)
    assert bv._content_for_local_read(text) == text
