"""
Configure ▸ Plugins… - ``PluginsWindow`` (plan_plugins.md, step 7), laid out like the
Preferences window: the plugins in a list on the left, the selected plugin's page on the
right (what it is, on/off, what it may do, its last error, *Uninstall*, *Open folder*), and
the general actions below (*Install from file…*, *Open plugin folder*, *Reload plugins*).

Non-modal; a change applies at once. The work itself (manager calls, the confirmations) is
the main window's (``plugin_menus.PluginMenusMixin``). Built fresh on every open (the theme
rule) and refreshed when a plugin starts, stops or changes its items; opened before the
plugins have started it says so and fills itself when they do (``attach``).
"""

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from src.gui.utils import theme
from src.gui.utils.gui_log import get_logger
from src.gui.utils.i18n import tr
from src.gui.utils.window_geometry import scaled_default_size

log = get_logger("plugins_window")

STATUS_TEXT = {
    "running": "On", "starting": "Starting", "enabled": "On", "stopping": "Stopping",
    "stopped": "Off", "disabled": "Off", "error": "⚠ Stopped after errors",
    "incompatible": "Does not fit this GUI", "conflict": "Same id as another plugin",
    "bad_manifest": "Broken plugin.json", "missing": "Missing",
}


class _WrapLabel(QLabel):
    """A word-wrapped plain label (``PluginsWindow._fit_page`` sizes the page for it)."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setWordWrap(True)


class PluginsWindow(QDialog):

    def __init__(self, mw):
        super().__init__(mw)
        self.mw = mw
        self.manager = None
        self._rows = []
        self._filling = False
        self.setWindowTitle("Plugins")
        self.setModal(False)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(*scaled_default_size(self, 780, 540))
        self._build_ui()
        from src.gui.widgets.preferences_window import category_style
        self.setStyleSheet(category_style())
        self.attach(getattr(mw, "plugin_manager", None))

    # ------------------------------------------------------------ layout

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 12)
        outer.setSpacing(12)
        body = QHBoxLayout()
        body.setSpacing(12)
        outer.addLayout(body, 1)

        # left: the plugins (styled like the Preferences categories; row height from
        # the font, not from ::item padding - see PreferencesWindow._build_ui)
        self.plugin_list = QListWidget()
        self.plugin_list.setObjectName("prefCats")
        self.plugin_list.setFixedWidth(200)
        self.plugin_list.setSpacing(2)
        self.plugin_list.currentRowChanged.connect(lambda _row: self._show_selected())
        body.addWidget(self.plugin_list)

        # right: the selected plugin's page in a framed panel
        panel = QFrame()
        panel.setObjectName("prefPanel")
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        panel_lay.addWidget(self.pages)
        body.addWidget(panel, 1)

        self.empty_page = QWidget()
        empty_lay = QVBoxLayout(self.empty_page)
        empty_lay.setContentsMargins(18, 16, 18, 16)
        self.empty_label = QLabel("No plugins found")
        self.empty_label.setObjectName("prefSub")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignCenter)
        empty_lay.addWidget(self.empty_label)
        self.pages.addWidget(self.empty_page)
        self.pages.addWidget(self._plugin_page())

        warning = QLabel("Plugins add their own entries to the GUI. A plugin has full access "
                         "to your PC and your Accelerator login - install only plugins from "
                         "people you trust.")
        warning.setObjectName("prefSub")
        warning.setWordWrap(True)
        outer.addWidget(warning)

        row = QHBoxLayout()
        self.install_button = QPushButton("Install from file…")
        self.install_button.setToolTip("Install a plugin from a .zip file")
        self.install_button.clicked.connect(self._install)
        self.plugin_folder_button = QPushButton("Open plugin folder")
        self.plugin_folder_button.setToolTip("The folder for plugins you install yourself")
        self.plugin_folder_button.clicked.connect(lambda: self.mw._open_plugin_folder())
        self.reload_button = QPushButton("Reload plugins")
        self.reload_button.setToolTip("Stop all plugins, look for plugins again and start "
                                      "the ones that are on")
        self.reload_button.clicked.connect(self._reload)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.close)
        for b in (self.install_button, self.plugin_folder_button, self.reload_button):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close_button)
        outer.addLayout(row)

    def _plugin_page(self):
        """The selected plugin's page: its texts in a scroll area (a long description
        squeezed into a short window would otherwise lose its first and last lines -
        a word-wrapped QLabel given less than its height-for-width is cut top and
        bottom), the buttons fixed below it."""
        from PySide6.QtWidgets import QScrollArea
        outer = QWidget()
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 16)
        outer_lay.setSpacing(0)
        page = QWidget()
        page.setObjectName("pluginPageBody")
        page.setStyleSheet("#pluginPageBody { background: transparent; }")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(page)
        outer_lay.addWidget(scroll, 1)
        lay = QVBoxLayout(page)
        self._page_scroll, self._page_body = scroll, page
        self._page_viewport = scroll.viewport()
        self._page_viewport.installEventFilter(self)
        lay.setContentsMargins(18, 16, 18, 8)
        lay.setSpacing(9)
        self.head = QLabel()
        self.head.setObjectName("prefHead")
        self.head.setTextFormat(Qt.PlainText)
        lay.addWidget(self.head)
        self.sub = QLabel()
        self.sub.setObjectName("prefSub")
        self.sub.setTextFormat(Qt.PlainText)
        lay.addWidget(self.sub)
        self.description = _WrapLabel()
        self.description.setTextFormat(Qt.PlainText)
        self.description.setWordWrap(True)
        lay.addWidget(self.description)
        lay.addSpacing(4)
        self.on_box = QCheckBox("Turned on")
        self.on_box.setToolTip("The plugin runs and adds its entries to the GUI")
        self.on_box.toggled.connect(self._toggle)
        lay.addWidget(self.on_box)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        lay.addWidget(self.status)
        lay.addSpacing(4)
        self.permissions = _WrapLabel()
        self.permissions.setTextFormat(Qt.PlainText)
        self.permissions.setWordWrap(True)
        lay.addWidget(self.permissions)
        self.problem = _WrapLabel()
        self.problem.setTextFormat(Qt.PlainText)
        self.problem.setWordWrap(True)
        self.problem.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.problem)
        self.folder = _WrapLabel()
        self.folder.setObjectName("prefSub")
        self.folder.setTextFormat(Qt.PlainText)
        self.folder.setWordWrap(True)
        self.folder.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.folder)
        lay.addStretch(1)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(18, 8, 18, 0)
        self.uninstall_button = QPushButton("Uninstall")
        self.uninstall_button.setToolTip("Only for plugins you installed yourself")
        self.uninstall_button.clicked.connect(self._uninstall)
        self.folder_button = QPushButton("Open folder")
        self.folder_button.setToolTip("Open the selected plugin's folder")
        self.folder_button.clicked.connect(self._open_folder)
        buttons.addWidget(self.uninstall_button)
        buttons.addWidget(self.folder_button)
        buttons.addStretch(1)
        outer_lay.addLayout(buttons)
        return outer

    # ------------------------------------------------------------ the plugins

    def attach(self, manager):
        """Show the plugins of `manager` (None: they have not started yet)."""
        if manager is None or manager is self.manager:
            self.refresh()
            return
        self.manager = manager
        manager.host.status_changed.connect(self.refresh)
        manager.host.items_changed.connect(self.refresh)
        self.refresh()

    def selected(self):
        """The PluginInfo of the selected row, else None."""
        row = self.plugin_list.currentRow()
        return self._rows[row] if 0 <= row < len(self._rows) else None

    def _is_active(self, info):
        """The plugin that runs under this id (a conflicting copy never does)."""
        return info is not None and info.runnable and \
            self.manager.info(info.plugin_id) is info

    def _is_on(self, info):
        return self._is_active(info) and self.manager.is_enabled(info.plugin_id) and \
            self.manager.status(info) != "error"

    def refresh(self, *_):
        try:
            started = self.manager is not None
            for b in (self.install_button, self.reload_button):
                b.setEnabled(started)
            keep = self.selected()
            keep = (keep.plugin_id, keep.folder) if keep else None
            self._filling = True
            self.plugin_list.clear()
            self._rows = list(self.manager.plugins) if started else []
            row_h = self.plugin_list.fontMetrics().height() + 14
            select = 0
            for r, info in enumerate(self._rows):
                status = self.manager.status(info)
                text = info.name + ("  ⚠" if status == "error" else "")
                item = QListWidgetItem(text)
                item.setSizeHint(QSize(0, row_h))
                item.setToolTip(tr(STATUS_TEXT.get(status, status)))
                if not self._is_on(info):
                    item.setForeground(QColor(theme.c('text_gray')))
                self.plugin_list.addItem(item)
                if keep == (info.plugin_id, info.folder):
                    select = r
            self._filling = False
            if self._rows:
                self.plugin_list.setCurrentRow(select)
            self.empty_label.setText(tr("No plugins found") if started else
                                     tr("Plugins start shortly after the GUI opens"))
            self._show_selected()
        except RuntimeError:          # the window is being deleted
            log.debug("plugins window refresh after close", exc_info=True)
        finally:
            self._filling = False

    def _show_selected(self):
        if self._filling:
            return
        info = self.selected()
        if info is None:
            self.pages.setCurrentIndex(0)
            return
        self.pages.setCurrentIndex(1)
        from src.gui.components.plugin_menus import PERMISSION_TEXT
        m = info.manifest or {}
        status = self.manager.status(info)
        self.head.setText(info.name)
        sub = [tr(f"Version {m['version']}")] if m.get("version") else []
        if m.get("author"):
            sub.append(tr(f"By: {m['author']}"))
        sub.append(tr("installed plugin") if info.source == "installed"
                   else tr("built-in plugin"))
        self.sub.setText("  ·  ".join(sub))
        self.description.setText(m.get("description", ""))
        self.description.setVisible(bool(m.get("description")))
        self._filling = True
        self.on_box.setChecked(self._is_on(info))
        self._filling = False
        self.on_box.setEnabled(self._is_active(info))
        self.status.setText(tr(f"Status: {tr(STATUS_TEXT.get(status, status))}"))
        if m.get("permissions"):
            lines = [tr("It may:")] + ["  •  " + tr(PERMISSION_TEXT.get(p, p))
                                       for p in m["permissions"]]
        else:
            lines = [tr("It asks for no access to the settings, the results or runs.")]
        self.permissions.setText("\n".join(lines))
        problem = ""
        if info.problem:
            problem = tr(f"Cannot run: {info.problem}")
        else:
            session = self.manager.host.sessions.get(info.plugin_id)
            if session is not None and session.last_error and session.folder == info.folder:
                problem = tr(f"Last error: {session.last_error}")
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.folder.setText(tr(f"Folder: {info.folder}"))
        self.uninstall_button.setEnabled(info.source == "installed")
        self._fit_page()

    def eventFilter(self, obj, event):
        # the scroll area's viewport changed size (window resized, scroll bar shown):
        # the texts wrap differently, so the page needs another height
        if obj is getattr(self, "_page_viewport", None) and event.type() == QEvent.Resize:
            self._fit_page()
        return super().eventFilter(obj, event)

    def _fit_page(self):
        """Give the page the height its wrapped texts need at the current width, so the
        scroll area scrolls instead of squeezing them - a squeezed word-wrapped QLabel
        loses its first and last lines, and a layout request from inside the scroll area
        never reaches the page by itself."""
        try:
            body, scroll = self._page_body, self._page_scroll
            lay = body.layout()
            width = scroll.viewport().width()
            need = (lay.totalHeightForWidth(width) if lay.hasHeightForWidth()
                    else lay.totalMinimumSize().height())
            if need != body.minimumHeight():
                body.setMinimumHeight(need)
        except RuntimeError:            # the window is closing
            log.debug("_fit_page: window gone")

    # ------------------------------------------------------------ actions

    def _toggle(self, on):
        if self._filling:
            return
        info = self.selected()
        if not self._is_active(info) or on == self._is_on(info):
            return
        self.mw._set_plugin_enabled(info.plugin_id, on)
        self.refresh()

    def _install(self):
        self.mw.install_plugin_from_file(parent=self)
        self.refresh()

    def _reload(self):
        self.mw._reload_plugins()
        self.refresh()

    def _uninstall(self):
        info = self.selected()
        if info is not None and info.source == "installed":
            self.mw.uninstall_plugin(info, parent=self)
            self.refresh()

    def _open_folder(self):
        info = self.selected()
        if info is None:
            return
        from src.gui.utils.open_path import open_path
        open_path(info.folder)

    def done(self, result):
        if self.manager is not None:
            try:
                self.manager.host.status_changed.disconnect(self.refresh)
                self.manager.host.items_changed.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                log.debug("plugins window signals already gone", exc_info=True)
        if getattr(self.mw, "_plugins_window", None) is self:
            self.mw._plugins_window = None
        super().done(result)
