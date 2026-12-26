"""The plugins in the main window's menus (components/plugin_menus.py) - plan_plugins.md,
step 6: Configure ▸ Plugins, the top-level Plugins menu, the editor's right-click, and
nothing of it for a Beginner."""

import textwrap

import pytest

from src.gui.plugin_api import manager as M
from test_gui_commands import _wait_for_mask_builds, window  # noqa: F401
from test_plugin_host import pump, settle
from test_plugin_manager import make

PLUGIN = """
    SEEN = []
    def start(api):
        api.add_menu_item("go", "Go & see", on_click=lambda api: SEEN.append("menu"),
                          tooltip="does it")
        api.add_context_item("ctx", "Explain line",
                             on_click=lambda api, line, sec: SEEN.append((line, sec)))
"""


@pytest.fixture
def started(qapp, window, tmp_path, monkeypatch):
    builtin, installed = tmp_path / "builtin", tmp_path / "installed"
    builtin.mkdir()
    installed.mkdir()
    make(builtin, "demo", textwrap.dedent(PLUGIN), name="Demo",
         description="A test plugin")
    make(installed, "extra", name="Extra")                  # installed: off
    make(installed, "newer", name="Newer", min_gui="99.0")  # cannot run
    monkeypatch.setattr(M, "builtin_folder", lambda: str(builtin))
    monkeypatch.setattr(M, "user_folder", lambda: str(installed))
    window._experience_level = "Expert"
    window._apply_menu_level()
    settle(qapp, window)
    m = window.start_plugins()
    assert m is not None
    yield window, m
    m.shutdown()
    pump(qapp, lambda: not m.running(), 10)
    window.plugin_manager = None


def plugin_module(m, pid="demo"):
    return m.host.sessions[pid].runner.module


def open_window(qapp, window):
    win = window.open_plugins_window()
    pump(qapp, lambda: False, 0.1)
    return win


def names(win):
    return [info.name for info in win._rows]


def select(win, name):
    from PySide6.QtCore import Qt
    row = names(win).index(name)
    for r in range(win.plugin_list.count()):              # the group titles have no row
        if win.plugin_list.item(r).data(Qt.UserRole) == row:
            win.plugin_list.setCurrentRow(r)


@pytest.mark.qt
def test_before_plugins_start(qapp, window, tmp_path, monkeypatch):
    monkeypatch.setattr(M, "builtin_folder", lambda: str(tmp_path / "none"))
    monkeypatch.setattr(M, "user_folder", lambda: str(tmp_path / "none2"))
    assert not window._plugins_menu.menuAction().isVisible()
    action = window._configure_plugins_action
    assert action.isVisible() and action.text() == "Plugins…"
    configure = window._menus[4]
    assert configure.title() == "Configure" and action in configure.actions()
    assert not any(a.menu() for a in configure.actions())             # no sub-menu
    menu_bar_titles = [a.text() for a in window.menu_bar.actions()]
    assert menu_bar_titles.index("Plugins") == menu_bar_titles.index("Analyse") + 1
    win = open_window(qapp, window)                    # before the plugins started
    assert win.plugin_list.count() == 0 and not win.install_button.isEnabled()
    assert win.empty_label.text() == "Plugins start shortly after the GUI opens"
    settle(qapp, window)
    m = window.start_plugins()                         # the open window fills itself
    assert win.manager is m and win.install_button.isEnabled()
    assert win.empty_label.text() == "No plugins found"
    win.close()
    m.shutdown()
    pump(qapp, lambda: not m.running(), 10)
    window.plugin_manager = None

@pytest.mark.qt
def test_the_plugins_menu_appears_and_a_click_reaches_the_plugin(qapp, started):
    window, m = started
    assert pump(qapp, lambda: window._plugins_menu.menuAction().isVisible())
    subs = [a for a in window._plugins_menu.actions() if a.menu()]
    assert [a.text() for a in subs] == ["Demo"]
    item = subs[0].menu().actions()[0]
    assert item.text() == "Go && see" and item.toolTip() == "does it"
    item.trigger()
    assert pump(qapp, lambda: plugin_module(m).SEEN == ["menu"])


@pytest.mark.qt
def test_the_plugins_window_lists_shows_and_switches(qapp, started):
    window, m = started
    assert pump(qapp, lambda: m.status("demo") == "running")
    win = open_window(qapp, window)
    assert window.open_plugins_window() is win                       # one at a time
    assert sorted(names(win)) == ["Demo", "Extra", "Newer"]
    select(win, "Demo")
    assert win.head.text() == "Demo" and win.description.text() == "A test plugin"
    assert win.on_box.isEnabled() and win.on_box.isChecked()
    assert "built-in plugin" in win.sub.text() and win.uninstall_button.isEnabled()
    select(win, "Extra")
    assert not win.on_box.isChecked() and win.uninstall_button.isEnabled()
    select(win, "Newer")
    assert not win.on_box.isEnabled() and "99.0" in win.problem.text()
    select(win, "Demo")
    win.on_box.setChecked(False)                                     # turn it off
    assert pump(qapp, lambda: m.status("demo") == "disabled")
    assert pump(qapp, lambda: not window._plugins_menu.menuAction().isVisible())
    assert window._settings.value("plugins/enabled/demo") in (False, "false")
    assert win.head.text() == "Demo" and not win.on_box.isChecked()  # selection kept
    win.on_box.setChecked(True)                                      # and on again
    assert pump(qapp, lambda: window._plugins_menu.menuAction().isVisible())
    win.close()
    pump(qapp, lambda: False, 0.2)
    assert window._plugins_window is None

@pytest.mark.qt
def test_a_beginner_sees_no_plugin_menus(qapp, started):
    window, m = started
    assert pump(qapp, lambda: window._plugins_menu.menuAction().isVisible())
    window._experience_level = "Beginner"
    window._apply_menu_level()
    assert not window._plugins_menu.menuAction().isVisible()
    assert not window._configure_plugins_action.isVisible()
    from PySide6.QtWidgets import QMenu
    menu = QMenu()
    window._editor_context_menu(menu, 0)
    assert menu.actions() == []
    window._experience_level = "Expert"
    window._apply_menu_level()
    assert window._plugins_menu.menuAction().isVisible()


@pytest.mark.qt
def test_the_right_click_item_gets_line_and_section(qapp, started):
    window, m = started
    window.text_area.setPlainText("[FILE_PATHS]\nPathRoot = x\n[OPTIONS]\nfoo = True\n")
    assert pump(qapp, lambda: m.host.items("demo", kind="context"))
    from PySide6.QtWidgets import QMenu
    menu = QMenu()
    window._editor_context_menu(menu, 3)
    actions = [a for a in menu.actions() if a.text()]
    assert [a.text() for a in actions] == ["Explain line"]
    assert actions[0].toolTip() == "From the plugin Demo"
    actions[0].trigger()
    assert pump(qapp, lambda: (4, "OPTIONS") in plugin_module(m).SEEN)


@pytest.mark.qt
def test_the_editor_has_the_hook(qapp, window):
    assert window.text_area.context_menu_hook == window._editor_context_menu
