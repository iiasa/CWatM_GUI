"""Installing plugins (src/gui/plugin_api/installer.py) and the Plugins window
(widgets/plugins_window.py) - plan_plugins.md, step 7."""

import json
import os
import stat
import textwrap
import zipfile

import pytest

from src.gui.plugin_api import installer as I
from src.gui.plugin_api import manager as M
from test_gui_commands import _wait_for_mask_builds, window  # noqa: F401
from test_plugin_host import pump, settle

MANIFEST = {"id": "station", "name": "Station tools", "version": "1.0",
            "author": "A. Hydrologist", "description": "Discharge at a station",
            "plugin_api": 1, "entry": "main.py", "permissions": ["read_outputs"]}
CODE = "SEEN = []\ndef start(api):\n    api.add_menu_item('go', 'Go', on_click=lambda a: SEEN.append(1))\n"


def make_zip(path, files=None, manifest=None, top="station"):
    """A plugin zip; `files` maps a path inside the plugin folder to its text."""
    data = dict(MANIFEST, **(manifest or {}))
    files = {"plugin.json": json.dumps(data), "main.py": CODE, **(files or {})}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}" if top else name, text)
    return str(path)


# --------------------------------------------------------------------------- inspect

def test_a_good_zip_in_a_folder_or_flat(tmp_path):
    for top in ("station", "", "any_name"):
        pkg = I.inspect_zip(make_zip(tmp_path / f"p{top}.zip", top=top), "1.15.c")
        assert pkg.plugin_id == "station" and pkg.manifest["permissions"] == ["read_outputs"]
        assert sorted(rel for _i, rel in pkg.members) == ["main.py", "plugin.json"]


@pytest.mark.parametrize("name", [
    "../evil.py", "station/../../evil.py", "/abs/evil.py", "C:/evil.py", "C:evil.py",
    "station\\..\\..\\evil.py", "station/sub/../../../evil.py", "station/con.txt",
    "station/a:stream", "station/trailing. ",
])
def test_zip_slip_and_bad_names_are_refused(tmp_path, name):
    path = make_zip(tmp_path / "p.zip")
    with zipfile.ZipFile(path, "a") as z:
        z.writestr(zipfile.ZipInfo(name), "x")
    with pytest.raises(I.InstallError):
        I.inspect_zip(path)


