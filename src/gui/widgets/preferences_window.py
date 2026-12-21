"""
Preferences window for the CWatM GUI.

Opened from **Configure ▸ Preferences…** (Ctrl+,) or the **⋮** button in the
right corner of the menu bar. Every GUI setting that used to be an item in the
Configure menu lives here, grouped into the same five categories: a category
list on the left, one page of controls on the right, OK / Cancel / Apply below.

Edits are **buffered** - nothing takes effect until *Apply* or *OK*; *Cancel*
discards whatever has not been applied yet. Applying always goes through the
main window's own handlers (``_on_*_toggled``, ``_set_theme_mode``,
``set_experience_level``, ``run_ledger.set_*``), so this window is a second
*face* on the existing behaviour and never a second implementation of it - the
persisted QSettings keys and the live effects are unchanged.

Built fresh on every open, so it picks up the active colour theme (the usual
rule for the secondary windows).
"""

import os

from PySide6.QtWidgets import (QDialog, QWidget, QFrame, QVBoxLayout, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QStackedWidget,
                               QCheckBox, QComboBox, QFontComboBox, QSpinBox,
                               QLineEdit, QPushButton, QDialogButtonBox, QFileDialog,
                               QSizePolicy, QMessageBox)
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QFont, QIcon

from src.gui.utils import theme, display_format, run_ledger, i18n, typography
from src.gui.utils.gui_log import get_logger
from src.gui.utils.window_geometry import scaled_default_size

log = get_logger("preferences")

# Category pages, in list order.
CATEGORIES = ["Output", "Startup & Model", "Display", "Editor & Dates", "Run History",
              "Account", "CWatM Academy", "Claude"]

# Points for each finished Academy level - the server's game_config
# 'points_per_academy_level' (migration ..._academy_progress.sql) decides.
ACADEMY_POINTS = 5

# Default OpenStreetMap basemap for Show Basin - the EPSG:4326 WMS layers of
# basin_viewer2 (kept in sync with its _B2_PROVIDERS).
_ANIMAL_PREVIEW = 64   # px, the bigger picture of the selected animal (Display page)

BASEMAPS = [("Terrain dark", "SRTM30-Colored-Hillshade:dark"),
            ("OSM", "OSM-WMS"), ("Topographic", "TOPO-OSM-WMS"),
            ("Terrain", "SRTM30-Colored-Hillshade"), ("Dark", "Dark")]


def _saved_basemap(settings):
    """The persisted default basemap, migrating an old (XYZ) key to OSM-WMS."""
    saved = settings.value("basin/default_basemap", theme.default_basemap())
    return saved if saved in {k for _l, k in BASEMAPS} else theme.default_basemap()


