"""
The two small windows of the Plugins window:

- ``InstallPluginDialog`` - says which file a plugin is installed from (one
  ``.cwatm-plugin.zip``) and takes it by *Choose file…* or by drag and drop. It only returns
  the path; the check of the file and the confirmation are the main window's
  (``PluginMenusMixin.install_plugin_from_file``).
- ``PluginInfoDialog`` - a plugin's information, like *About CWatM*: version, author, dates,
  where it came from, what it may do.

A plugin's own texts are always shown as plain text.
"""

import datetime
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout)

from src.gui.plugin_api.installer import PACKAGE_EXT, package_name
from src.gui.utils import theme
from src.gui.utils.gui_log import get_logger
from src.gui.utils.i18n import tr

log = get_logger("plugin_dialogs")


def date_rows(info):
    """``[(label, date)]`` - when the plugin was made and last updated (its plugin.json)."""
    m = info.manifest or {}
    missing = tr("not given")
    return [(tr("Date:"), m.get("created") or missing),
            (tr("Last updated:"), m.get("updated") or missing)]


def _installed_on(info):
    """The day a plugin from a file was installed: its folder is made new by each install."""
    try:
        return datetime.date.fromtimestamp(os.path.getctime(info.folder)).isoformat()
    except (OSError, ValueError, OverflowError):
        log.debug("no install date for %s", info.folder, exc_info=True)
        return tr("not given")


def info_rows(info, manager):
    """Everything the information window lists, as ``[(label, text)]``."""
    from src.gui.components.plugin_menus import PERMISSION_TEXT
    from src.gui.widgets.plugins_window import STATUS_TEXT
    m = info.manifest or {}
    missing = tr("not given")
    rows = [(tr("Version:"), m.get("version") or missing),
            (tr("Author:"), m.get("author") or missing)] + date_rows(info)
    if info.source == "installed":
        rows.append((tr("Installed:"), f"{_installed_on(info)} ({tr('from a plugin file')})"))
    elif manager.is_removed(info):
        rows.append((tr("Installed:"), tr("Not installed")))
    else:
        rows.append((tr("Installed:"), tr("comes with the GUI")))
    status = manager.status(info)
    rows.append((tr("State:"), tr(STATUS_TEXT.get(status, status))))
    if m:
        rows.append((tr("It may:"), "\n".join(tr(PERMISSION_TEXT.get(p, p))
                                              for p in m["permissions"]) or "-"))
        rows.append((tr("Plugin file:"), package_name(m)))
    rows.append((tr("Folder:"), info.folder))
    return rows


class PluginInfoDialog(QDialog):

    def __init__(self, info, manager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Plugin information")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(10)
        head = QLabel(info.name)
        head.setObjectName("prefHead")           # the Plugins window's stylesheet
        head.setTextFormat(Qt.PlainText)
        lay.addWidget(head)
        about = (info.manifest or {}).get("description") or info.problem
        if about:
            text = QLabel(about)
            text.setTextFormat(Qt.PlainText)
            text.setWordWrap(True)
            lay.addWidget(text)
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(6)
        self.values = {}
        for label, value in info_rows(info, manager):
            name = QLabel(label)
            name.setObjectName("prefSub")
            field = QLabel(value)
            field.setTextFormat(Qt.PlainText)
            field.setWordWrap(True)
            field.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow(name, field)
            self.values[label] = value
        lay.addLayout(form)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        # wrapped labels need the height for the real width, or their lines are cut
        width = max(480, self.sizeHint().width())
        self.resize(width, lay.totalHeightForWidth(width))


class InstallPluginDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self.setWindowTitle("Install plugin from file")
        self.setAcceptDrops(True)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(12)
        need = QLabel(f"You need one file: the plugin file, ending in {PACKAGE_EXT}")
        font = need.font()
        font.setBold(True)
        need.setFont(font)
        need.setWordWrap(True)
        lay.addWidget(need)
        hint = QLabel("You get it from the author of the plugin. Do not unpack it. A plain .zip "
                      "with a plugin.json in it works too.")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.drop = QFrame()
        self.drop.setObjectName("pluginDrop")
        drop_lay = QVBoxLayout(self.drop)
        drop_lay.setContentsMargins(16, 24, 16, 24)
        label = QLabel("Drop the plugin file here")
        label.setAlignment(Qt.AlignCenter)
        drop_lay.addWidget(label)
        self.choose = QPushButton("Choose file…")
        self.choose.clicked.connect(self._choose)
        drop_lay.addWidget(self.choose, 0, Qt.AlignCenter)
        lay.addWidget(self.drop)
        ours = QLabel("Plugins that come with the GUI need no file: select them under Available "
                      "in the Plugins window and click Install.")
        ours.setObjectName("prefSub")
        ours.setWordWrap(True)
        lay.addWidget(ours)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        lay.addLayout(row)
        self._mark(False)

    @classmethod
    def ask(cls, parent):
        """The chosen or dropped file's path, "" when cancelled."""
        dialog = cls(parent)
        return dialog.path if dialog.exec() == QDialog.Accepted else ""

    def _mark(self, over):
        colour = theme.c('accent' if over else 'border')
        self.drop.setStyleSheet(f"QFrame#pluginDrop {{ border: 2px dashed {colour}; "
                                "border-radius: 8px; }")

    def _take(self, path):
        self.path = path
        self.accept()

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Install plugin from file", "",
            f"CWatM plugin (*{PACKAGE_EXT} *.zip);;All files (*)")
        if path:
            self._take(path)

    @staticmethod
    def _dropped(event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        return urls[0].toLocalFile() if len(urls) == 1 else ""

    def dragEnterEvent(self, event):
        if self._dropped(event):
            self._mark(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._mark(False)

    def dropEvent(self, event):
        self._mark(False)
        path = self._dropped(event)
        if path:
            event.acceptProposedAction()
            self._take(path)
