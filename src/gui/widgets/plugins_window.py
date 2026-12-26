"""
Configure ▸ Plugins… - ``PluginsWindow`` (plan_plugins.md, step 7), laid out like the
Preferences window: the plugins in a list on the left, the selected plugin's page on the
right (what it is, on/off, what it may do, its last error, *Uninstall* / *Install*,
*Save as plugin file…*, *Open folder*), and the general actions below (*Install from file…*,
*Open plugin folder*, *Reload plugins*). The list has two groups: **Installed**, and
**Available** - the plugins that come with the GUI and were uninstalled (one click installs
them again, no file). The ⓘ at the end of a row opens the plugin's information
(``plugin_dialogs.PluginInfoDialog``).

Non-modal; a change applies at once. The work itself (manager calls, the confirmations) is
the main window's (``plugin_menus.PluginMenusMixin``). Built fresh on every open (the theme
rule) and refreshed when a plugin starts, stops or changes its items; opened before the
plugins have started it says so and fills itself when they do (``attach``).
"""

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QStackedWidget,
                               QStyledItemDelegate, QToolTip, QVBoxLayout, QWidget)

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
    "removed": "Not installed",
}
INFO_WIDTH = 26                      # px of a row's ⓘ


class _InfoDelegate(QStyledItemDelegate):
    """Draws an ⓘ at the right end of every plugin row; a click on it calls `on_info`."""

    def __init__(self, parent, on_info):
        super().__init__(parent)
        self.on_info = on_info

    def _rect(self, option):
        r = option.rect
        return QRect(r.right() - INFO_WIDTH, r.top(), INFO_WIDTH, r.height())

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.data(Qt.UserRole) is not None:       # a long name ends before the ⓘ
            option.text = option.fontMetrics.elidedText(
                option.text, Qt.ElideRight, option.rect.width() - INFO_WIDTH - 14)

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if index.data(Qt.UserRole) is None:
            return
        from PySide6.QtWidgets import QStyle
        painter.save()                    # drawn, not the character: Inter has no U+24D8
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(theme.c(
            'menu_sel_text' if option.state & QStyle.State_Selected else 'accent')), 1.2))
        circle = QRect(0, 0, 14, 14)
        circle.moveCenter(self._rect(option).center())
        painter.drawEllipse(circle)
        font = painter.font()
        font.setBold(True)
        font.setPointSizeF(7.5)
        painter.setFont(font)
        painter.drawText(circle.adjusted(0, 0, 1, 1), Qt.AlignCenter, "i")
        painter.restore()

    def editorEvent(self, event, model, option, index):
        if index.data(Qt.UserRole) is not None and \
                event.type() == QEvent.MouseButtonRelease and \
                event.button() == Qt.LeftButton and \
                self._rect(option).contains(event.position().toPoint()):
            self.on_info(index.data(Qt.UserRole))
            return True
        return super().editorEvent(event, model, option, index)

    def helpEvent(self, event, view, option, index):
        if index.data(Qt.UserRole) is not None and self._rect(option).contains(event.pos()):
            QToolTip.showText(event.globalPos(), tr("Information about this plugin"), view)
            return True
        return super().helpEvent(event, view, option, index)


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
        self.resize(*scaled_default_size(self, 860, 600))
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
        self.plugin_list.setFixedWidth(230)
        self.plugin_list.setSpacing(2)
        self.plugin_list.currentRowChanged.connect(lambda _row: self._show_selected())
        self.plugin_list.setItemDelegate(_InfoDelegate(
            self.plugin_list, lambda row: self._show_info(self._rows[row])))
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
        self.install_button.setToolTip("Install a plugin from its plugin file (.cwatm-plugin.zip)")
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
        self.dates = _WrapLabel()
        self.dates.setObjectName("prefSub")
        self.dates.setTextFormat(Qt.PlainText)
        lay.addWidget(self.dates)
        self.description = _WrapLabel()
        self.description.setTextFormat(Qt.PlainText)
        self.description.setWordWrap(True)
        lay.addWidget(self.description)
        lay.addSpacing(4)
        self.on_box = QCheckBox("Turned on")
        self.on_box.setToolTip("The plugin runs and adds its entries to the GUI")
        self.on_box.toggled.connect(self._toggle)
        lay.addWidget(self.on_box)
        self.on_hint = _WrapLabel("Turned off, a plugin stays installed but does not run.")
        self.on_hint.setObjectName("prefSub")
        lay.addWidget(self.on_hint)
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
        buttons.setSpacing(8)
        self.uninstall_button = QPushButton("Uninstall")
        self.uninstall_button.setToolTip("Remove this plugin from the GUI")
        self.uninstall_button.clicked.connect(self._uninstall)
        self.restore_button = QPushButton("Install")
        self.restore_button.setToolTip("Install this plugin again - no file is needed")
        self.restore_button.clicked.connect(self._restore)
        self.info_button = QPushButton("Info…")
        self.info_button.setToolTip("Information about this plugin")
        self.info_button.clicked.connect(lambda: self._show_info(self.selected()))
        self.save_button = QPushButton("Save as plugin file…")
        self.save_button.setToolTip("Save this plugin as the one file others need to install it")
        self.save_button.clicked.connect(self._save_file)
        self.folder_button = QPushButton("Open folder")
        self.folder_button.setToolTip("Open the selected plugin's folder")
        self.folder_button.clicked.connect(self._open_folder)
        buttons.addWidget(self.uninstall_button)
        buttons.addWidget(self.restore_button)
        buttons.addWidget(self.info_button)
        buttons.addWidget(self.save_button)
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
        item = self.plugin_list.currentItem()
        row = item.data(Qt.UserRole) if item is not None else None
        return self._rows[row] if row is not None and row < len(self._rows) else None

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
            self._rows = []
            select = None
            if started:
                here, gone = [], []
                for p in self.manager.plugins:
                    (gone if self.manager.is_removed(p) else here).append(p)
                for title, group in (("Installed", here), ("Available", gone)):
                    if group:
                        self._add_header(title)
                    for info in group:
                        item = self._add_row(info)
                        if select is None or keep == (info.plugin_id, info.folder):
                            select = item
            self._filling = False
            if select is not None:
                self.plugin_list.setCurrentItem(select)
            self.empty_label.setText(tr("No plugins found") if started else
                                     tr("Plugins start shortly after the GUI opens"))
            self._show_selected()
        except RuntimeError:          # the window is being deleted
            log.debug("plugins window refresh after close", exc_info=True)
        finally:
            self._filling = False

    def _row_height(self):
        return self.plugin_list.fontMetrics().height() + 14

    def _add_header(self, title):
        """A group title: no selection, no ⓘ."""
        item = QListWidgetItem(tr(title))
        item.setFlags(Qt.NoItemFlags)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        item.setForeground(QColor(theme.c('accent')))
        item.setSizeHint(QSize(0, self._row_height()))
        self.plugin_list.addItem(item)

    def _add_row(self, info):
        status = self.manager.status(info)
        item = QListWidgetItem(info.name + ("  ⚠" if status == "error" else ""))
        item.setData(Qt.UserRole, len(self._rows))
        item.setSizeHint(QSize(0, self._row_height()))
        item.setToolTip(f"{info.name} - {tr(STATUS_TEXT.get(status, status))}")
        if not self._is_on(info):
            item.setForeground(QColor(theme.c('text_gray')))
        self._rows.append(info)
        self.plugin_list.addItem(item)
        return item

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
        from src.gui.widgets.plugin_dialogs import date_rows
        self.dates.setText("  ·  ".join(f"{label} {value}" for label, value in date_rows(info)))
        removed = self.manager.is_removed(info)
        self.description.setText(m.get("description", ""))
        self.description.setVisible(bool(m.get("description")))
        self._filling = True
        self.on_box.setChecked(self._is_on(info))
        self._filling = False
        self.on_box.setEnabled(self._is_active(info) and not removed)
        self.on_box.setVisible(not removed)
        self.on_hint.setVisible(not removed)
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
        self.uninstall_button.setVisible(not removed)
        self.restore_button.setVisible(removed)
        self.save_button.setEnabled(bool(info.manifest))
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
        if info is not None and self.mw.uninstall_plugin(info, parent=self):
            self.refresh()

    def _restore(self):
        info = self.selected()
        if info is not None:
            self.mw.restore_plugin(info)
            self.refresh()

    def _save_file(self):
        info = self.selected()
        if info is not None:
            self.mw.save_plugin_file(info, parent=self)

    def _show_info(self, info):
        if info is not None:
            from src.gui.widgets.plugin_dialogs import PluginInfoDialog
            PluginInfoDialog(info, self.manager, self).exec()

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