class PreferencesWindow(QDialog):
    """The categorised Preferences dialog (see the module docstring)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.mw = parent                      # the CWatMMainWindow
        self.setWindowTitle("Preferences")
        self.setModal(True)
        self.resize(*scaled_default_size(self, 780, 540))

        self._build_ui()
        self._applied = self._read_state()    # what the app currently has
        self._to_widgets(self._applied)
        self._apply_style()

    # ------------------------------------------------------------------ layout

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 12)
        outer.setSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(12)
        outer.addLayout(body, 1)

        # Left: the category list. The row height comes from an explicit size hint,
        # NOT from QSS `::item { padding }` - Fusion (the style Dark/Mikhail switch
        # to) does not fold that padding into the item's size hint, so the rows
        # overlapped in those modes. Derived from the font so it follows the DPI.
        self.cat_list = QListWidget()
        self.cat_list.setObjectName("prefCats")
        self.cat_list.setFixedWidth(180)
        self.cat_list.setSpacing(2)
        row_h = self.cat_list.fontMetrics().height() + 14
        for name in CATEGORIES:
            item = QListWidgetItem(i18n.tr(name))
            item.setData(Qt.UserRole, name)
            item.setSizeHint(QSize(0, row_h))
            self.cat_list.addItem(item)
        body.addWidget(self.cat_list)

        # Right: one stacked page per category, inside a framed panel
        panel = QFrame()
        panel.setObjectName("prefPanel")
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        panel_lay.addWidget(self.pages)
        body.addWidget(panel, 1)

        self.pages.addWidget(self._page_output())
        self.pages.addWidget(self._page_startup())
        self.pages.addWidget(self._page_display())
        self.pages.addWidget(self._page_editor())
        self.pages.addWidget(self._page_history())
        self.pages.addWidget(self._page_account())
        self.pages.addWidget(self._page_academy())
        self.pages.addWidget(self._page_claude())

        self.cat_list.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.cat_list.setCurrentRow(0)

        # Bottom: OK / Cancel / Apply
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Apply)
        self.buttons.accepted.connect(self._on_ok)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Apply).clicked.connect(self._apply)
        outer.addWidget(self.buttons)

    # --------------------------------------------------------- page helpers

    def _page(self, title, subtitle=""):
        """An empty page with its heading; returns (widget, content layout)."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(9)
        head = QLabel(title)
        head.setObjectName("prefHead")
        lay.addWidget(head)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("prefSub")
            sub.setWordWrap(True)
            lay.addWidget(sub)
        lay.addSpacing(4)
        return page, lay

    def _check(self, layout, text, tip=""):
        box = QCheckBox(text)
        if tip:
            box.setToolTip(tip)
        layout.addWidget(box)
        return box

    def _row(self, layout, label, widget, tip=""):
        """A 'Label:  [widget]' row with the labels of a page lined up."""
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setMinimumWidth(200)
        if tip:
            lbl.setToolTip(tip)
            widget.setToolTip(tip)
        row.addWidget(lbl)
        row.addWidget(widget)
        row.addStretch(1)
        layout.addLayout(row)
        return widget

    def _path_row(self, layout, label, on_browse, tip="", placeholder=""):
        """A 'Label: [line edit] [Browse…]' row; on_browse returns a path or ''."""
        row = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setMinimumWidth(200)
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        btn = QPushButton("Browse…")
        # wide enough for the translated word too (the text is swapped at paint time)
        btn.setMinimumWidth(max(90, btn.fontMetrics().horizontalAdvance(i18n.tr("Browse…")) + 32))
        if tip:
            lbl.setToolTip(tip)
            edit.setToolTip(tip)

        def _browse():
            picked = on_browse(edit.text())
            if picked:
                edit.setText(picked)

        btn.clicked.connect(_browse)
        row.addWidget(lbl)
        row.addWidget(edit, 1)
        row.addWidget(btn)
        layout.addLayout(row)
        return edit

    # ---------------------------------------------------------------- pages

    def _page_output(self):
        page, lay = self._page(
            "Output",
            "Where the content of the CWatM output box is written to, and whether "
            "it is written at all.")
        self.ed_output_file = self._path_row(
            lay, "Output box file:", self._browse_output_file,
            tip="Custom file the output box is appended to. Leave empty to use "
                "the default <PathOut>/cwatm_out.txt.",
            placeholder=self._default_output_file_hint())
        self.cb_write_output = self._check(
            lay, "Write output box to that file",
            "Writes input to output box to disk, but can slow down a run")
        lay.addStretch(1)
        return page

    def _page_startup(self):
        page, lay = self._page(
            "Startup & Model",
            "What happens when the GUI starts.")
        self.cb_load_previous = self._check(
            lay, "Load previous settings at start",
            "When ticked, the last settings file you had open is loaded again "
            "automatically the next time CWatM GUI starts.")
        lay.addStretch(1)
        return page

    def _page_display(self):
        page, lay = self._page(
            "Display",
            "Colours, the banner, the settings-file font, and the defaults the map "
            "and number displays open with.")
        self.cmb_language = QComboBox()
        for label, code in i18n.LANGUAGES:
            self.cmb_language.addItem(label, code)
        self._row(lay, "Language:", self.cmb_language,
                  "Language of the menus, buttons and tooltips - applied at once and "
                  "remembered for the next start")
        self.cmb_theme = QComboBox()
        for label, key in theme.THEME_CHOICES:
            self.cmb_theme.addItem(i18n.tr(label), key)
        self._row(lay, "Mode:", self.cmb_theme,
                  "Colour mode of the whole GUI")
        self.cb_show_header = self._check(
            lay, "Show Header", "Shows the headline of the CWatM GUI")

        # Settings-editor font. The family list is filtered to the monospaced
        # fonts (a settings file is read in columns, and the line-number gutter
        # assumes fixed-width digits); the family the editor currently renders
        # with is inserted if the filter does not offer it.
        self.cmb_font = QFontComboBox()
        self.cmb_font.setFontFilters(QFontComboBox.MonospacedFonts)
        self.cmb_font.setMinimumWidth(220)
        self._row(lay, "Font of settingsfile:", self.cmb_font,
                  "Font the settings file is displayed with (monospaced fonts)")

        self.sp_font_size = QSpinBox()
        self.sp_font_size.setRange(6, 32)
        self.sp_font_size.setSuffix(" px")
        self._row(lay, "Font size of settingsfile:", self.sp_font_size,
                  "Size the settings file is displayed with - the same setting as "
                  "the Font+ / Font- buttons above the settings file")

        self.sp_decimals = QSpinBox()
        self.sp_decimals.setRange(0, 12)
        self._row(lay, "Show decimals:", self.sp_decimals,
                  "Number of decimals shown throughout all displays (default 3)")

        self.sp_transparency = QSpinBox()
        self.sp_transparency.setRange(0, 100)
        self.sp_transparency.setSuffix(" %")
        self._row(lay, "Initial map transparency:", self.sp_transparency,
                  "Initial map transparency used by NetCDF and Show Basin.\n"
                  "0 = OSM hidden (only the data); 100 = OSM fully visible "
                  "(data 50% on top)")

        self.cmb_basemap = QComboBox()
        for label, key in BASEMAPS:
            self.cmb_basemap.addItem(i18n.tr(label), key)
        self._row(lay, "Default openstreet map:", self.cmb_basemap,
                  "Basemap Show Basin opens with")

        from src.gui.widgets import discharge_sparkline as ds
        self.cmb_animal = QComboBox()
        self.cmb_animal.setIconSize(QSize(32, 32))    # the list shows the pictures big
        # a bigger picture of the selected animal, right of the box
        self.lbl_animal_preview = QLabel()
        self.lbl_animal_preview.setFixedSize(_ANIMAL_PREVIEW, _ANIMAL_PREVIEW)
        self.lbl_animal_preview.setAlignment(Qt.AlignCenter)
        self.cmb_animal.currentIndexChanged.connect(self._show_animal_preview)
        self._fill_animal_box(getattr(self.mw, "cheat_animals", lambda: False)())
        animal_box = QWidget()
        animal_lay = QHBoxLayout(animal_box)
        animal_lay.setContentsMargins(0, 0, 0, 0)
        animal_lay.addWidget(self.cmb_animal)
        animal_lay.addWidget(self.lbl_animal_preview)
        self._row(lay, "Select animal:", animal_box,
                  "Animal shown on the live discharge plot - the animals you bought "
                  "in the Shop (all of them with the animal Cheat on the Account page)")
        self.cb_preview_map = self._check(
            lay, "Map background of the small map",
            "Show the background map chosen under Default openstreet map (OSM, Topographic, "
            "Terrain or Dark) behind the small map in the main window, like Show Basin. It is "
            "loaded from the map server ows.terrestris.de and tells that server roughly where "
            "the basin is. Off by default")
        self.cb_tooltip_reverse = self._check(
            lay, "Tooltip reverse",
            "Show tooltips with the text and background colours swapped "
            "(light on dark instead of dark on light)")
        lay.addStretch(1)
        return page

    def _page_editor(self):
        page, lay = self._page(
            "Editor & Dates",
            "How much of the settings file is shown, and how the dates are picked.")
        from src.gui.components.main_window import _EXPERIENCE_LEVELS
        self.cmb_level = QComboBox()
        for lvl in _EXPERIENCE_LEVELS:
            self.cmb_level.addItem(i18n.tr(lvl), lvl)
        self._row(lay, "Skill of user:", self.cmb_level,
                  "The skill of the user determines how much of the settingsfile "
                  "is presented")
        # enabled when a level beyond Beginner is owned - or the Cheat tick on the
        # Account page is ticked (followed live, see _sync_level_box)
        self._level_box_tip = self.cmb_level.toolTip()
        self.cb_web_picker = self._check(
            lay, "Web-style date picker",
            "Pick the Start/Spin/End dates with a modern frameless calendar popup "
            "(📅 button); untick to go back to the classic drop-down calendar")
        self.cb_timeline = self._check(
            lay, "Date timeline",
            "Show a draggable Start/Spin/End timeline below the date fields "
            "(the band behind it is the meteo-forcing coverage)")
        self.cb_bookmark_change = self._check(
            lay, "Bookmark Change",
            "Automatically set a bookmark on a line when it is changed (skips a "
            "line if a bookmark is already 1 or 2 lines above/below)")
        self.cb_use_tabs = self._check(
            lay, "Use Tabs",
            "Show the tab bar above the settings file, so several settings files "
            "can be open at once (right-click a tab for Delete Tab / Copy Tab / "
            "Run CWatM).\nShown in the Expert skill level only; open tabs keep "
            "their content while the bar is hidden.")
        # Resolution of Save PNG in the Analyse windows
        self.sp_png_dpi = QSpinBox()
        self.sp_png_dpi.setRange(display_format.PNG_DPI_MIN, display_format.PNG_DPI_MAX)
        self.sp_png_dpi.setSingleStep(50)
        self.sp_png_dpi.setSuffix(" dpi")
        self._row(lay, "PNG dpi:", self.sp_png_dpi,
                  "Resolution of an image saved with Save PNG (Timeseries, NetCDF, "
                  "Watercycle, Flow Diagram, ...). Default 150; e.g. 300 gives a "
                  "sharper image with twice as many pixels in each direction")
        lay.addStretch(1)
        return page

    def _page_history(self):
        page, lay = self._page(
            "Run History",
            "Where the Journal of Runs (the log of past runs) is stored and how long "
            "it is kept.")
        self.ed_history_folder = self._path_row(
            lay, "Run history folder:", self._browse_history_folder,
            tip="Folder where the Journal of Runs (log of past runs) is stored")
        self.sp_retention = QSpinBox()
        self.sp_retention.setRange(0, 100000)
        self.sp_retention.setSuffix(" " + i18n.tr("days"))
        self.sp_retention.setSpecialValueText(i18n.tr("keep forever"))
        self._row(lay, "Run history retention:", self.sp_retention,
                  "How many days of runs to keep in the Journal of Runs (0 = keep forever)")
        lay.addStretch(1)
        return page

    def _page_account(self):
        page, lay = self._page(
            "Account",
            "The optional CWatM account: logged in, full CWatM runs earn points and "
            "river badges. Log in, log out and edit your profile with the account "
            "button in the menu bar (left of ⋮).")
        status = getattr(self.mw, "account_status", lambda: None)()
        if status:
            name = (status.get("profile") or {}).get("username", "")
            from src.gui.utils import account_shop
            text = f"Logged in as {name} - {account_shop.balance(status)} point(s)."
        else:
            text = "Not logged in."
        state = QLabel(text)
        state.setObjectName("prefSub")
        lay.addWidget(state)
        self.cb_account_remember = self._check(
            lay, "Stay logged in on this computer",
            "Log in automatically when CWatM GUI starts. The login is kept in the "
            "Windows Credential Manager, never in a settings file. Untick to forget "
            "it now.")
        self.cb_account_count_runs = self._check(
            lay, "Count my full CWatM runs (earn points)",
            "While you are logged in, every successful full run (main run, Windowed "
            "Run, Batch scenario) is reported to your CWatM account: 1 point and 1 "
            "droplet per distinct model setup (the same settings run again earn no "
            "more), and badges as the points add up. Only a one-way fingerprint of "
            "the settings and the number of timesteps (checked, not stored) are "
            "sent; the service keeps the fingerprint and the day - no paths, no "
            "settings.")
        self.cb_account_leaderboard = self._check(
            lay, "Show me on the leaderboard (name, country and points only)",
            "Other CWatM GUI users who open Info ▸ Leaderboard see your name, country, "
            "points and highest badge. The same setting as in your account window (the "
            "account button on the right of the menu bar); the name is set there - "
            "without one your Accelerator name is used. Saved in your account, so it can "
            "be changed while you are logged in.")
        self.cb_account_leaderboard.setEnabled(status is not None)
        self.cb_account_locations = self._check(
            lay, "Record the location of my runs anonymously (first gauge, ~50 km)",
            "For every run that earns a badge point, the location of its first gauge "
            "(rounded to a 0.5 degree cell, about 50 km) is counted anonymously - stored "
            "without your name or account or a date, only as 'one more run in this area'. "
            "Saved in your account, so it can be changed while you are logged in.")
        self.cb_account_locations.setEnabled(status is not None)
        # Session only (shop.md decision 10): never saved, off at every start. Works
        # logged out too - the gamification must never stop a serious user.
        self.cb_cheat = self._check(
            lay, "Cheat - and get the Expert level without buying it",
            "Lets you switch freely between Beginner, Advanced and Expert without "
            "buying the levels in the Shop - for this session only: it is off again "
            "the next time CWatM GUI starts. Works without a login.")
        self.cb_cheat.toggled.connect(self._sync_level_box)
        # Same rule for the sparkline animals (session only as well)
        self.cb_cheat_animals = self._check(
            lay, "Cheat - you can use all animals",
            "Lets you select every animal for the live discharge plot without "
            "buying it in the Shop - for this session only: it is off again the "
            "next time CWatM GUI starts. Works without a login.")
        self.cb_cheat_animals.toggled.connect(self._on_cheat_animals_ticked)
        # Not shown: animals are bought in the Shop. The control stays (unticked, it
        # applies nothing), so showing it again is this one line.
        self.cb_cheat_animals.setVisible(False)
        # an action, not a setting: acts at once (after a question), not on Apply
        self.btn_reset_reward = QPushButton("Reset MODFLOW reward (the mole)")
        self.btn_reset_reward.setAutoDefault(False)
        self.btn_reset_reward.clicked.connect(self._reset_modflow_reward)
        self._row(lay, "", self.btn_reset_reward,
                  "Takes the mole back, so the next successful run with coupled "
                  "MODFLOW earns it again - with its reward message. No points "
                  "change.")
        self.btn_reset_reward.setVisible(hasattr(self.mw, "reset_modflow_reward"))
        # an action too: sends the Journal's full runs to the account again
        self.btn_resend_runs = QPushButton("Re-send my runs from the Journal")
        self.btn_resend_runs.setAutoDefault(False)
        self.btn_resend_runs.clicked.connect(self._resend_journal_runs)
        self._row(lay, "", self.btn_resend_runs,
                  "Sends the full runs of your Journal of Runs to your CWatM account again "
                  "- for points that were lost, for example when the points service was "
                  "restarted. The service counts each model setup only once and a limited "
                  "number of runs a day, so nothing is counted twice; press again tomorrow "
                  "if the daily limit stopped some.")
        self.btn_resend_runs.setVisible(hasattr(self.mw, "resend_journal_runs"))
        lay.addStretch(1)
        return page

    def _resend_journal_runs(self):
        text = self.mw.resend_journal_runs()
        try:
            self.mw.status_bar.showMessage(text, 8000)
        except Exception:
            log.debug("_resend_journal_runs: no status bar", exc_info=True)

    def _reset_modflow_reward(self):
        if QMessageBox.question(
                self, "Reset MODFLOW reward",
                "Take the mole back, so that your next successful run with coupled "
                "MODFLOW earns it again?\n\nNo points change.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        text = self.mw.reset_modflow_reward()
        try:
            self.mw.status_bar.showMessage(text, 8000)
        except Exception:
            log.debug("_reset_modflow_reward: no status bar", exc_info=True)

    def _fill_animal_box(self, cheat):
        """(Re)fill Select animal: the owned animals, or all of them with the Cheat
        (as dialled in, so the box follows the tick before Apply). Images from
        assets/ani or emoji, as discharge_sparkline.USE_IMAGE_ANIMALS says."""
        from src.gui.widgets import discharge_sparkline as ds
        use_images = ds.USE_IMAGE_ANIMALS
        names = ds.animal_names(use_images)
        if cheat:
            usable = names
        else:
            # same rule as AccountMixin.owned_animals, without its Cheat
            items = getattr(self.mw, "owned_items", lambda: None)()
            from src.gui.utils import account_shop
            usable = [n for n in names if items is None
                      or account_shop.ANIMAL_CODES.get(ds.shop_name(n)) in items]
        current = self.cmb_animal.currentData()
        self._animal_box_images = use_images     # what the preview has to draw
        self.cmb_animal.clear()
        emoji = dict(ds.ANIMALS)
        for name in names:
            if name not in usable:
                continue
            if use_images:
                pm = ds.animal_pixmap(name)
                if pm is not None:
                    self.cmb_animal.addItem(QIcon(pm), name, name)
                else:
                    self.cmb_animal.addItem(name, name)
            else:
                self.cmb_animal.addItem(f"{emoji.get(name, '')}  {name}", name)
        self.cmb_animal.setEnabled(bool(usable))
        if not usable:
            self.cmb_animal.addItem(i18n.tr("None – buy one in the Shop"), None)
        elif current is not None:
            self._select_data(self.cmb_animal, current)
        self._show_animal_preview()

    def _show_animal_preview(self, *_):
        """The selected animal, big: the image (smoothly scaled) or the emoji."""
        from src.gui.widgets import discharge_sparkline as ds
        label = self.lbl_animal_preview
        label.clear()
        name = self.cmb_animal.currentData()
        if name is None:
            return
        pm = (ds.animal_pixmap(name)
              if getattr(self, "_animal_box_images", False) else None)
        if pm is not None:
            label.setPixmap(pm.scaled(_ANIMAL_PREVIEW, _ANIMAL_PREVIEW,
                                      Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            font = QFont()
            font.setPixelSize(int(_ANIMAL_PREVIEW * 0.8))
            label.setFont(font)
            label.setText(dict(ds.ANIMALS).get(name, ""))

    def _on_cheat_animals_ticked(self, checked):
        self._fill_animal_box(checked)

    def _sync_level_box(self, *_):
        """Skill of user is usable when a level beyond Beginner is owned, or the
        Cheat tick is ticked (even before Apply)."""
        allowed = getattr(self.mw, "level_allowed", lambda _lvl: True)
        usable = (self.cb_cheat.isChecked() or allowed("Advanced")
                  or allowed("Expert"))
        self.cmb_level.setEnabled(usable)
        self.cmb_level.setToolTip(
            self._level_box_tip if usable else
            "Advanced and Expert are bought in the Shop with the points of your CWatM "
            "account - or tick 'Cheat' in Preferences ▸ Account")

    def _page_academy(self):
        page, lay = self._page(
            "CWatM Academy",
            "The guided, ten-level introduction to the CWatM GUI. Logged in, every "
            f"finished level earns {ACADEMY_POINTS} points.")
        self.cb_academy = self._check(
            lay, "Enable CWatM Academy",
            "A guided, ten-level introduction to the CWatM GUI, styled like "
            "Mikhail mode. Turning this on opens CWatM Academy now and each "
            "time the GUI starts, until you finish or turn it off.")
        self.cb_academy_link = self._check(
            lay, "Link CWatM Academy to your login",
            "Links the progression of the Academy to your login")
        lay.addStretch(1)
        return page

    def _page_claude(self):
        page, lay = self._page(
            "Claude",
            "Let Claude (Claude Desktop or Claude Code) work with the CWatM GUI: read "
            "and edit the settings, save, run CWatM and open the result windows. It "
            "connects only from this computer and this user account.")
        self.cb_claude = self._check(
            lay, "Allow Claude to control the CWatM GUI",
            "Starts a local connection (no network port) that the CWatM MCP server "
            "uses. Off by default.")
        self.cb_claude_autostart = self._check(
            lay, "Start the CWatM GUI when Claude needs it",
            "When the GUI is not running, Claude starts it. Unticked, Claude is told "
            "that the GUI is not running.")
        self.cb_claude.toggled.connect(self.cb_claude_autostart.setEnabled)
        lay.addSpacing(6)
        row = QHBoxLayout()
        btn_desktop = QPushButton("Add to Claude Desktop")
        btn_desktop.setToolTip("Adds the CWatM MCP server to Claude Desktop's "
                               "configuration. Restart Claude Desktop afterwards.")
        btn_desktop.clicked.connect(self._add_to_claude_desktop)
        btn_code = QPushButton("Add to Claude Code")
        btn_code.setToolTip("Registers the CWatM MCP server with Claude Code for all "
                            "projects (claude mcp add).")
        btn_code.clicked.connect(self._add_to_claude_code)
        btn_copy = QPushButton("Copy configuration")
        btn_copy.setToolTip("Copies the configuration to the clipboard, to add it by "
                            "hand.")
        btn_copy.clicked.connect(self._copy_claude_config)
        for btn in (btn_desktop, btn_code, btn_copy):
            row.addWidget(btn)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)
        return page

    def _add_to_claude_desktop(self):
        written, errors = self.mw.add_to_claude_desktop()
        if written and not errors:
            QMessageBox.information(
                self, "Claude",
                i18n.tr("Added to Claude Desktop. Restart Claude Desktop to use it.")
                + "\n\n" + "\n".join(written))
        else:
            QMessageBox.warning(self, "Claude", (errors or "") + (
                "\n\n" + "\n".join(written) if written else ""))
        if written and not self.cb_claude.isChecked():
            self.cb_claude.setChecked(True)

    def _add_to_claude_code(self):
        ok, message = self.mw.add_to_claude_code()
        if ok:
            QMessageBox.information(self, "Claude",
                                    i18n.tr("Added to Claude Code.") + "\n\n" + message)
            if not self.cb_claude.isChecked():
                self.cb_claude.setChecked(True)
            return
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(message.split("\n\n", 1)[0])
        QMessageBox.warning(
            self, "Claude",
            i18n.tr("The claude command was not found or failed. The command to run "
                    "in a terminal is on the clipboard:") + "\n\n" + message)

    def _copy_claude_config(self):
        from PySide6.QtWidgets import QApplication
        from src.gui.utils import control_tools as ct
        command = ct.bridge_command()
        text = (ct.desktop_config_snippet(command) + "\n\n"
                + ct.claude_code_command_line(command))
        QApplication.clipboard().setText(text)
        QMessageBox.information(self, "Claude",
                                i18n.tr("Copied to the clipboard:") + "\n\n" + text)

    # -------------------------------------------------------------- browsing

    def _default_output_file_hint(self):
        try:
            return self.mw._default_output_file()
        except Exception:
            return "cwatm_out.txt"

    def _browse_output_file(self, current):
        path, _ = QFileDialog.getSaveFileName(
            self, "Set output box file", current or self._default_output_file_hint(),
            "Text files (*.txt);;All files (*)")
        return path

    def _browse_history_folder(self, current):
        return QFileDialog.getExistingDirectory(
            self, "Choose the run-history folder", current or run_ledger.history_dir())

    # ----------------------------------------------------------- state <-> UI

    @staticmethod
    def _shown_animal(mw, s):
        """The animal the sparkline shows now: an owned one (main window's
        effective_animal), None when none is bought. Without the main-window helper
        the persisted one, a no longer offered name (the removed 'Random') as Fish."""
        effective = getattr(mw, "effective_animal", None)
        if effective is not None:
            return effective()
        from src.gui.widgets.discharge_sparkline import animal_names, default_animal
        name = s.value("display/animal", default_animal())
        return name if name in animal_names() else default_animal()

    def _read_state(self):
        """The settings as they currently are in the running app."""
        mw = self.mw
        s = mw._settings
        return {
            "output_file": mw._output_file_override or "",
            "write_output": bool(mw.write_output_action.isChecked()),
            "load_previous": s.value("startup/load_previous", False, type=bool),
            "academy_enabled": s.value("academy/enabled", False, type=bool),
            "academy_link": s.value("academy/link_login", True, type=bool),
            "language": i18n.current_language(),
            "theme": theme.current_theme(),
            "show_header": s.value("display/show_header", True, type=bool),
            # The editor font: the family actually rendered (the persisted choice,
            # else what the built-in chain resolved to) and the size the Font+ /
            # Font- buttons keep - both read live, so the box always opens on what
            # the editor shows right now.
            "editor_font": mw.editor_font_family(),
            "editor_font_size": mw._editor_font_size,
            "decimals": display_format.get_decimals(),
            "transparency": display_format.get_transparency(),
            "basemap": _saved_basemap(s),
            "animal": self._shown_animal(mw, s),
            "tooltip_reverse": s.value("display/tooltip_reverse", False, type=bool),
            "level": getattr(mw, "_experience_level", "Expert"),
            "web_picker": s.value("display/date_picker_web", True, type=bool),
            "date_timeline": mw.date_timeline_shown(),
            "preview_map": mw.preview_basemap_enabled(),
            "bookmark_change": s.value("editor/bookmark_change", False, type=bool),
            "use_tabs": s.value("editor/use_tabs", True, type=bool),
            "png_dpi": display_format.get_png_dpi(),
            "history_folder": run_ledger.history_dir(),
            "history_retention": run_ledger.retention_days(),
            "account_remember": mw.account_remember(),
            "account_count_runs": mw.account_count_runs(),
            "account_share_locations": mw.account_share_locations(),
            # what the service has - so OK / Apply with the default tick saves it, like
            # the account window's Save changes (the tick itself shows the default)
            "account_leaderboard": mw.account_leaderboard_saved(),
            "cheat_levels": getattr(mw, "cheat_levels", lambda: False)(),
            "cheat_animals": getattr(mw, "cheat_animals", lambda: False)(),
            "claude_enabled": getattr(mw, "claude_control_enabled", lambda: False)(),
            "claude_autostart": getattr(mw, "claude_autostart", lambda: False)(),
        }

    def _to_widgets(self, st):
        """Fill the controls from a state dict."""
        self.ed_output_file.setText(st["output_file"])
        self.cb_write_output.setChecked(st["write_output"])
        self.cb_load_previous.setChecked(st["load_previous"])
        self.cb_academy.setChecked(st["academy_enabled"])
        self.cb_academy_link.setChecked(st["academy_link"])
        self._select_data(self.cmb_language, st["language"])
        self._select_data(self.cmb_theme, st["theme"])
        self.cb_show_header.setChecked(st["show_header"])
        self._select_font(st["editor_font"])
        self.sp_font_size.setValue(st["editor_font_size"])
        self.sp_decimals.setValue(st["decimals"])
        self.sp_transparency.setValue(st["transparency"])
        self._select_data(self.cmb_basemap, st["basemap"])
        self.cb_cheat_animals.setChecked(st["cheat_animals"])   # refills the box
        self._select_data(self.cmb_animal, st["animal"])
        self.cb_tooltip_reverse.setChecked(st["tooltip_reverse"])
        self._select_data(self.cmb_level, st["level"])
        self.cb_web_picker.setChecked(st["web_picker"])
        self.cb_timeline.setChecked(st["date_timeline"])
        self.cb_preview_map.setChecked(st["preview_map"])
        self.cb_bookmark_change.setChecked(st["bookmark_change"])
        self.cb_use_tabs.setChecked(st["use_tabs"])
        self.sp_png_dpi.setValue(st["png_dpi"])
        self.ed_history_folder.setText(st["history_folder"])
        self.sp_retention.setValue(st["history_retention"])
        self.cb_account_remember.setChecked(st["account_remember"])
        self.cb_account_count_runs.setChecked(st["account_count_runs"])
        self.cb_account_locations.setChecked(st["account_share_locations"])
        # the saved choice, or ticked while none was saved yet (AccountMixin rule)
        self.cb_account_leaderboard.setChecked(
            st["account_leaderboard"] or self.mw.account_show_on_leaderboard())
        self.cb_cheat.setChecked(st["cheat_levels"])
        self.cb_claude.setChecked(st["claude_enabled"])
        self.cb_claude_autostart.setChecked(st["claude_autostart"])
        self.cb_claude_autostart.setEnabled(st["claude_enabled"])
        self._sync_level_box()

    def _from_widgets(self):
        """Read the state the user has dialled in."""
        return {
            "output_file": self.ed_output_file.text().strip(),
            "write_output": self.cb_write_output.isChecked(),
            "load_previous": self.cb_load_previous.isChecked(),
            "academy_enabled": self.cb_academy.isChecked(),
            "academy_link": self.cb_academy_link.isChecked(),
            "language": self.cmb_language.currentData(),
            "theme": self.cmb_theme.currentData(),
            "show_header": self.cb_show_header.isChecked(),
            "editor_font": self.cmb_font.currentFont().family(),
            "editor_font_size": self.sp_font_size.value(),
            "decimals": self.sp_decimals.value(),
            "transparency": self.sp_transparency.value(),
            "basemap": self.cmb_basemap.currentData(),
            "animal": self.cmb_animal.currentData(),
            "tooltip_reverse": self.cb_tooltip_reverse.isChecked(),
            "level": self.cmb_level.currentData(),
            "web_picker": self.cb_web_picker.isChecked(),
            "date_timeline": self.cb_timeline.isChecked(),
            "preview_map": self.cb_preview_map.isChecked(),
            "bookmark_change": self.cb_bookmark_change.isChecked(),
            "use_tabs": self.cb_use_tabs.isChecked(),
            "png_dpi": self.sp_png_dpi.value(),
            "history_folder": self.ed_history_folder.text().strip(),
            "history_retention": self.sp_retention.value(),
            "account_remember": self.cb_account_remember.isChecked(),
            "account_count_runs": self.cb_account_count_runs.isChecked(),
            "account_share_locations": self.cb_account_locations.isChecked(),
            "account_leaderboard": self.cb_account_leaderboard.isChecked(),
            "cheat_levels": self.cb_cheat.isChecked(),
            "cheat_animals": self.cb_cheat_animals.isChecked(),
            "claude_enabled": self.cb_claude.isChecked(),
            "claude_autostart": self.cb_claude_autostart.isChecked(),
        }

    @staticmethod
    def _select_data(combo, value):
        idx = combo.findData(value)
        combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _select_font(self, family):
        """Show `family` in the font box, adding it if the monospaced filter does
        not list it (a chosen proportional font, or a family Qt classifies
        differently) - otherwise the box would silently show a different font than
        the editor uses and Apply would then change it."""
        if not family:
            return
        if self.cmb_font.findText(family) < 0:
            self.cmb_font.insertItem(0, family)
        self.cmb_font.setCurrentFont(QFont(family))

    # -------------------------------------------------------------- applying

    def _on_ok(self):
        self._apply()
        self.accept()

    def _apply(self):
        """Push everything the user changed since the last apply into the app.

        Only the *changed* keys are pushed, so applying twice does not re-fire
        handlers (a theme re-apply, a language switch) for untouched settings.
        """
        new = self._from_widgets()
        changed = {k: v for k, v in new.items() if v != self._applied.get(k)}
        # the Cheat tick first, so a level chosen in the same Apply is allowed
        if "cheat_levels" in changed:
            changed = {"cheat_levels": changed.pop("cheat_levels"), **changed}
        # ...and the animal Cheat before the animal, so a cheated choice sticks
        if "cheat_animals" in changed:
            changed = {"cheat_animals": changed.pop("cheat_animals"), **changed}
        if not changed:
            return
        mw = self.mw
        for key, value in changed.items():
            try:
                self._apply_one(mw, key, value)
            except Exception:
                log.warning("applying preference %s failed", key, exc_info=True)
        self._applied = new
        try:
            mw.status_bar.showMessage(
                f"Preferences: {len(changed)} setting(s) applied")
        except Exception:
            log.debug("_apply: ignored", exc_info=True)

    def _apply_one(self, mw, key, value):
        """Apply one setting through the main window's existing handler."""
        if key == "output_file":
            mw._output_file_override = value or None
        elif key == "write_output":
            # QAction: run_controller reads .isChecked(); toggling mirrors the bool
            mw.write_output_action.setChecked(value)
        elif key == "load_previous":
            mw._on_load_previous_toggled(value)
        elif key == "academy_enabled":
            mw._on_academy_toggled(value)
        elif key == "academy_link":
            mw._set_academy_link(value)
        elif key == "language":
            i18n.set_language(value)
            for row in range(self.cat_list.count()):   # a list item is not a widget
                item = self.cat_list.item(row)
                item.setText(i18n.tr(item.data(Qt.UserRole)))
        elif key == "theme":
            mw._set_theme_mode(value)
            self._apply_style()          # follow the new theme while open
        elif key == "show_header":
            mw._on_show_header_toggled(value)
        elif key == "editor_font":
            mw.set_editor_font_family(value)
        elif key == "editor_font_size":
            mw._set_editor_font_size(value)      # same handler as Font+ / Font-
        elif key == "tooltip_reverse":
            mw._on_tooltip_reverse_toggled(value)
        elif key == "decimals":
            display_format.set_decimals(value)
            mw._settings.setValue("display/decimals", display_format.get_decimals())
        elif key == "png_dpi":
            display_format.set_png_dpi(value)
            mw._settings.setValue("display/png_dpi", display_format.get_png_dpi())
        elif key == "transparency":
            display_format.set_transparency(value)
            mw._settings.setValue("display/transparency",
                                  display_format.get_transparency())
        elif key == "basemap":
            mw._set_default_basemap(value)
        elif key == "animal":
            mw._set_animal(value)
        elif key == "cheat_levels":
            mw._set_cheat_levels(value)
        elif key == "cheat_animals":
            mw._set_cheat_animals(value)
        elif key == "level":
            mw.set_experience_level(value)
        elif key == "web_picker":
            mw._on_web_picker_toggled(value)
        elif key == "date_timeline":
            mw._on_date_timeline_toggled(value)
        elif key == "preview_map":
            mw._on_preview_basemap_toggled(value)
        elif key == "bookmark_change":
            mw._on_bookmark_change_toggled(value)
        elif key == "use_tabs":
            mw._on_use_tabs_toggled(value)
        elif key == "history_folder":
            if value and os.path.isdir(value):
                run_ledger.set_history_dir(value)
        elif key == "history_retention":
            run_ledger.set_retention_days(value)
        elif key == "account_remember":
            mw._set_account_remember(value)
        elif key == "account_count_runs":
            mw._set_account_count_runs(value)
        elif key == "account_share_locations":
            mw._set_share_locations(value)
        elif key == "account_leaderboard":
            mw._set_show_on_leaderboard(value)
        elif key == "claude_enabled":
            mw._set_claude_control(value)
        elif key == "claude_autostart":
            mw._set_claude_autostart(value)

    # ----------------------------------------------------------------- theme

    def _apply_style(self):
        """Theme the dialog chrome. Only the pieces that are not already covered
        by the app palette are styled, so Normal keeps its native look."""
        self.setStyleSheet(category_style())


def category_style():
    """The stylesheet of the list-on-the-left + framed-page layout (``#prefCats``,
    ``#prefPanel``, ``#prefHead``, ``#prefSub``) - Preferences and the Plugins window
    share it, so the two windows look the same."""
    return (f"""
            QListWidget#prefCats {{
                background-color: {theme.c('panel_bg')};
                border: 1px solid {theme.c('border')};
                border-radius: 6px;
                padding: 4px;
                color: {theme.c('text')};
                outline: none;
            }}
            QListWidget#prefCats::item {{
                /* horizontal inset only - the row HEIGHT is the item's size hint
                   (Fusion ignores vertical ::item padding, rows would overlap) */
                padding-left: 10px;
                padding-right: 10px;
                border-radius: 4px;
            }}
            QListWidget#prefCats::item:selected {{
                background-color: {theme.c('menu_sel_bg')};
                color: {theme.c('menu_sel_text')};
            }}
            QFrame#prefPanel {{
                background-color: {theme.c('panel_bg')};
                border: 1px solid {theme.c('border')};
                border-radius: 6px;
            }}
            QLabel#prefHead {{
                color: {theme.c('accent')};
                {typography.font_css('heading', 16, 700)}
                padding-bottom: 2px;
            }}
            QLabel#prefSub {{
                color: {theme.c('text_gray')};
            }}
        """)


def open_preferences(parent):
    """Open the Preferences dialog (modal) on top of the main window."""
    dlg = PreferencesWindow(parent)
    dlg.exec()
    return dlg
