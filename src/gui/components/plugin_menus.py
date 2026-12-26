"""
``PluginMenusMixin`` - the plugins in the main window's menus (plan_plugins.md, step 6).

- **Configure ▸ Plugins…** - one item, like *Preferences…*: it opens the Plugins window
  (``widgets/plugins_window.py``: the plugins on the left, the selected one's page on the
  right, install / plugin folder / reload below). Built at construction as a plain action,
  so nothing of ``src/gui/plugin_api`` is imported before plugins start (fast-startup
  rule).
- **Plugins** (top level, right of Analyse) - one sub-menu per running plugin with the
  items it added (``add_menu_item``). **Hidden while no plugin has added an item.**
- **Right-click in the settings editor** - the items plugins added with
  ``add_context_item``, after the standard entries (``SettingsEditor.context_menu_hook``).

A **Beginner** sees none of them (``_update_plugin_menus_visibility``, run by
``_apply_menu_level``).

Plugins are started by ``start_plugins`` - called by ``cwatm_gui.py`` after the window
shows and the background warm-up finished - and told about the window's events by
``_plugin_event``.
"""

from src.gui.utils.gui_log import get_logger

log = get_logger("plugin_menus")


# what each permission lets a plugin do - shown before an install and in Details
PERMISSION_TEXT = {
    "read_settings": "read the settings file",
    "write_settings": "change the settings in the editor (never saved by itself)",
    "read_outputs": "read the results in PathOut",
    "run": "start a CWatM run of the saved settings",
}


def _menu_text(text):
    """A plugin's text as a menu label: ``&`` is shown, never a mnemonic."""
    return str(text).replace("&", "&&")