def test_a_symlink_entry_is_refused(tmp_path):
    path = make_zip(tmp_path / "p.zip")
    with zipfile.ZipFile(path, "a") as z:
        info = zipfile.ZipInfo("station/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, "/etc/passwd")
    with pytest.raises(I.InstallError, match="link"):
        I.inspect_zip(path)


def test_a_zip_bomb_is_refused(tmp_path):
    path = make_zip(tmp_path / "p.zip", files={"big.bin": "0" * (5 * 1024 * 1024)})
    with pytest.raises(I.InstallError, match="unusual size"):
        I.inspect_zip(path)


@pytest.mark.parametrize("kwargs,match", [
    ({"manifest": {"plugin_api": 9}}, "plugin API"),
    ({"manifest": {"min_gui": "99.0"}}, "99.0"),
    ({"manifest": {"entry": "other.py"}}, "other.py is not in the zip"),
    ({"manifest": {"permissions": ["format_disk"]}}, "unknown permission"),
])
def test_a_wrong_manifest_is_refused(tmp_path, kwargs, match):
    with pytest.raises(I.InstallError, match=match):
        I.inspect_zip(make_zip(tmp_path / "p.zip", **kwargs), "1.15")


def test_no_manifest_two_tops_not_a_zip_and_builtin_ids(tmp_path):
    path = tmp_path / "two.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("a/plugin.json", json.dumps(MANIFEST))
        z.writestr("b/main.py", CODE)
    with pytest.raises(I.InstallError, match="no plugin.json"):
        I.inspect_zip(str(path))
    (tmp_path / "x.zip").write_text("not a zip")
    with pytest.raises(I.InstallError, match="not a readable zip"):
        I.inspect_zip(str(tmp_path / "x.zip"))
    with pytest.raises(I.InstallError, match="comes with the GUI"):
        I.inspect_zip(make_zip(tmp_path / "p.zip", manifest={"id": "hello"},
                               top="hello"), builtin_ids={"hello"})


# --------------------------------------------------------------------------- install

def test_install_update_and_uninstall_on_disk(tmp_path):
    root = tmp_path / "plugins"
    pkg = I.inspect_zip(make_zip(tmp_path / "p.zip", files={"vendor/lib.py": "X = 1"}))
    folder = I.install(pkg, str(root))
    assert os.path.isfile(os.path.join(folder, "vendor", "lib.py"))
    assert I.installed_version(str(root), "station") == "1.0"
    (root / "station" / "leftover.txt").write_text("old")
    pkg2 = I.inspect_zip(make_zip(tmp_path / "p2.zip", manifest={"version": "2.0"}))
    I.install(pkg2, str(root))
    assert I.installed_version(str(root), "station") == "2.0"
    assert not (root / "station" / "leftover.txt").exists()          # replaced whole
    assert sorted(os.listdir(root)) == ["station"]                   # no .old/.installing
    with pytest.raises(I.InstallError):
        I.uninstall(str(tmp_path), str(root))                        # not inside root
    I.uninstall(str(root / "station"), str(root))
    assert os.listdir(root) == []
    assert I.installed_version(str(root), "station") is None


def test_a_failed_unpack_leaves_the_old_install(tmp_path, monkeypatch):
    root = tmp_path / "plugins"
    I.install(I.inspect_zip(make_zip(tmp_path / "p.zip")), str(root))
    pkg2 = I.inspect_zip(make_zip(tmp_path / "p2.zip", manifest={"version": "2.0"}))
    monkeypatch.setattr(I, "MAX_TOTAL", 10)                          # fails while writing
    with pytest.raises(I.InstallError):
        I.install(pkg2, str(root))
    assert I.installed_version(str(root), "station") == "1.0"
    assert sorted(os.listdir(root)) == ["station"]


# --------------------------------------------------------------------------- in the GUI

@pytest.fixture
def gui(qapp, window, tmp_path, monkeypatch):
    builtin, installed = tmp_path / "builtin", tmp_path / "installed"
    builtin.mkdir()
    installed.mkdir()
    monkeypatch.setattr(M, "builtin_folder", lambda: str(builtin))
    monkeypatch.setattr(M, "user_folder", lambda: str(installed))
    from PySide6.QtWidgets import QMessageBox
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warnings.append(a[2]) or QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    asked = []
    monkeypatch.setattr(type(window), "_confirm_plugin_install",
                        lambda self, pkg, old, parent: asked.append((pkg.plugin_id, old))
                        or True)
    window._experience_level = "Expert"
    settle(qapp, window)
    m = window.start_plugins()
    yield window, m, installed, asked, warnings
    m.shutdown()
    pump(qapp, lambda: not m.running(), 10)
    window.plugin_manager = None


@pytest.mark.qt
def test_install_turn_on_update_and_uninstall_in_the_gui(qapp, gui, tmp_path):
    window, m, installed, asked, warnings = gui
    info = window.install_plugin_from_file(make_zip(tmp_path / "p.zip"))
    assert info is not None and asked == [("station", None)] and warnings == []
    assert m.status("station") == "disabled"                         # new install: off
    window._set_plugin_enabled("station", True)
    assert pump(qapp, lambda: window._plugins_menu.menuAction().isVisible())
    # an update while it runs: stopped, replaced, started again
    window.install_plugin_from_file(make_zip(tmp_path / "p2.zip",
                                             manifest={"version": "2.0"}))
    assert asked[-1] == ("station", "1.0")
    assert pump(qapp, lambda: m.status("station") == "running")
    assert m.info("station").manifest["version"] == "2.0"
    assert window.uninstall_plugin("station")
    assert not (installed / "station").exists()
    assert pump(qapp, lambda: not window._plugins_menu.menuAction().isVisible())
    assert window._settings.value("plugins/enabled/station") is None


@pytest.mark.qt
def test_a_bad_zip_is_explained_and_a_cancel_installs_nothing(qapp, gui, tmp_path,
                                                              monkeypatch):
    window, m, installed, asked, warnings = gui
    bad = make_zip(tmp_path / "bad.zip", manifest={"plugin_api": 9})
    assert window.install_plugin_from_file(bad) is None
    assert "plugin API" in warnings[-1] and asked == []
    monkeypatch.setattr(type(window), "_confirm_plugin_install",
                        lambda self, pkg, old, parent: False)
    assert window.install_plugin_from_file(make_zip(tmp_path / "p.zip")) is None
    assert not (installed / "station").exists()


@pytest.mark.qt
def test_the_confirmation_names_the_risk_and_the_permissions(qapp, window, tmp_path,
                                                            monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    shown = {}

    def fake_exec(box):
        shown["text"], shown["info"] = box.text(), box.informativeText()
        shown["default"] = box.defaultButton().text()
        return 0
    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    pkg = I.inspect_zip(make_zip(tmp_path / "p.zip"))
    assert window._confirm_plugin_install(pkg, None, window) is False   # nothing clicked
    assert shown["text"] == "Install the plugin Station tools 1.0?"
    assert "full access to your PC and your Accelerator login" in shown["info"]
    assert "read the results in PathOut" in shown["info"]
    assert "A. Hydrologist" in shown["info"] and "turned off" in shown["info"]
    assert shown["default"] == "Cancel"


@pytest.mark.qt
def test_the_plugins_window(qapp, gui, tmp_path):
    window, m, installed, asked, warnings = gui
    window.install_plugin_from_file(make_zip(tmp_path / "p.zip"))
    win = window.open_plugins_window()
    assert window.open_plugins_window() is win                      # one at a time
    assert win.plugin_list.count() == 1 and win.head.text() == "Station tools"
    assert "Version 1.0" in win.sub.text() and "A. Hydrologist" in win.sub.text()
    assert "installed plugin" in win.sub.text()
    assert "read the results in PathOut" in win.permissions.text()
    assert win.status.text() == "Status: Off" and not win.on_box.isChecked()
    assert win.uninstall_button.isEnabled()
    win.on_box.click()                                               # turn it on
    assert pump(qapp, lambda: win.status.text() == "Status: On")
    assert win.on_box.isChecked()
    win.uninstall_button.click()
    assert pump(qapp, lambda: win.plugin_list.count() == 0)
    assert win.pages.currentIndex() == 0 and win.empty_label.text() == "No plugins found"
    win.close()
    pump(qapp, lambda: False, 0.2)
    assert window._plugins_window is None
