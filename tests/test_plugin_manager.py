"""Finding, switching and starting plugins (src/gui/plugin_api/manager.py) - plan_plugins.md,
step 5. The scan is pure; start/stop runs the real host on the main window."""

import json
import os
import subprocess
import sys
import textwrap

import pytest

from src.gui.plugin_api import manager as M
from test_gui_commands import _wait_for_mask_builds, window  # noqa: F401
from test_plugin_host import pump, settle


def make(root, pid, code="def start(api):\n    pass\n", **manifest):
    folder = root / pid
    folder.mkdir(parents=True)
    data = {"id": pid, "name": pid.title(), "version": "1", "plugin_api": 1,
            "entry": "main.py"}
    data.update(manifest)
    (folder / "plugin.json").write_text(json.dumps(data), encoding="utf-8")
    (folder / "main.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return folder


@pytest.fixture
def roots(tmp_path):
    builtin, installed = tmp_path / "builtin", tmp_path / "installed"
    builtin.mkdir()
    installed.mkdir()
    return builtin, installed, [(M.BUILT_IN, str(builtin)), (M.INSTALLED, str(installed))]


# --------------------------------------------------------------------------- the scan

def test_scan_finds_both_folders_and_explains_what_cannot_run(roots):
    builtin, installed, folders = roots
    make(builtin, "alpha")
    make(installed, "beta")
    make(installed, "alpha")                                    # same id as built-in
    make(installed, "newer", min_gui="99.0")
    make(installed, "oldapi", plugin_api=7)
    bad = make(installed, "broken")
    (bad / "plugin.json").write_text("{not json", encoding="utf-8")
    renamed = make(installed, "renamed")
    renamed.rename(installed / "other_name")
    noentry = make(installed, "noentry")
    (noentry / "main.py").unlink()
    (installed / "no_manifest").mkdir()                         # ignored
    found = M.scan(folders, gui_version="1.15.c")
    by = {(p.source, p.plugin_id): p for p in found}
    assert by[(M.BUILT_IN, "alpha")].runnable
    assert by[(M.INSTALLED, "beta")].runnable
    assert by[(M.INSTALLED, "alpha")].problem_code == "conflict"
    assert by[(M.INSTALLED, "newer")].problem_code == "incompatible"
    assert by[(M.INSTALLED, "oldapi")].problem_code == "incompatible"
    assert by[(M.INSTALLED, "broken")].problem_code == "bad_manifest"
    assert "named like the id" in by[(M.INSTALLED, "other_name")].problem
    assert "main.py is missing" in by[(M.INSTALLED, "noentry")].problem
    assert ("installed", "no_manifest") not in by
    assert [p.plugin_id for p in found][0] == "alpha"           # built-in first


def test_a_missing_folder_is_no_error(tmp_path):
    assert M.scan([(M.BUILT_IN, str(tmp_path / "nowhere"))]) == []


def test_the_shipped_plugins_are_valid():
    found = {p.plugin_id: p for p in M.scan([(M.BUILT_IN, M.builtin_folder())])}
    assert set(found) == {"discharge_stations", "explain_line", "explain_result", "low_flow",
                          "map_animator", "map_animator2", "mascot_tips",
                          "report_export"}
    for p in found.values():
        assert p.runnable, p.problem


def test_the_folders():
    assert M.builtin_folder().replace("\\", "/").endswith("src/gui/plugins")
    assert M.user_folder().replace("\\", "/").endswith("CWatM_GUI/plugins")


# --------------------------------------------------------------------------- on / off

class FakeSettings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


class FakeHost:
    def __init__(self):
        self.sessions, self.started, self.stopped = {}, [], []

    def start_plugin(self, manifest, folder, source=""):
        self.started.append(manifest["id"])

    def stop_plugin(self, pid):
        self.stopped.append(pid)


@pytest.fixture
def fake_manager(roots):
    builtin, installed, folders = roots
    make(builtin, "alpha")
    make(installed, "beta")
    make(installed, "newer", min_gui="99.0")
    return M.PluginManager(None, FakeSettings(), folders=folders, gui_version="1.15",
                           host=FakeHost())


def test_defaults_built_in_on_installed_off(fake_manager):
    m = fake_manager
    assert m.is_enabled("alpha") and not m.is_enabled("beta")
    assert not m.is_enabled("newer") and not m.is_enabled("nope")
    assert m.status("alpha") == "enabled" and m.status("beta") == "disabled"
    assert m.status("newer") == "incompatible"
    m.start_enabled()
    assert m.host.started == ["alpha"]


def test_the_users_choice_is_remembered_and_acts_at_once(fake_manager):
    m = fake_manager
    m.set_enabled("alpha", False)
    m.set_enabled("beta", True)
    assert m.settings == {"plugins/enabled/alpha": False, "plugins/enabled/beta": True}
    assert m.host.stopped == ["alpha"] and m.host.started == ["beta"]
    m.settings["plugins/enabled/beta"] = "true"                 # as an ini file reads it
    assert m.is_enabled("beta") and not m.is_enabled("alpha")
    with pytest.raises(KeyError):
        m.set_enabled("newer", True)


# --------------------------------------------------------------------------- real host

@pytest.mark.qt
def test_start_reload_and_shutdown_with_the_real_host(qapp, window, roots):
    builtin, installed, folders = roots
    settle(qapp, window)
    make(builtin, "alpha", """
        def start(api):
            api.add_menu_item("a", "A")
    """)
    from PySide6.QtCore import QSettings
    settings = QSettings(str(builtin.parent / "m.ini"), QSettings.IniFormat)
    profiled = []
    m = M.PluginManager(window, settings, folders=folders, profile=profiled.append)
    try:
        m.start_enabled()
        assert pump(qapp, lambda: m.status("alpha") == "running")
        assert pump(qapp, lambda: m.host.items("alpha") == [("a", "A", "")])
        assert "plugin alpha started" in profiled
        # a new plugin installed and switched on, then Reload: both run
        make(installed, "beta")
        settings.setValue("plugins/enabled/beta", True)
        m.reload()
        assert pump(qapp, lambda: m.status("alpha") == "running"
                    and m.status("beta") == "running")
        # switched off from the GUI: stopped and remembered
        m.set_enabled("alpha", False)
        assert pump(qapp, lambda: m.status("alpha") == "disabled")
        assert m.host.items("alpha") == []
    finally:
        m.shutdown()
        assert pump(qapp, lambda: not m.running(), 10)


@pytest.mark.qt
def test_the_window_forwards_its_events(qapp, window, roots, monkeypatch):
    sent = []

    class Spy:
        def broadcast(self, event, data):
            sent.append((event, data))

    window._plugin_event("settings_saved", {"path": "x"})      # no manager: nothing
    window.plugin_manager = Spy()
    window._plugin_event("settings_saved", {"path": "x"})
    assert sent == [("settings_saved", {"path": "x"})]
    window.plugin_manager = None


@pytest.mark.qt
def test_the_shipped_plugins_through_start_plugins(qapp, window, monkeypatch, tmp_path):
    """The shipped example, started the way cwatm_gui.py starts it."""
    monkeypatch.setattr(M, "user_folder", lambda: str(tmp_path / "none"))
    settle(qapp, window)
    notes = []
    real = window.append_to_cwatminfo
    window.append_to_cwatminfo = lambda text, is_error=False: (notes.append(text),
                                                               real(text, is_error))
    m = window.start_plugins()
    try:
        assert m is not None and window.start_plugins() is m          # only once
        assert pump(qapp, lambda: m.host.items("discharge_stations"))
    finally:
        m.shutdown()
        pump(qapp, lambda: not m.running(), 10)
        window.plugin_manager = None


def test_building_the_window_imports_no_plugin_code():
    """Fast-startup rule: the plugin framework is imported only after the warm-up."""
    code = ("import os, sys; os.environ['QT_QPA_PLATFORM']='offscreen';"
            "from PySide6.QtWidgets import QApplication; app = QApplication([]);"
            "from src.gui.components.main_window import CWatMMainWindow;"
            "w = CWatMMainWindow();"
            "bad = [m for m in sys.modules if m.startswith('src.gui.plugin_api')"
            " or m.startswith('cwatm_plugin')];"
            "print('LOADED', bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=300, cwd=str(__import__('pathlib').Path(__file__).parents[1]))
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("LOADED")]
    assert line == ["LOADED []"], (out.stdout[-2000:], out.stderr[-2000:])


def test_every_shipped_plugin_names_its_author_and_dates():
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "src", "gui", "plugins")
    infos = M.scan([(M.BUILT_IN, folder)])
    assert infos
    for info in infos:
        m = info.manifest
        assert m and m["author"] and m["description"], info.folder
        assert m["created"] and m["created"] <= m["updated"], info.folder