class PluginMenusMixin:

    # ------------------------------------------------------------ starting

    def start_plugins(self, profile=None):
        """Find the plugins and start the enabled ones. Called by cwatm_gui.py only after
        the window shows and the background warm-up finished - constructing the window
        imports nothing of src/gui/plugin_api/."""
        if getattr(self, "plugin_manager", None) is not None:
            return self.plugin_manager
        try:
            from src.gui.plugin_api.manager import PluginManager
            manager = PluginManager(self, self._settings, profile=profile)
            manager.host.items_changed.connect(self._rebuild_plugins_menu)
            manager.host.status_changed.connect(self._rebuild_plugins_menu)
            self.plugin_manager = manager
            manager.start_enabled()
        except Exception:
            log.warning("plugins not started", exc_info=True)
            self.plugin_manager = None
        win = getattr(self, "_plugins_window", None)      # opened before the start
        if win is not None and self.plugin_manager is not None:
            try:
                win.attach(self.plugin_manager)
            except RuntimeError:
                self._plugins_window = None
        return self.plugin_manager

    def _plugin_event(self, event, data):
        """Announce `event` to the running plugins; nothing before plugins started."""
        manager = getattr(self, "plugin_manager", None)
        if manager is None:
            return
        try:
            manager.broadcast(event, data)
        except Exception:
            log.warning("plugin event %s not sent", event, exc_info=True)

    # ------------------------------------------------------------ building (construction)

    def _build_plugins_menu(self, menu_bar):
        """The top-level Plugins menu - empty and hidden until a plugin adds an item."""
        menu = menu_bar.addMenu("Plugins")
        menu.setToolTipsVisible(True)
        menu.menuAction().setVisible(False)
        self._plugins_menu = menu
        return menu

    def _build_configure_plugins_action(self, configure_menu):
        """Configure ▸ Plugins… - one item, like Preferences…: it opens the Plugins window,
        which holds everything (on/off, install, uninstall, reload, the folders)."""
        action = configure_menu.addAction("Plugins…")
        action.setToolTip("Turn plugins on or off, install, uninstall and reload them")
        action.triggered.connect(lambda: self.open_plugins_window())
        self._configure_plugins_action = action
        return action

    # ------------------------------------------------------------ switching

    def _set_plugin_enabled(self, plugin_id, on):
        manager = getattr(self, "plugin_manager", None)
        if manager is None:
            return
        try:
            manager.set_enabled(plugin_id, on)
            if on:
                self.status_bar.showMessage(f"Plugin {plugin_id} started")
            else:
                self.status_bar.showMessage(f"Plugin {plugin_id} stopped")
        except Exception as exc:
            log.warning("plugin %s not switched", plugin_id, exc_info=True)
            self.status_bar.showMessage(f"Plugin {plugin_id}: {exc}")

    def _reload_plugins(self):
        manager = getattr(self, "plugin_manager", None)
        if manager is not None:
            manager.reload()
            self.status_bar.showMessage("Plugins reloaded")

    def _open_plugin_folder(self):
        import os
        from src.gui.plugin_api.manager import user_folder
        from src.gui.utils.open_path import open_path
        folder = user_folder()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            self.status_bar.showMessage(f"Plugin folder not created: {exc}")
            return
        if not open_path(folder):
            self.status_bar.showMessage(f"Plugin folder: {folder}")

    # ------------------------------------------------------------ manage / install

    def open_plugins_window(self):
        """Configure ▸ Plugins… - one non-modal window at a time. Opened before the plugins
        have started, it says so and fills itself when they start (``start_plugins``)."""
        win = getattr(self, "_plugins_window", None)
        if win is not None:
            try:
                win.raise_()
                win.activateWindow()
                return win
            except RuntimeError:
                self._plugins_window = None
        from src.gui.widgets.plugins_window import PluginsWindow
        win = PluginsWindow(self)
        self._plugins_window = win
        win.show()
        return win

    def install_plugin_from_file(self, path=None, parent=None):
        """Ask for the plugin file (``InstallPluginDialog``), check it, ask, install.
        Returns the installed PluginInfo or None."""
        from PySide6.QtWidgets import QMessageBox
        from src.gui.plugin_api.installer import InstallError
        from src.gui.utils.i18n import tr
        manager = getattr(self, "plugin_manager", None)
        parent = parent or self
        if manager is None:
            self.status_bar.showMessage("Plugins start shortly after the GUI opens")
            return None
        if path is None:
            from src.gui.widgets.plugin_dialogs import InstallPluginDialog
            path = InstallPluginDialog.ask(parent)
            if not path:
                return None
        try:
            package = manager.inspect(path)
        except InstallError as exc:
            QMessageBox.warning(parent, "Install plugin",
                                tr("The plugin cannot be installed:") + f"\n\n{exc}")
            return None
        old = manager.installed_version(package.plugin_id)
        if not self._confirm_plugin_install(package, old, parent):
            self.status_bar.showMessage("Install cancelled")
            return None
        try:
            info = manager.install(package)
        except InstallError as exc:
            QMessageBox.warning(parent, "Install plugin",
                                tr("The plugin cannot be installed:") + f"\n\n{exc}")
            return None
        name = package.manifest["name"]
        if old is None:
            self.status_bar.showMessage(f"Plugin {name} installed - turn it on in "
                                        "Configure ▸ Plugins")
        else:
            self.status_bar.showMessage(f"Plugin {name} updated")
        self._rebuild_plugins_menu()
        return info

    def _confirm_plugin_install(self, package, old_version, parent):
        """Ask before a plugin is installed: who made it, what it may do, the warning."""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QMessageBox
        from src.gui.utils.i18n import tr
        m = package.manifest
        if old_version is None:
            question = tr(f"Install the plugin {m['name']} {m['version']}?")
        else:
            question = tr(f"Replace the plugin {m['name']} {old_version or '?'} with "
                          f"version {m['version']}?")
        lines = []
        if m.get("author"):
            lines.append(tr(f"By: {m['author']}"))
        if m.get("description"):
            lines.append(m["description"])
        lines.append("")
        if m.get("permissions"):
            lines.append(tr("It may:"))
            lines += ["  • " + tr(PERMISSION_TEXT.get(p, p)) for p in m["permissions"]]
        else:
            lines.append(tr("It asks for no access to the settings, the results or runs."))
        lines.append("")
        lines.append(tr("A plugin has full access to your PC and your Accelerator login. "
                        "Install only plugins from people you trust."))
        if old_version is None:
            lines.append(tr("It is installed turned off - turn it on in Configure ▸ "
                            "Plugins."))
        box = QMessageBox(QMessageBox.Warning, tr("Install plugin"), question,
                          QMessageBox.NoButton, parent)
        box.setTextFormat(Qt.PlainText)
        box.setInformativeText("\n".join(lines))
        install = box.addButton(tr("Install"), QMessageBox.AcceptRole)
        cancel = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is install

    def uninstall_plugin(self, info_or_id, parent=None):
        """Ask, then uninstall: a plugin from a file is deleted, one that comes with the
        GUI moves to *Available*. True when it is gone."""
        from PySide6.QtWidgets import QMessageBox
        from src.gui.plugin_api.installer import InstallError, package_name
        from src.gui.plugin_api.manager import BUILT_IN
        from src.gui.utils.i18n import tr
        manager = getattr(self, "plugin_manager", None)
        parent = parent or self
        if manager is None:
            return False
        info = info_or_id
        if isinstance(info, str):
            info = manager.info(info) or next(
                (p for p in manager.plugins if p.plugin_id == info_or_id), None)
        if info is None:
            return False
        name = info.name
        if info.source == BUILT_IN:
            question = tr(f"Uninstall the plugin {name}? You can install it again at any "
                          "time from the Available list - no file is needed.")
        elif info.manifest:
            question = tr(f"Uninstall the plugin {name}? Its folder is deleted. To install "
                          f"it again you need its plugin file ({package_name(info.manifest)}).")
        else:
            question = tr(f"Uninstall the plugin {name}? Its folder is deleted.")
        if QMessageBox.question(
                parent, "Uninstall plugin",
                question, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        try:
            manager.uninstall(info)
        except InstallError as exc:
            QMessageBox.warning(parent, "Uninstall plugin", str(exc))
            return False
        self.status_bar.showMessage(f"Plugin {name} uninstalled")
        self._rebuild_plugins_menu()
        return True

    def restore_plugin(self, info):
        """Install an uninstalled plugin that comes with the GUI again - no file needed."""
        manager = getattr(self, "plugin_manager", None)
        if manager is None:
            return
        try:
            manager.restore(info.plugin_id)
            self.status_bar.showMessage(f"Plugin {info.name} installed")
        except Exception as exc:
            log.warning("plugin %s not restored", info.plugin_id, exc_info=True)
            self.status_bar.showMessage(f"Plugin {info.name}: {exc}")
        self._rebuild_plugins_menu()

    def save_plugin_file(self, info, parent=None, path=None):
        """Write a plugin as the one file others install it from. Returns its path."""
        import os
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from src.gui.plugin_api.installer import InstallError, package_name
        manager = getattr(self, "plugin_manager", None)
        parent = parent or self
        if manager is None or not info.manifest:
            return None
        if path is None:
            start = os.path.join(os.path.expanduser("~"), package_name(info.manifest))
            path, _ = QFileDialog.getSaveFileName(parent, "Save as plugin file", start,
                                                  "CWatM plugin (*.zip)")
            if not path:
                return None
        try:
            manager.pack(info, path)
        except InstallError as exc:
            QMessageBox.warning(parent, "Save as plugin file", str(exc))
            return None
        self.status_bar.showMessage(f"Plugin file saved: {path}")
        return path

    # ------------------------------------------------------------ the Plugins menu

    def _rebuild_plugins_menu(self, *_):
        menu = getattr(self, "_plugins_menu", None)
        manager = getattr(self, "plugin_manager", None)
        if menu is None:
            return
        try:
            menu.clear()
        except RuntimeError:
            return
        self._plugin_submenus = []
        if manager is not None:
            for info in manager.plugins:
                items = manager.host.items(info.plugin_id, kind="menu") \
                    if info.runnable else []
                if not items or manager.host.sessions.get(info.plugin_id) is None \
                        or manager.host.sessions[info.plugin_id].folder != info.folder:
                    continue
                sub = menu.addMenu(_menu_text(info.name))
                sub.setToolTipsVisible(True)
                self._plugin_submenus.append(sub)        # keep a Python reference
                for item_id, text, tooltip in items:
                    action = sub.addAction(_menu_text(text))
                    if tooltip:
                        action.setToolTip(tooltip)
                    action.triggered.connect(
                        lambda _=False, pid=info.plugin_id, iid=item_id:
                        manager.host.click(pid, iid))
        self._update_plugin_menus_visibility()

    def _update_plugin_menus_visibility(self):
        """Beginner: no plugin menus at all; else the Plugins menu only when a plugin
        added an item. Run from ``_apply_menu_level`` and after every rebuild."""
        beginner = getattr(self, "_experience_level", "Expert") == "Beginner"
        try:
            menu = getattr(self, "_plugins_menu", None)
            if menu is not None:
                menu.menuAction().setVisible(not beginner and bool(menu.actions()))
            conf = getattr(self, "_configure_plugins_action", None)
            if conf is not None:
                conf.setVisible(not beginner)
        except RuntimeError:
            log.debug("plugin menus already gone", exc_info=True)

    # ------------------------------------------------------------ right-click

    def _editor_context_menu(self, menu, row):
        """``SettingsEditor.context_menu_hook``: the plugins' right-click items for the
        line `row` (0-based) of the active editor."""
        manager = getattr(self, "plugin_manager", None)
        if manager is None or getattr(self, "_experience_level", "Expert") == "Beginner":
            return
        entries = []
        for info in manager.plugins:
            if info.runnable:
                for item_id, text, _tip in manager.host.items(info.plugin_id,
                                                              kind="context"):
                    entries.append((info, item_id, text))
        if not entries:
            return
        from src.gui.utils.settings_text import section_of
        lines = self.text_area.toPlainText().split("\n")
        section = section_of(lines, min(row, len(lines) - 1)) if lines else ""
        menu.addSeparator()
        for info, item_id, text in entries:
            action = menu.addAction(_menu_text(text))
            action.setToolTip(f"From the plugin {info.name}")
            action.triggered.connect(
                lambda _=False, pid=info.plugin_id, iid=item_id:
                manager.host.context_click(pid, iid, row + 1, section))
