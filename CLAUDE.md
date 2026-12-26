# CWatM GUI Application

> ## ⛔ HARD RULE — never modify the CWatM submodule
> **Never touch or change any code under `cwatm/`** (the CWatM model submodule).
> All work happens in the GUI code (`cwatm_gui.py`, `src/gui/**`, specs, docs, assets).
> If a problem appears to originate in `cwatm/`, diagnose and **explain** it, and fix it
> on the GUI side or work around it — do **not** edit CWatM source. Reading `cwatm/`
> files to understand behaviour is fine; editing them is not.
> **One exception:** the user-invoked **`/cwatm2gui`** skill (`.claude/skills/cwatm2gui/`)
> replaces `cwatm/` (+ the root `run_cwatm.py` launcher) wholesale with the git-tracked
> files of a CWatM checkout (default `P:\watmodel\cwatmpublic\develop`) — a copy, never a
> hand edit, and **only of a clean commit that is pushed to GitHub** (it refuses
> otherwise). It records that commit in `src/gui/cwatm_source.py` (URL, branch, short
> hash, dates), which **Info ▸ About CWatM** shows — not `cwatm/version.py`, which inside
> the GUI repo would report the GUI's own git.

## Overview
This is a graphical user interface for the Community Water Model (CWatM) developed by IIASA. The application allows users to load, parse, edit, and manage CWatM configuration files with an intuitive GUI.

> **Doc map:** this file (`CLAUDE.md`) is the concise developer reference — what is true
> **now**: menu bar, behavioral notes/invariants, architecture, rules. The rest lives in
> `documentation/`:
>
> | File | Holds |
> |------|-------|
> | [`CWatM_GUI_Internals.md`](documentation/CWatM_GUI_Internals.md) | per-feature deep dives (secondary windows + data-visualization viewers) |
> | [`CWatM_GUI_History.md`](documentation/CWatM_GUI_History.md) | **developer history** — renames (old → new names, incl. internal names kept on purpose), removed features, the stories behind fixes/regressions, report § cross-refs |
> | [`CWatM_GUI_Build.md`](documentation/CWatM_GUI_Build.md) | dependencies' packaging notes, PyInstaller spec, installer, version source, `build_release.ps1` steps, signing |
> | [`CWatM_GUI_Account.md`](documentation/CWatM_GUI_Account.md) | CWatM account / points / Shop / decay / badges internals |
> | [`CWatM_GUI_Features.md`](documentation/CWatM_GUI_Features.md) | **user-facing** feature & usage tour |
> | [`CHANGELOG.md`](documentation/CHANGELOG.md) | user-facing release notes |

## Contents

**Start here (the rules that keep the app working):** the ⛔ hard rule above · the
**fast-startup / lazy-import rule** and **theme-token rule** (Development Notes) ·
**CWatM Integration** (subprocess run model).

**In this file (CLAUDE.md):**
- **UI & behaviour** — [Menu Bar & Keyboard Shortcuts](#menu-bar--keyboard-shortcuts-current-ui) · [Preferences window](#preferences-window-configure--preferences) · [Behavioral notes](#behavioral-notes) · [Gauges, mask and PathOut checks](#gauges-mask-and-pathout-checks) · [Check settingsfile](#check-settingsfile-settings-menu) · [Output-box log file](#output-box-log-file-preferences--output)
- **Architecture** — [Core Modules](#core-modules) · [Module Dependencies](#module-dependencies) · [CWatM Integration](#cwatm-integration)
- **Build & deps** — [Technical Details / Requirements](#requirements) · [Installation](#installation) · **[Building a release](#building-a-release--build_releaseps1)** (detail in `CWatM_GUI_Build.md`) · [Watercycle template scripts](#watercycle-template-scripts-repo-root--canonical-balance-computation)
- **Development Notes** (fast-startup, thread-safety, styling rules)

**In [`documentation/CWatM_GUI_Internals.md`](documentation/CWatM_GUI_Internals.md)** (deep dives, kept out of the always-loaded reference):
- **Secondary windows** — Settings-file tabs · Excel sheet editor · Compare settings · Output Explorer · Windowed Run CWatM · Batch Run · Journal of Runs · Restore settingsfile · Change Options · Check Data · Add output variables
- **Data visualization** — Basin viewer (infra + folium) · Timeseries · NetCDF · Watercycle · Flow Diagram

> **Editing the docs:** keep *always-true rules and invariants* in `CLAUDE.md`; put
> per-feature window/rendering detail in `CWatM_GUI_Internals.md`; put user-facing usage
> in `CWatM_GUI_Features.md`. **Never write update messages into `CLAUDE.md`** — no
> "was X", "used to", "removed", "fixed on <date>", "report §": a rename, removal or
> fix story goes into `CWatM_GUI_History.md` (and the commit message); `CLAUDE.md`
> keeps only the resulting rule. State a duplicated fact once and cross-reference.

## Menu Bar & Keyboard Shortcuts (current UI)

The GUI is now **menu-driven**. A banner (CWatM icon, title, the centered text
"The Community Water Model User Interface" - outside the new design only - and the IIASA logo) sits at the very
top, with the menu bar directly **below the banner**. Actions live in the menus.

Menu bar (left → right, grouped by `│` separators into "run CWatM", "analyse
results", "Help & Info"): **File · Settings · Tools · RUN CWATM ·
Configure │ Analyse │ CWatM Academy · Help · Info** (**CWatM Academy** is a clickable
top-level action — a button, not a dropdown — placed left of Help), plus a **⋮**
button in the bar's **right corner** that opens the Preferences window.

| Menu | Item | Shortcut | Action |
|------|------|----------|--------|
| File | Load .ini | Ctrl+O | Load a settings file |
| File | Reload | Ctrl+L | Reload the current file from disk (prompts if there are unsaved changes) |
| File | Save .ini | Ctrl+S | Save to current file |
| File | Save As | Ctrl+Alt+S | Save to a new file |
| File | Change Working Dir | — | Pick the directory relative settings paths resolve against (`_working_dir_override`, per tab) |
| File | 1. … 6. (recent files) | — | Up to 6 recent settings files listed **directly** in the File menu between Save As and Exit (persisted via `QSettings`); rebuilt on open |
| File | Exit | — | Quit (prompts Save/Discard/Cancel if there are unsaved changes) |
| Settings | _(section headers)_ | — | The Settings menu is grouped into **five titled sections** — **View** · **Find & Replace** · **Edit** · **Bookmarks & Changes** · **Check & Compare** — rendered as bold, disabled header rows via `menu_builder._add_menu_section` (same helper as the Tools sections; **not** `QMenu.addSection`). The rows below follow that order |
| Settings | Fold All | Alt+0 | Collapse all sections |
| Settings | Unfold All | Alt+Shift+0 | Expand all sections |
| Settings | Top | Alt+T | Jump to start of file |
| Settings | Down | Alt+D | Jump to end of file |
| Settings | Find | Ctrl+F | Combined non-modal **Find & Replace** window, opened on the **Find** tab: shared "Find:" box above the tabs, **Find Next / Count** (matches in the file, shown in the window's own status bar) **/ Close**; Enter = Find Next; opens 100 px left of centre |
| Settings | Find next | F3 | Repeat the last Find (wraps around; also works while the Find window has focus) |
| Settings | Find previous | Shift+F3 | Find the previous occurrence (backwards, wraps around) |
| Settings | Replace | Ctrl+H | The same Find & Replace window, opened on the **Replace** tab (Replace with box + Find next / Replace / Replace all / Close). **Replace all in selection** checkbox: disabled+unchecked without an editor selection; auto-ticked when the Replace tab is entered with a selection; a selection made while the window is open enables it (user toggles) |
| Settings | Undo | Ctrl+Z | Undo an editor change **or a left-window field change** (Date/PathOut/MaskMap/Gauges) |
| Settings | Redo | Ctrl+Y | Redo an editor change **or a left-window field change** |
| Settings | Toggle Bookmark | Ctrl+F2 | Toggle a bookmark on the editor's current line (orange dot in the gutter) |
| Settings | Next Bookmark | F2 | Jump to the next bookmarked line (wraps; unfolds if hidden) |
| Settings | Previous Bookmark | Shift+F2 | Jump to the previous bookmarked line (wraps) |
| Settings | Clear all Bookmarks | Ctrl+Shift+F2 | Remove every bookmark |
| Settings | Goto last change | F5 | Jump to the most recently changed line (after a separator; unfolds if hidden) |
| Settings | Check settingsfile / Clear checking | F4 | **One toggle item** (`toggle_check_settings`): when no marks are shown it scans the editor content — every value identified as a filename/path whose file does not exist gets its line **marked red + bookmarked** (F2 to jump), **plus semantic checks** (StepStart ≤ SpinUp ≤ StepEnd date ordering, **option dependencies** e.g. modflow-on-without-its-keys, and the run window inside the **meteo forcing** NetCDF time coverage), a summary is written to the output box, and the item **relabels to "Clear checking"**; pressing F4 again (now "Clear checking") removes the red marks + check-owned bookmarks (the user's own bookmarks are kept) and relabels back. The label is re-synced to the real state (`_error_rows`/`_inactive_rows`, via `_refresh_check_settings_label`) whenever the Settings menu opens — see Check settingsfile below |
| Settings | Compare settings | — | (last item, separator above) Side-by-side diff of two settings files — left = the **active tab**'s settings (preloaded), right has a **Load** button and, **with more than one tab open, is preloaded with the neighbouring tab** (the one left of the active tab, or right of it when the active tab is the first — `compare_partner_source`); files aligned with gray filler, differing lines **orange**, one synced scrollbar on the right, Next/Previous Diff, File/History/Settings menus. **Editing a pane keeps the two sides aligned**: added lines get the same number of gray **virtual** lines opposite them, a deleted line leaves one behind — display only, `real_text()` strips them so nothing is ever saved (`_on_pane_edit`). Also reached from the tab bar's right-click ▸ **Compare** (this tab vs. its neighbour) — see `CWatM_GUI_Internals.md` |
| Settings | Compare Tab | F8 | _(last item, **Expert only** — `_expert_only_actions`, hidden **and disabled** for Beginner/Advanced so F8 does nothing there; it acts on the tabs, which are Expert-only themselves)_ **In-place** diff against the **neighbouring tab** (the same partner as Compare settings: the tab left of the active one, or right of it when the active tab is the first — `compare_partner_index`): every differing line is coloured **light green at 50 % opacity** in **both** tabs, so switching between them shows the differences from either side. A **toggle** — F8 again clears the colouring (`toggle_compare_tab` / `compare_marks_shown` / `clear_compare_tab`, rows from `diff_line_rows`; **no** alignment filler, the marks sit on the documents' own line numbers), and the menu item **relabels to "Uncompare Tab"** while marks are shown (`_refresh_compare_tab_label`, re-synced when the Settings menu opens — same pattern as Check settingsfile / F4). Marking also **unfolds every section holding a marked line** in both tabs (`SettingsEditor.unfold_rows`), so a difference inside a collapsed section is actually visible. Nothing is written; needs a second tab |
| Tools | Excel Crops/Reservoirs | — | _(Setup & Data, directly below Change Options)_ Open the settings `Excel_settings_file` (placeholders resolved) in an editable table reproducing the sheet's cell colours. **All** the workbook's sheets sit on an Excel-style **tab bar below the table**; works like Excel — formulas, Ctrl+C/X/V + Delete on blocks, a fill handle, a symbol toolbar and per-sheet undo/redo over cell edits *and* column/row inserts+deletes. Load / Reload / Save / Save As, and Reload / Load / **closing** ask Save-Discard-Cancel while a sheet holds edits — see `CWatM_GUI_Internals.md` |
| Tools | _(section headers)_ | — | The Tools menu is grouped into **three titled sections** — **Basin & Gauges** · **Outputs** · **Setup & Data** — rendered as bold, disabled header rows via `menu_builder._add_menu_section` (same helper as the Settings sections; **not** `QMenu.addSection`, whose title text the native windows11 style does not draw). The rows below are listed by section |
| Tools | Change Options | — | _(Setup & Data)_ Open the Options window (tooltip: "Display a popup with the settingsfile [Options]"); **Excel Crops/Reservoirs** is the row directly below it (see its own row above) |
| Tools | Show Basin | — | Open the basin viewer — the folium (Leaflet) **EPSG:4326** map (`basin_viewer2.py`); ups.nc/mask overlays in native lon/lat over an OSM WMS basemap. **Projected (non lat/lon) grids** — x/y coordinates, e.g. Norway UTM33 (`grid_is_latlon` in `basin_viewer.py`) — are shown in Leaflet **CRS.Simple** on the raw x/y **without** an OSM basemap (basemap selector + OSM-transparency slider disabled, overlay fully opaque, read-outs labelled X/Y); everything else (mask, gauges, clicks, Copy Mask/Gauge) works unchanged. **In the new design (every theme)** the window is styled like the main window (Inter type, flat outlined buttons in the accent / warning colours, rounded info bar) and the transparency slider is **on the map** (a translucent *Data ↔ Terrain* pill, bottom left): 0 = only the data on white, 50 = data over the full map, 100 = only the terrain (`mix_to_opacities`, applied by the page's `setMix`; the start value comes from Preferences ▸ Initial map transparency via `mix_from_transparency`, 100 → 75); a theme outside `theme.NEW_DESIGN_THEMES` keeps the row of buttons + the OSM-transparency slider under the map |
| Tools | Set max Gauge | — | Set Gauges to the largest-upstream point inside the mask. (The menu label is **"Set max Gauge"**; the in-app gauge warning and `find_largest_ups_gauge`'s error still say "Set Gauge" — `main_window.py:1146, 2100`) |
| Tools | Add output Watercycle | — | Insert `OUT_TSS_AreaSum_Daily = WaterCycle` under `[OUTPUT]` if absent — **daily** (Watercycle / Flow Diagram read any time step). WaterCycle and WaterBalance share that key, so when the key already exists `_add_output_table` **appends** the table to its line (a second line with the same key would override the first) |
| Tools | Add output WaterBalance | — | Tooltip "add the output WaterBalance which creates a .csv with almost all variable". Insert `OUT_TSS_AreaSum_Daily = WaterBalance` under `[OUTPUT]` if absent — the input of Analyse ▸ Full Waterbalance. Both Add-output items share `main_window._add_output_table(key, table)` |
| Tools | Add output variables | — | (separator below) **Jumps the editor to the end of the file first** (`[OUTPUT]` is the last section, so the insert point is on screen), then opens a topic-grouped, filterable picker of the metaNetcdf variables that **fit the current `[OPTIONS]`**, marking with a **✓** what the file already writes. **Left-click** toggles the variable on the editor's current `OUT_TSS_…`/`OUT_MAP_…` line; **right-click** opens a type menu (TSS ▸ time step ▸ upstream `AreaSum`\|`AreaAvg`, or MAP ▸ time step) that builds the key and appends to it, creating it under `[OUTPUT]` if absent. Variables needing an index are marked `[index]` and both click styles ask which one, **by name** — see `CWatM_GUI_Internals.md` |
| Tools | Check Data | — | Open the Check Data window — runs CWatM's `-c` data analysis **in a worker thread** (the window is **non-modal**, the GUI stays usable, elapsed time shown) with **CWatM's output in the window's own log pane**; warns when the editor has unsaved changes (the check reads the file from **disk**); result table **sortable + filter box**, whole-row tint for a problem row, a **summary line** counting them, **Export CSV** of what is shown, and a **double-click jumps to that key** in the settings editor. **Run Check asks first when PathOut holds results** (`_confirm_overwrite`, default Cancel: `-c` is a one-day run that overwrites the output files) and **is disabled for a coordinate MaskMap** (with the reason in the tooltip), the csv defaults to `<PathOut>/check_cwatm1.csv`, and *Restore settings from discharge map* opens **Restore settingsfile** |
| Tools | Create PathOut Folder | — | _(Outputs, **first** item)_ Create the resolved PathOut directory if missing — CWatM does not create it |
| Tools | Restore settingsfile | — | Open a CWatM output NetCDF (`dis*.nc`) and show its stored run metadata (**summary card** + attribute table, all read in **one** file open). **File** (Export as CSV), **Action** (Preview settingsfile, Compare with current, Show Inputfiles) and **Restore** (Restore settingsfile) menus, no Close button. **Preview settingsfile** shows the stored `version_settingsfile` read-only (→ Save as / **Load into editor unsaved** / Compare), **Compare with current** diffs it against the loaded settings, **Restore settingsfile** writes + loads it (suggested `<title>_<date>.ini`), **Show Inputfiles** lists `version_inputfiles` **and checks** each file (still there? still the same version?); Ctrl+C / right-click / **Export as CSV** on both tables. Menu items/buttons the file cannot serve are greyed with the reason — see `CWatM_GUI_Internals.md` |
| RUN CWATM | Run CWATM | Ctrl+R | Run / stop the CWatM model |
| RUN CWATM | Run CWatM + error message | — | Tooltip "This runs CWatM with an extended error message". The same run as Run CWATM with CWatM's **`-e`** flag added (`-lg -e`: error messages with the code lines where the error occurred) — `run_cwatm(extended_errors=True)` → `CWatMProcessWorker(flags=…)` → `model_command(file_path, flags)`; while a run is in progress it stops it, like Run CWATM |
| RUN CWATM | Journal of Runs | — | _(2nd item; code + data file keep the name `run_ledger`)_ Sortable, filterable table of past runs (time, Title, PathOut, duration, success, last discharge); per row: open results · show log · load settings · re-run · compare settings or results · delete. One batch's scenarios fold into one row (`batch_id`), runs **in progress** appear live at the top, and the last column is an editable **Note** stored in the journal — see `CWatM_GUI_Internals.md` |
| RUN CWATM | Windowed Run CWatM | — | _(tooltip "Run CWatM in a separate window"; code keeps the name "hidden run": `hidden_run_window.py`, geometry key `hidden_run`, journal `kind="hidden"`)_ Open a **separate, non-modal window** that runs CWatM in its **own OS process**, independent of the main run and main GUI — several can run in parallel. `open_hidden_run(settings_path=None)` takes the file to preload (default: the current one), which is how the tab bar's right-click ▸ **Run CWatM** runs one tab's file. A **⚙ gear** right of Load picks the model: **Use predefined** (the installed `CWatM_model.exe` / source `cwatm_model.py`) or **User defined** (an exe, a CWatM folder, a `.py` or a command line like `python …\run_cwatm.py` — `model_launcher.py`, persisted `hidden_run/*` only on **Apply**; the main **Run CWATM** and **Run CWatM + error message** use it **only** with the red tick *"WARNING: Expert only. Use this model for the main RUN CWATM too"* (`hidden_run/use_for_main_run`, default off; `model_launcher.main_run_user_command` / `run_controller._main_run_command`, flags `-l` / `-l -e`, refused when the separate-process run is off), shown in red right of the RUN button (`model_indicator_label`, `refresh_model_indicator`) and as a `Model (user defined): …` line at run start; Batch Run / Create batch always use the predefined model; such a model's exit code decides success when it sends no RESULT marker) — see `CWatM_GUI_Internals.md` |
| RUN CWATM | Batch Run… | — | Run many scenarios from the loaded settings file — a table where each row overrides a few keys + its own PathOut → a temp `.ini` run in its own process, **up to N in parallel** — see `CWatM_GUI_Internals.md` |
| RUN CWATM | Run CWatM on Accelerator… | — | _(after Batch Run…, hidden for Beginner)_ Open a non-modal window that runs CWatM **on IIASA's Accelerator**, on settings that are either the **text open in the GUI** (tick *Use the settings open in the GUI*, default when a file is loaded: the text travels zlib+base64 inside the job command, `job_script(content=…)`) or a file that already lies in an Accelerator project (default `cwatm-gui-dev`; the project is mounted in the job as `/mnt/wdrv`) - **nothing is uploaded or copied**. The paths inside the settings must point to project data (`/mnt/wdrv/…`). `src/gui/utils/accelerator_run.py` (no Qt, a port of the Tauri client's `jobs.ts`/`jobStatus.ts`) dispatches the headless image of branch `cwatm-docker-image` as a WKube job with the user's own Accelerator token (`aterm-cli`, header `x-authorization`); the job patches `PathOut` to its own folder under `/mnt/wdrv/output/` and prints `@@CWATM_GUI:…@@` markers that the window reads back from the job's log; the window (`accelerator_run_window.py`, worker thread) shows the log, the status and the project path of the output folder. **Stop only stops watching** (no cancel call is used). The project field, the *Use the settings open in the GUI* tick and the settings-file path sit in a **folded section** (*Project and settings source*, `source_toggle` / `source_card`): closed while a settings file is open in the GUI (the default source; project `cwatm-gui-dev`), open by itself when there are no settings open or an entry is missing. Needs the Accelerator login (account button); a finished job is recorded in the **Journal of Runs** as `kind="accelerator"` (`AcceleratorRunWindow._log_run`, in `account_runs.COUNTED_KINDS`) so it **counts for the CWatM account like a local run** - but only when the settings text is known (*Use the settings open in the GUI*): a settings file inside the project has no fingerprint here and earns no point; the **% circle** (`ProgressClock`, elapsed / remaining inside) sits in the window beside the Run button and mirrors the main window's circle (updated from the job log's `PROGRESS` markers at each 15 s poll); project and path are remembered for the session only |
| RUN CWATM | Create batch | — | _(last item, separator above, **Expert only** — `_expert_only_actions`, hidden **and** disabled for Beginner/Advanced like Compare Tab)_ Tooltip "Creates a Windows batch file to run CWatM without the GUI". Writes a standalone `.bat` (`src/gui/utils/batch_file_creator.py`) that runs the **current settings file** with `-l` and a trailing `pause`, using the identical frozen/source launch mechanism a normal Run CWATM uses (`cwatm_process_worker.model_command` — `CWatM_model.exe` when frozen, the venv python running `cwatm_model.py` from source), `cd`'d into the working directory first so relative paths resolve the same way. Warns like Check Data if the editor has unsaved changes (the batch runs the file **on disk**); asks for the **destination filename** (`QFileDialog.getSaveFileName`, default: the working directory + the suggested `Run_<settings>.bat` name) and **opens the containing folder** afterwards |
| Configure | Preferences… | Ctrl+, | The first item (below it **Plugins ▸**, see the row above). Opens the **Preferences window** — every GUI setting, on eight categorised pages, with OK / Cancel / Apply (see [Preferences window](#preferences-window-configure--preferences) below) |
| _(menu bar)_ | ⋮ | — | A `QToolButton` in the menu bar's **right corner** (`menu_bar.setCornerWidget(…, Qt.TopRightCorner)`, `self._preferences_button`) — a second way into the same Preferences window. Styled from theme tokens inside `_menu_bar_stylesheet` (`QMenuBar QToolButton`), so a Mode switch re-themes it with the bar. The corner widget is a small container (`self._menu_corner`) holding the **account button** and ⋮ |
| _(menu bar)_ | ● Claude | — | A label left of the Shop button (`claude_control._create_claude_indicator`), shown for 90 s after each call Claude makes through the CWatM MCP server (Preferences ▸ Claude) |
| _(menu bar)_ | Shop button | — | Left of the account button (`#shopButton`, `AccountMixin._create_shop_button`). **Visible only while logged in and holding the Breg badge** (`shop_visible`, re-checked on every status change). Opens the **Shop** (`shop_window.py`): spend the account's **droplets** on the **Advanced** (10) / **Expert** (20) skill levels and on **animals** for the live discharge sparkline — see *Gamification backend* |
| _(menu bar)_ | Account button | — | Right of the Shop button, left of ⋮ (`#accountButton`, `account_ui.py`): **"Log in"** / **"<user> · <n> pt · 💧<m>"** (n = points earned, m = droplets; tooltip: points, droplets, badges + next badge) / "Logging in…" / "Account (offline)". Click → the **login dialog** (`AcceleratorLoginDialog`: open the Accelerator login page, copy the short code it shows, type it here; a **required, never pre-ticked consent tick** for the privacy notice; *Stay logged in*) or, logged in, the **account window** (`AcceleratorAccountWindow`: points, droplets, the decay rule, next-badge progress and the **river badge medals** (click = enlarged), leaderboard opt-in with the **display name** and optional **country** the user types, the **run-location consent**, **Export my data…**, **Reset my CWatM history…** (stays logged in, starts from zero) with the note *To delete your Accelerator account itself, contact Accelerator support (accelerator.iiasa.ac.at)*, Log out; the content **scrolls**, and an **Addition** button opens `AdditionsWindow`: the three **feature badges** `account_shop.FEATURE_BADGES` — **MoleFlow** (`modflow_coupling`; bronze comes with the mole), **pySnowClim** (`usepySnowClim`), **Glacier OGGM** (`includeGlaciers`) — bronze with the first counted run with the switch on, silver at 20, gold at 50, each tier **replaces** the one before; and the **Field Test badge** (`account_shop.field_test_tier`, from the scores: bronze once played, silver above 10000, gold while the own best **is** the record) with the Field Test scoring). Feature runs are sent by `AccountMixin._check_feature_runs` under the same rules as a point for a run. Hidden when the account is off (`CWATM_GUI_POINTS_URL` empty) — `account_dialogs.py` |
| Plugins | _(one sub-menu per plugin)_ | — | Top-level menu **right of Analyse** (`plugin_menus.py`): one sub-menu per running plugin, holding the items the plugin added (`add_menu_item`); a click sends the plugin a `menu_clicked` event. **Hidden while no plugin has added an item, and always for a Beginner.** Plugins' **right-click** items (`add_context_item`) appear after the settings editor's standard entries (`SettingsEditor.context_menu_hook`) with the line + section |
| Configure | Plugins… | — | Below Preferences…, **one item** (no sub-menu, `_configure_plugins_action`) opening the non-modal **Plugins window** (`widgets/plugins_window.py`), laid out like Preferences and sharing its stylesheet (`preferences_window.category_style`): the plugins listed on the left in two groups, **Installed** (an off one grey, ⚠ for one the GUI stopped after 3 errors in a row) and **Available** (built-in ones the user uninstalled), each row with an **ⓘ** (`_InfoDelegate`) opening `plugin_dialogs.PluginInfoDialog` (version, author, `created` / `updated` of the manifest, install source, permissions, plugin file name, folder); the selected plugin's page on the right (version, author, built-in / installed, description, a **Turned on** tick that acts at once, status, what it may do, *Cannot run* / *Last error*, folder, **Uninstall** (every plugin: an installed one's folder is deleted, a built-in one is only remembered in `plugins/removed/<id>` - its files stay, a GUI update would bring them back - and **Install** restores it without a file), **Info…**, **Save as plugin file…** (`installer.pack` → `<id>_<version>.cwatm-plugin.zip`) and **Open folder**), and below **Install from file…** (`InstallPluginDialog` names the one file needed and takes it by choosing or dropping; any `.zip` with a plugin works, checked by `plugin_api/installer.py` before anything is unpacked - zip slip, links, reserved names, size limits, manifest, a built-in id refused - then a confirmation naming the author, the permissions and *full access to your PC and your Accelerator login*, default Cancel; a new plugin is installed **off**, an update keeps on/off and restarts it), **Open plugin folder** (`%LOCALAPPDATA%\CWatM_GUI\plugins`), **Reload plugins**, Close. Built-in plugins are on by default, installed ones off. Opened before the plugins have started (after the warm-up) it says so and fills itself when they start (`PluginsWindow.attach`). Hidden for a Beginner |
| Analyse | Open PathOut Folder | — | Open the resolved PathOut directory in the file explorer (first item, above a separator) |
| Analyse | Output Explorer | — | Non-modal tree of the resolved PathOut; **double-click** a result opens the matching viewer — `*.nc`→NetCDF map, `*WaterCycle*.csv`→Watercycle sunburst, other `*.csv`→Timeseries, `*.html`/other→OS default — see `CWatM_GUI_Internals.md` |
| Analyse | Timeseries | — | Open a CWatM result `.csv` and plot it (Plotly line chart); **File** (Save as csv, Save HTML), **Action** (Compare, Load observed, Flow duration, Flow regime), Backward/Forward stayed buttons — see `CWatM_GUI_Internals.md` |
| Analyse | NetCDF | — | Open a `.nc` file and show it as a Leaflet **ImageOverlay over an OSM WMS basemap** (EPSG:4326, like Show Basin), animated with Play/timeline/Speed/**Log scale** inline; the **OSM transparency** slider in its own row directly below Play; **Colour scale**/**Basemap** in a top-level clickable **Display** popup window; **File** (**Load netcdf** — another `.nc` from the current file's folder, shown in the same window; a different grid rebuilds the map page, `_show_file`/`_rebuild_for_new_grid` — then Save HTML, Load JSON, Load Shapefile — the same GeoJSON/shapefile overlay feature as Show Basin, sharing its reader functions), **Action** (Fast Display Timeserie, Total Timeseries, Compare A−B, Flow duration, Flow regime, **Remove gauges** — clears every clicked point/pin and closes their Timeseries, **Calculate mean**, **Calculate percentile** — the time mean / a chosen percentile saved as `<var>_mean.nc` / `<var>_<p>_percentile.nc` next to the original, with all its metadata plus source name/folder/times, then shown in place of the original — `netcdf_stats.py`; and, last, **Save as a .tif** — the shown timestep's map as a GeoTIFF named `<nc name>_<ddmmyyyy>.tif`, EPSG:4326 or the file's own CRS for a projected grid — `netcdf_tif.py`); **right-click the map** for the same Action items on the last-clicked point; clicked points shown as **numbered pin icons** coloured to match their Timeseries line — see `CWatM_GUI_Internals.md`. The small red **gauge** pins come from the file's global attribute `Gauges` (any case, `analysis_netcdf_base._global_attr`), as CWatM's `data_handling.py` writes it: `"G1_outletMorava 48.1916 16.9750 26695.0; G2 48.9396 16.8918 275.7"` = entries joined by `; `, each `<G<n> or G<n>_<name>> <lat> <lon> <upstream area km²>` - **lat before lon** (`basin_viewer.parse_gauges_attribute`); the tooltip shows that name and area. An older file without it: the main-window Gauges box, names from the settings' GaugesNames (`basin_viewer.gauge_names` / `gauge_name_at`: paired with Gauges in order like CWatM `output.py`, looked up by coordinates), area from ups.nc of the loaded settings (`basin_viewer.ups_at_points`, nearest cell). Show Basin's gauge tooltip shows the same name. Like Show Basin, a **projected x/y grid** (e.g. UTM33) renders in **CRS.Simple without** the OSM basemap; x/y (or X/Y) NetCDF coordinates are handled and read-outs/point labels say X/Y |
| Analyse | Watercycle ▸ | — | A **submenu** directly below NetCDF (`self._watercycle_menu`, tooltip "Analysis done with OUT_TSS_AreaSum_Daily = WaterCycle") holding **Watercycle · Flow Diagram · Chord Analysis · Mean Weekly Fluxes · Annual bars** — the rows below. **Annual bars** (`analysis_annual_bars.py`, `AnnualBarsWindow(MeanFluxesWindow)`, tooltip "Creates annual bars of different components"): one stacked column per **complete** year of a daily WaterCycle/WaterBalance csv (components summed in mm/year, a storage = its annual mean in mm), same gear window as Mean Weekly Fluxes but its own stored choice and its own **colour-blind safe colours** (`bar_styles`: six Okabe-Ito colours, hatched from the 7th component on; never the one-hue shades of `PANELS`) (`annualbars/shown_panels`, defaults Surface Runoff · Interflow · Baseflow; the gear window's key/defaults are the class attributes `_shown_key`/`_default_names`). **Fossil groundwater**: Watercycle and Flow Diagram (+ Chord, its subclass) read the run's `limitAbstraction` from the settings file named in the csv header (`_read_limit_abstraction`, else the loaded settings; unknown = False like Full Waterbalance); with False, `unmetDemand` is an input (*Fossil groundwater* / Sankey *Other Source*) and `unmet_lost` an output (*Unmet demand lost*). CWatM's `returnFlow` is **already** net of `unmet_lost` — never subtract it again. Mean Weekly Fluxes' gear-window panels may subtract a column (a leading `-` in a `PANELS` column name) |
| Analyse ▸ Watercycle | Watercycle | — | Open a `WaterCycle_areasum_monthtot.csv` and show the overall water balance as a Plotly **sunburst** (multi-station csvs get **Backward / Forward** buttons); **right-click a sector ▸ Timeseries** opens its monthly series over the whole csv in a Timeseries window (fluxes mm/month, storage mm, the discharge leaf m³/s, Balance = in − out − Δstorage); **Add to timeseries** overlays the sector on the last opened sector Timeseries (greyed without one, or when that sector — per station — is already shown; discharge stays m³/s only while alone, otherwise everything is mm/month, `_add_sector_timeseries`; the page remembers the hovered wedge, `_HOVER_JS`, and the menu is Qt-native like NetCDF's; columns per wedge in `_sectors`, set by `_build_figure`) — see `CWatM_GUI_Internals.md` |
| Analyse | Flow Diagram | — | Open a `WaterCycle_areasum_monthtot.csv` (same file as Watercycle) and show the water balance as a Plotly **Sankey** flow diagram (multi-station csvs get **Backward / Forward** buttons); **right-click a node or link ▸ Timeseries / Add to timeseries** like Watercycle (menu + Timeseries handling borrowed from `WatercycleWindow`; the series re-evaluates `_build_balance_links` month by month, mm/month, the Discharge node m³/s while alone; hit test `_HIT_JS` = `elementFromPoint` at the click) — see `CWatM_GUI_Internals.md` |
| Analyse | Full Waterbalance | — | _(separator above)_ Tooltip "Shows the full waterbalance but needs the waterbalance.csv". Open a `WaterBalance_areasum_daily.csv` and show, in one scrolling page (sunbursts first, in the thematic chapters of `fwb.CHAPTERS`, the table at the bottom), the **summary table** of every water-cycle circle (In / Out / dS / error in mm/yr, `|error / In|` > 1e-3 red, plus the circles that are not a balance / not drawn) and **all part sunbursts** (soil, soil layers, land covers, groundwater + MODFLOW layers, runoff concentration, ET, potential ET, storage, snow/glacier, lakes/routing, water demand) — ported from `develop/Toolkit/check_waterbalance/watercycle.ipynb` (cells no 07-22) into `src/gui/utils/full_waterbalance.py`; a **month slider** (fixed above the scrolling page) sets the analysed period; a **gear** (top right) ticks which sunbursts are shown (impossible ones greyed, **Reset** = the default = all but `fwb.DEFAULT_OFF`, effective on **Apply** / **Done** only; stored `fullwaterbalance/hidden` + `/shown`); Backward / Forward per station, Save HTML / Save CSV — see `CWatM_GUI_Internals.md` |
| Help | CWatM GUI Documentation | — | Render `documentation/CWatM_GUI_Documentation.md` as markdown |
| Help | CWatM GUI Features | — | Render `documentation/CWatM_GUI_Features.md` (the user-facing feature tour) as markdown |
| Help | FAQ | — | Render `documentation/CWatM_GUI_FAQ.md` (common questions & troubleshooting) as markdown |
| Help | Writing plugins | — | Render `documentation/CWatM_GUI_Plugins.md` (the plugin author guide: folder, `plugin.json`, permissions, every `api` call, events, errors, rules, zip + install) as markdown. Hidden for a Beginner (`_beginner_hidden_actions`) |
| Help | Privacy policy | — | Render `documentation/CWatM_GUI_Privacy.md` (**draft**, awaiting IIASA review: Part A the application - what it stores locally and the connections it makes, Part B the optional CWatM account) in the same viewer; also linked from the login dialog and the account window (`show_account_privacy`). The Microsoft Store checklist is `documentation/CWatM_GUI_Store.md` |
| Help | CWatM Homepage | — | Open the CWatM website in the desktop browser |
| Help | CWatM GUI Forum | — | Below CWatM Homepage: opens the GUI's GitHub issues (`https://github.com/iiasa/CWatM_GUI/issues`) in the desktop browser - questions, problems, ideas |
| Info | About CWatM | — | About dialog |
| Info | World Map | — | Tooltip "Shows a world map with points where users applied CWatM". **Visible to everyone** (no login; hidden only with the account off). `world_map_window.py`: a zoomable folium EPSG:4326 map, basemap = Preferences ▸ Display ▸ Default openstreet map (WMS through the shared `osmtile://` handler, page `osmtile://worldmap/`), limited to **80°N–60°S** (beyond covered grey), first map area **1024×427 px** = −180…180° × 90°N…60°S at Leaflet zoom 1, then freely resizable; **maximise** button, **no Close/Refresh**. **CWatM runs** = blue circles of the anonymous run-location counts (`get_run_locations`, public route of the points service: one count per **0.5° cell**, no user, no date); the *User location* layer is not offered (`USER_LAYER = False`). Radius px = `4 + 3·√count` (area ∝ count), max 40; biggest drawn first; hover = count + lon/lat |
| Info | Leaderboard | — | **Only visible while logged in** to the CWatM account (`account_ui._update_account_button` toggles `self._leaderboard_action`). Opens `LeaderboardWindow` (`account_dialogs.py`): rank, name, country, **highest badge**, **points earned** (the ranking is by earned points — spending droplets or decay never costs rank) of the users who opted in (`get_leaderboard`), the viewer's own row (`is_me`) bold + highlighted, or a hint how to take part; Refresh |

- **Save locked while CWatM runs**: during a run all functionality stays available
  (so you can analyse, edit other tabs, etc.) — only **Save** is greyed out (the
  run uses the file on disk; **Save As** still works). `_set_tools_enabled(False)`
  greys just the Save button + File ▸ Save .ini action, re-enabled on
  finish/error/stop.
- **QAction/QMenu lifetime**: menus are kept referenced (`self._menus`) and the
  "Write output" state is mirrored to a plain bool so a stale QAction cannot crash a
  run; menu-touching code is guarded against `RuntimeError` (deleted C++ object).

### Preferences window (Configure ▸ Preferences…)
`src/gui/widgets/preferences_window.py` — `PreferencesWindow(QDialog)`, **modal**,
opened by **Configure ▸ Preferences…** (Ctrl+,) or the **⋮** button in the menu bar's
right corner (both call `main_window.open_preferences`). Layout: a **category list on
the left**, a **`QStackedWidget` page per category on the right**, **OK / Cancel /
Apply** below. Built fresh on every open, so it picks up the active theme (the usual
secondary-window rule); only the category list, the page frame and the headings are
styled from tokens (`_apply_style`) — the rest inherits the app palette so Normal keeps
its native look.

**Buffered apply — the invariant**: the controls hold a *copy* of the settings; nothing
changes until **Apply** or **OK**, and **Cancel** discards what has not been applied.
`_read_state()` reads the live values, `_from_widgets()` reads the dialled-in ones, and
`_apply()` pushes **only the keys that differ** from the last applied state (so a second
Apply does not re-fire a theme re-apply or a flopy warm-up). `_apply_one` routes every
key to the main window's **existing** handler (`_on_*_toggled`, `_set_theme_mode`,
`set_experience_level`, `_set_default_basemap`, `_set_animal`, `display_format.set_*`,
`run_ledger.set_*`) — **this window is a second face on the existing behaviour, never a
second implementation of it**. Adding a setting = one control + one `_read_state` /
`_to_widgets` / `_from_widgets` entry + one `_apply_one` branch.

| Page | Setting | Behaviour |
|------|---------|-----------|
| Output | Output box file | Custom output-box log file + **Browse…** (kept in memory, `_output_file_override`); empty = the default `<PathOut>/cwatm_out.txt`, shown as the field's placeholder |
| Output | Write output box | Writes the run log to that file (can slow down a run). Backed by the standalone `write_output_action` QAction — `run_controller` reads `.isChecked()` |
| Startup & Model | Load previous settings at start | Persisted `startup/load_previous`, default OFF; when ticked **every tab** of the last session is re-opened on the next startup (`tabs/files` + `tabs/active` → `open_files_in_tabs`; a pre-tabs session falls back to the most recently used file). Handled in `cwatm_gui.py main()` when no file is passed on the command line — a command-line file wins and opens a single tab |
| _(not exposed)_ | ~~Run model in separate process~~ | Not shown anywhere, but the functionality is kept: `run_subprocess_action` is created standalone in `_init_configure_state` (default ON, persisted `run/subprocess`) and still drives `_run_subprocess_enabled` (own OS process = real Stop, crash isolation). Add it to a Preferences page to expose it again |
| Display | Language | **English** (default) / Deutsch / Français / Español / Italiano / Magyar / Română / Srpski (Latin script) / Hrvatski / Slovenčina / Български / Čeština / Українська / 简体中文 (Simplified Chinese) — the language of menus, menu items, buttons, labels and tooltips; switches **live**, persisted `display/language` (`i18n.set_language`). The texts come from `translations/ui_strings_languages.csv` — see the GUI-language behavioral note |
| Display | Mode | Colour theme of the whole GUI: **Normal** (classic light) / **Dark Mode** / **Mikhail** (black + amber); switches live (the open dialog re-themes itself), persisted `display/theme` |
| Display | Show Header | Persisted `display/show_header`, default ON: show the top **banner** (CWatM icon + title + "The Community Water Model User Interface" + IIASA logo). Unticked hides it (`_banner_widget.setVisible(False)`) so everything below moves up (`_on_show_header_toggled`) |
| Display | Font of settingsfile | Family the **settings editor** renders with — a `QFontComboBox` filtered to the **monospaced** fonts (columns + the gutter's fixed-width digits), persisted `editor/font_family`. Empty (the default) = the built-in fallback chain of `_editor_style()` (`'SF Mono', 'Monaco', 'Inconsolata', 'Roboto Mono', 'Consolas', monospace` — Consolas on Windows), so an untouched install renders exactly as before; a chosen family is put **in front of** that chain (`main_window._editor_font_css`). The box opens on the family actually rendered (`main_window.editor_font_family()` → the persisted choice, else `fontInfo().family()`), and `_select_font` inserts that family if the monospaced filter does not list it, so the box can never show a different font than the editor uses |
| Display | Font size of settingsfile | Size of the settings editor in **px**, 6–32, persisted `editor/font_size` (default 13). The **same** setting as the **Font+ / Font-** buttons right of *Down* — both go through `main_window._set_editor_font_size`, and the dialog reads the live value when it opens, so the two can never drift |
| Display | Show decimals | How many decimals numeric values show throughout all displays (default 3, range 0–12), persisted `display/decimals` |
| Display | Initial map transparency | The **start** value (0–100 %) of the transparency slider the **NetCDF** and **Show Basin** viewers open with, default 100, persisted `display/transparency` |
| Display | Default openstreet map | Default basemap for **Show Basin** (and the NetCDF window) — its EPSG:4326 WMS layers (**Terrain dark** / OSM / Topographic / Terrain / Dark), persisted `basin/default_basemap`. **Terrain dark** is the key `SRTM30-Colored-Hillshade:dark`: the Terrain layer with the page's dark CSS filter (`invert(1) hue-rotate(180deg)`, `basin_viewer2.DARK_TERRAIN_CSS`, a tile layer `className`), and for the small map's picture the same transform in numpy (`mask_preview.darken_terrain`); the WMS request always carries the part before the colon. The list is `preferences_window.BASEMAPS`, kept in sync with `basin_viewer2._B2_PROVIDERS`; an old XYZ key migrates to `OSM-WMS` (`_saved_basemap`) |
| Display | Map background of the small map | Persisted `display/preview_basemap` (key unchanged), **default OFF** (new design only): draws the **same background Show Basin opens with** (Preferences ▸ Display ▸ Default openstreet map: OSM / Topographic / Terrain / Dark - `main_window._preview_layer`; until the user picks one the default is **Terrain dark in a dark theme**, OSM in Normal - `theme.default_basemap`, also for Show Basin and the other map windows that read it) behind the small mask picture (one WMS GetMap from `ows.terrestris.de`, `basin_viewer.wms_picture(extent, layer=…)`, loaded in a `PreviewImageLoader` thread, cached in the per-user WMS cache, re-fetched when the default map changes). The basin is then drawn at 45 % over it in the theme's basin colour (`MaskPreview.BASIN_COLOURS`: blue in Normal, light blue in Dark, orange in Mikhail; the legend square too), the gauges as its red pins, and the picture takes in a little land around the basin (`pad` 0.3, so the basin fills it), so it reads as a thumbnail of Show Basin. Only for a geographic lon/lat mask (`basin_viewer.geographic_extent`). **It tells the map server roughly where the basin is**, so it is opt-in and named in the privacy notice (Part A, map servers) |
| Display | Select animal | The animal on the live discharge sparkline: the **images in `assets/ani`** (Trout · Catfish · Clownfish · Salmon (Jessi) · Otter · Beaver · Octopus (Carla) · Bottle · Mole — the reward for the first coupled-MODFLOW run), each with its picture, plus a **64 px preview** of the selected one (`_show_animal_preview`) — **only the animals bought in the Shop** are listed (all with the animal Cheat) (`owned_animals`; all of them with the account switched off); none bought → the box reads "None – buy one in the Shop" and the sparkline shows only the plain dot (`set_animal(None)`). Persisted `display/animal`; what is shown is `main_window.effective_animal()` — the chosen one if owned, else the first owned one, else none — re-applied on every status change (`_refresh_animal`), so the stored choice comes back once bought. Edit the `ANIMALS` registry **and** `account_shop.ANIMAL_CODES` (+ the server's `shop_items`) to change the set |
| Editor & Dates | Skill of user | **Beginner / Advanced / Expert** — how much of the settings file **and of the menus** is shown (hides the sections, and for Beginner the advanced menu entries, the level may not see). In sync with the colour-coded level button right of the editor's `Font-` button; persisted `editor/level`, default Expert (see the Skill of User behavioral note). **Greyed out** unless a level beyond Beginner is owned (bought in the Shop) or the Cheat tick (Account page) is ticked |
| Editor & Dates | Web-style date picker | Persisted `display/date_picker_web`, default ON: Start/Spin/End dates picked via a 📅 button + frameless shadowed calendar popup; unticked = classic `QDateEdit` drop-down calendar (see the Date calendar popups behavioral note) |
| Editor & Dates | Date timeline | Persisted `display/date_timeline`, default ON: show the three-handle **Start/Spin/End timeline** below the date fields — drag a handle (or click the track to jump the nearest one) to set the date; the light band behind the track is the meteo-forcing coverage |
| Editor & Dates | Use Tabs | Persisted `editor/use_tabs`, default ON: show the **settings-file tab bar**, so several settings files can be open at once. Only ever shown in the **Expert** level (`tabs_enabled` = the tick **and** Expert); unticking hides just the chrome, never the open tabs' content (`_on_use_tabs_toggled` → `update_tabs_visible`) — see the Settings-file tabs note |
| Editor & Dates | Bookmark Change | Persisted `editor/bookmark_change`; when ticked a changed settings line is **auto-bookmarked** — but skipped if a bookmark already sits 1 or 2 lines above/below it |
| Editor & Dates | PNG dpi | Resolution of **Save PNG** in the Analyse windows, 50–1200, default **150**, persisted `display/png_dpi` (`display_format.get_png_dpi`). Save PNG = a button left of Save HTML (Watercycle, Flow Diagram + Chord / Mean Weekly Fluxes / Annual bars, Flow duration, Flow regime) or File ▸ Save PNG (Timeseries, NetCDF); **not** in Full Waterbalance. Plotly pages render through `Plotly.toImage` at `scale = dpi / 96` (`src/gui/utils/png_export.py`, no kaleido; the data URL is read back in 1 MB pieces - a multi-MB `runJavaScript` result comes back empty); the NetCDF map is saved as shown on screen, the dpi only in the PNG header |
| Run History | Run history folder | The general folder where the **Journal of Runs** (`run_ledger.json`) is stored + **Browse…** (`history/folder`, default `%LOCALAPPDATA%/CWatM_GUI`); a path that is not an existing directory is ignored |
| Run History | Run history retention | How many days of runs to keep in the Journal of Runs, `history/retention_days`, default 60; **0 shows as "keep forever"** (`setSpecialValueText`) |
| Account | Stay logged in on this computer | Persisted `account/remember`, default ON: the CWatM account login is kept (refresh token in the OS keyring) and restored in the background at start. Unticked = the stored login is dropped at once (`_set_account_remember`, same setting as the login dialog's tick). The page also shows the login state |
| Account | Count my full CWatM runs (earn points) | Persisted `account/count_runs`, default ON: while logged in, every successful main run / Windowed Run / Batch scenario is reported to the account (`AccountMixin._on_run_recorded`) — 1 point, badges as points add up; the result is noted in the output box + status bar |
| Account | Show me on the leaderboard | **One setting with the account window's leaderboard tick** (the profile's `show_on_leaderboard`, kept by the points service): both read it through `AccountMixin.account_show_on_leaderboard` and save through `_set_show_on_leaderboard` / the window's Save changes, and an open account window refills after a profile change (`_refresh_account_window`). **Shown ticked until the user has saved a choice once** on this computer (`account/leaderboard_decided/<user>`, `account_leaderboard_decided`); opting in without a display name uses the Accelerator name. Enabled only while logged in |
| Account | ~~Cheat - you can use all animals~~ | **Hidden** (`cb_cheat_animals.setVisible(False)` — animals are bought in the Shop; the control and its plumbing stay, so showing it again is one line). **Session only — never persisted** (`main_window._cheat_animals`, `AccountMixin.cheat_animals`/`_set_cheat_animals`): ticked, `owned_animals()` returns every animal, so Display ▸ Select animal lists them all (refilled live on the tick, `_fill_animal_box`); unticked = only the bought ones. Applied before an animal chosen in the same Apply. Works logged out |
| Account | Reset MODFLOW reward (the mole) | A **button** (acts at once after a Yes/No question, not on Apply): `AccountMixin.reset_modflow_reward` clears the local reward notes and, logged in, calls the points service's **`reset_reward`** (removes only the caller's own *granted, 0-droplet* items of that reward), so the next successful coupled-MODFLOW run earns the mole again with its popup. No points change |
| CWatM Academy | Enable CWatM Academy | Persisted `academy/enabled`, default OFF: ticking opens **CWatM Academy** (the guided ten-level introduction, `academy_window.py`, also reached by the **CWatM Academy** menu-bar button left of Help) at once and at every start (`cwatm_gui._maybe_open_academy`) until turned off (`_on_academy_toggled`). The Academy sets the level to **Beginner** (the user can switch back afterwards). ****It can only be started while logged in** (`main_window.open_academy` - the funnel of the menu-bar button, this tick and the start-up auto-open - checks `levels_unlocked()`; a stored login still being restored counts, account switched off = open): otherwise a Yes/No box says so and offers the login (`_explain_academy_login`) and the Academy does not open. Inside, from Level 4 on it needs a login too** (`academy_window.LOGIN_LEVEL`, `_needs_login` = `levels_unlocked()`, the plain login check - not the bought levels): selecting such a level shows a Yes/No window offering the login (`_explain_login_needed`) and its button reads *Log in to continue*; a login-state refresh re-shows the level quietly (`_refreshing`). **Level 1's Field Test** (`academy_field_test.BasinFieldTestWindow`) asks for the outlet of a random basin of all 100 largest in `assets/academy_biggest_basins.csv` (*Another basin* redraws), graded against the basin's **4 biggest upstream cells** computed from the 30' ups grid (`target_cells`, best-first upstream from the listed outlet), framed off-centre (`view_bounds`). It keeps a **score** (top right *Points: n*, then *Highscore: n XY*, then *Your best: n*): **+1000** the first time a basin is found, **minus the km** (`miss_penalty`) of every wrong click before that, **−500** (`SKIP_PENALTY`) for *Another basin* while the shown basin is not found yet; from **5000 points** (`GLOBAL_VIEW_POINTS`) a new basin is shown on the **whole world map** (`GLOBAL_VIEW`), not framed - zoomed out only until the world fits the window **once** (JS `worldOnceZoom` = the min zoom, so nothing repeats left/right). **End test** (always enabled) shows a statistics window (`show_end_statistics`, modal - tests must answer it: level, points, basins found/failed, wrong clicks, biggest discrepancy km, own best + record, the Field Test badge) and closes; ≥ 1 basin found emits `passed` (Academy Level 1 done). A miss costs the km but **at most 1000, then 500, then 250** per basin (`capped_penalty`, `PENALTY_CAPS`); a found basin is drawn on the map **under** the upstream overlay (JS `showBasin`). The window has a **maximize** button. From **10000 points** the game changes for the rest of the window (**Level 2** / shape mode, `SHAPE_MODE_POINTS`, latched - falling below does not go back), announced by a modal *"Level 2 - Congratulations"* box with the Danube's basin map (`show_level2_message`, modal - tests must answer it), then straight to a Level 2 basin: one of the **50 biggest** (`LEVEL2_POOL`; all 100 from **20000 points**, `LEVEL2_ALL_POINTS`), its **shape** is shown without its name (`basin_shape_image(values=)`: the bigger rivers - ≥ 1 % of the outlet's area, `RIVER_SHARE` - in blue, every other cell solid orange `BASIN_ORANGE`; a found basin is painted the same orange on the map, ups on top), the view is framed on the outlet like Level 1's start but **2.5× wider** (`view_bounds(scale=LEVEL2_ZOOM_OUT)`), and from **15000 points** (`LEVEL2_GLOBAL_POINTS`) the whole world like the end of Level 1 (`GLOBAL_VIEW`; bounds go to JS through `_view_js` - plain floats, since a numpy-2 repr `np.float64(…)` is a JS syntax error and silently skipped the zoom), a click **anywhere inside** it is +1000 and a miss costs the km to the nearest basin cell (capped as above). The basin is rebuilt from the ups grid alone (`basin_cells`: from the outlet up, each cell takes the subset of smaller neighbours whose areas leave a valid own land area - 98 of the 100 basins within 5 % of their listed size; cell area = sphere formula × 1.0022, the grid's own convention). **Highscore** = the record of **all users** with its holder's initials (the points service's one record file, **no user in it**; `get_field_test_record`, public). Beating it while logged in asks once per window for **2–3 letters of initials** (`ask_initials`, modal - tests must answer it) and sends them (`field_test_submit_score(score, initials)`, the service keeps the greater under its lock); logged out it cannot be claimed (the status line says to log in). **Your best** = the service's own best (`get_field_test_highscore`) while logged in, else QSettings `academy/field_test_highscore` (via `academy_field_test._settings`, which tests redirect - that constructor ignores `setDefaultFormat`) - never merged; no points. **Level 1 done before** → *Completed ✓ - do it again* opens the Field Test **directly** (`AcademyWindow._replay_level1`), skipping the load prompt, outlet map, guide and briefing |
| CWatM Academy | Link CWatM Academy to your login | Persisted `academy/link_login`, default ON (`_set_academy_link`). While ticked **and logged in**, the Academy's progress is kept by the points service (the status' `profile.academy_completed`), so it continues on any computer, and every finished level earns **5 points** (`academy_complete_level`; a level pays once, ever; Start Over → `academy_reset` clears the progress, not the points). `academy_progress` asks its registered remote (`AccountMixin.academy_remote_*`) and falls back to the local `academy/completed` list when logged out or unlinked — the two are **never merged**, so local progress cannot land in someone else's account. An open Academy window re-reads the progress on every login-state change (`refresh_progress`) |

| Claude | Allow Claude to control the CWatM GUI | Persisted `claude/enabled`, default **OFF**: starts the local control server (`ClaudeControlMixin._set_claude_control` → `control_server.ControlServer`) that the CWatM MCP server connects to — see *Claude control* below |
| Claude | Start the CWatM GUI when Claude needs it | Persisted `claude/autostart`, default OFF, enabled only with the tick above: written to `control_settings.json` for the MCP bridge, which then starts the GUI when it is not running (else Claude is told it is not running) |
| Claude | Add to Claude Desktop · Add to Claude Code · Copy configuration | **Buttons** (act at once, like *Reset MODFLOW reward*): merge the `cwatm` server into every `claude_desktop_config.json` found (a `.bak` copy first; `control_tools.merge_desktop_config` keeps every other key), run `claude mcp add --scope user cwatm -- <bridge>` (the line goes to the clipboard when `claude` is not found), or copy both to the clipboard. The bridge command is `control_tools.bridge_command()` |

**Startup**: `menu_builder._init_configure_state()` (called while the menu bar is built)
restores the settings that need an action *before* the Preferences window is ever
opened — the two standalone QActions above, plus `_on_load_previous_toggled`
and `_on_bookmark_change_toggled` (applies to
the editor). The rest is already restored where it is used: the banner, date picker and
timeline in `create_gui`, decimals/transparency in `__init__`, the sparkline animal in
`discharge_sparkline` itself.

### Behavioral notes
- **Full view on start**: the main window always opens **maximized**
  (`Qt.WindowMaximized`) regardless of screen size — unless the environment variable
  **`CWATM_GUI_NO_MAXIMIZE`** is set, which starts it windowed. That exists for
  **remote X displays** (Xming/X2Go/VNC): a maximized window is a desktop-sized backing
  store on the X server, and when that server runs out the window simply disappears.
- **Load by drag & drop / command line**: dropping a `.ini`/`.txt` file onto the
  main window loads it — **either side**, the left panel or the settings editor itself
  (`SettingsEditor.fileDropped`, its own `dragEnterEvent`/`dropEvent` override);
  `CWatM_GUI.exe <settings.ini>` (or
  `python cwatm_gui.py <settings.ini>`) loads the file at startup — enables Windows
  file association / "Open with".
- **Elapsed / remaining time**: shown **inside the progress-clock face** below the
  percentage (`ProgressClock.set_time_lines`; clock diameter 110–220 px, sized
  with the run button / output box / sparkline from the screen height so the
  left column fits a laptop screen — see the vertical-budget note in
  `create_run_cwatm_button`) as two
  lines `elapsed h:mm:ss` / `remaining ~h:mm:ss` (linear estimate from the
  completed fraction), frozen as `run time` / `failed after` / `stopped after`
  when the run ends (`run_controller._update_run_time_label`). A 1-second QTimer keeps
  "elapsed" ticking between timesteps; progress reaches the GUI through the
  worker's `progress` signal — `cwatm_worker.py` hands the model a proxy
  (`_GuiWindowProxy` / `_ProgressClockProxy`) whose `progress_clock.setValue`
  re-emits that signal, so the model-side hook never touches a widget
  cross-thread.
- **Changed-fields hint**: a blue label right of RUN CWATM lists which fields
  (Start/Spin/End Date, PathOut, MaskMap, Gauges) differ from the loaded/saved file
  — a hint that the run uses the new values. Baseline captured on load/save
  (`_capture_field_baseline` via `_mark_clean`).
- **Settings-file tabs** (optional, **Expert only**): several settings files open at
  once, one per **tab** below the button row (`src/gui/components/tab_manager.py`,
  `SettingsTabsMixin`). Shown when **Preferences > Editor & Dates > Use Tabs** is ticked
  (persisted `editor/use_tabs`, **default ON**) **and** the level is **Expert**
  (`tabs_enabled()` / `update_tabs_visible()`). Hiding them hides **only the chrome** -
  open tabs keep their content, so switching the option off and on never loses work.
  Each tab owns its own editor page, so undo/bookmarks/folds/marks are per tab by
  construction. Three invariants:
  **(1) The active tab is the application state** - a switch re-points `text_area` /
  `file_manager.current_file_path` / `original_content` / `_clean_content` / the mask
  cache and refreshes the left panel the way a load does, so every feature that reads
  `file_manager.get_current_file_path()` (RUN CWATM, Compare, Excel, Check Data, Show
  Basin, Output Explorer) follows the active tab **without knowing tabs exist**.
  **(2) One file, one tab** (`guard_duplicate_file` / `same_file`): the same file in two
  tabs would mean two independent copies of the text, the second Save silently
  discarding the first tab's work - so a load of an already-open file switches to the
  tab that has it, and Save As onto another tab's file is refused.
  **(3) Global settings fan out to every tab** - theme (`_retheme`), editor font + size
  (`_restyle_all_editors`), the level's locked sections (`_apply_experience_level`) and
  Bookmark-Change.
  **Exit prompts once per dirty tab** (`confirm_all_tabs_saved`). The open files + the
  active one are persisted (`tabs/files`, `tabs/active`) and **Load previous settings at
  start reopens them all** (a file on the command line still wins and opens a single
  tab). The `+` tab, the hover close button, the right-click menu (*Delete Tab* / *Copy
  Tab* / *Compare* / *Run CWatM* / *Link scrolling*) and the switch-time flush
  rules are in
  `CWatM_GUI_Internals.md`
- **Plain-text editor**: the settings editor is a `SettingsEditor`
  (`QPlainTextEdit` + `IniHighlighter` syntax highlighting —
  `src/gui/widgets/settings_editor.py`); the document **is** the settings file at
  all times, saving is `toPlainText()`. **Folding** hides a section's blocks
  (`QTextBlock.setVisible(False)`) without removing them — folded sections are
  still saved/searched, and Find/Replace/jump-to-bottom auto-unfold a hit inside
  a folded section (`reveal_cursor`). Fold a section by **double-clicking its
  `[SECTION]` header** or clicking the ▾/▸ marker in the gutter.
- **Skill of User / experience level (Beginner / Advanced / Expert)**: a
  **colour-coded button** right of the editor's `Font-` button cycles
  Beginner → Advanced → Expert → Beginner (`cycle_experience_level` /
  `set_experience_level`, persisted `editor/level`, default **Expert**). It is
  mirrored by **Preferences ▸ Editor & Dates ▸ Skill of user** (a combo box,
  tooltip "The skill of the user determines how much of the settingsfile is
  presented"); the dialog reads the level when it opens and applies it through
  `set_experience_level`, so the two cannot drift. The button's background is the level colour at **50%
  opacity** (`_LEVEL_COLORS`, `_level_button_style`). **Advanced / Expert are bought
  in the Shop** (see *The Shop* below): `_preferred_level` is the persisted choice,
  `_experience_level` the level **in effect** = `_effective_level()` — the preferred
  level if `AccountMixin.level_allowed(level)`, else the highest allowed level below it
  (preferred Expert, only Advanced owned → Advanced). `level_allowed` = Beginner always;
  Advanced/Expert when **owned** (`owned_items()`: logged in → the status' purchases;
  `restoring`/`offline` → the cached copy; logged out → nothing), when the session's
  **Cheat** tick is on, or with the account switched off (everything open).
  `_refresh_experience_level` re-derives it on every login-state, status and Cheat
  change (called from `_update_account_button`). A level that is not owned — level
  button or `set_experience_level` — is explained by `_explain_level_lock(level)`,
  which always names **both** ways out (the Shop and the Cheat tick; logged out it
  also offers the login); the level button then cycles on to Beginner. The
  Preferences combo is enabled when a level beyond Beginner is allowed **or** the
  Cheat tick is ticked (`_sync_level_box`, live). `levels_unlocked()` still means "a
  login is in place" — only the CWatM Academy's Level-4 rule uses it. Beginner light **green**,
  Advanced light **blue**, Expert **gray** (kept out of `_nav_buttons` so a
  theme switch does not overwrite it; re-applied in `_retheme`). Each level
  decides which `[SECTION]`s are **shown**; every other section is **fully
  hidden** — both the `[SECTION]` header line and its content blocks are made
  invisible (still saved via `toPlainText()` / searched, just not displayed) and
  **non-unfoldable** (double-click / gutter click / Find-reveal / Unfold All all
  skip it). **Beginner** shows `[FILE_PATHS]`, `[MASK_OUTLET]`,
  `[TIME-RELATED_CONSTANTS]`, `[OUTPUT]`; **Advanced** adds `[OPTIONS]`,
  `[INITITIAL CONDITIONS]`, `[METEO]`, `[EVAPORATION]`; **Expert** shows
  everything (the pre-existing behaviour).
  **The level also hides menu entries** (`menu_builder._beginner_hidden_actions` /
  `_apply_menu_level`, run when the menus are built and from `set_experience_level`):
  a **Beginner** does not see Tools ▸ *Add output Watercycle* · *Add output WaterBalance* ·
  *Change Options* · *Excel Crops/Reservoirs* · *Check Data* · *Restore settingsfile* ·
  *Journal of Runs*, RUN CWATM ▸ *Windowed Run CWatM* · *Batch Run…*, Analyse ▸
  *Flow Diagram* · *Full Waterbalance*, nor **Configure ▸ Plugins…** and the **Plugins**
  menu (`plugin_menus._update_plugin_menus_visibility`, called by `_apply_menu_level`);
  Advanced and Expert see those. **Analyse ▸ Watercycle is the one exception** — visible at every
  level, because CWatM Academy's Level 2 (Running CWatM) sends a Beginner there
  directly to read their own run's water balance (Tools ▸ *Add output Watercycle*, a
  setup/config action rather than that lesson's own step, still hides as normal). The reverse list
  (`_expert_only_actions`) is shown to **Expert alone**: Settings ▸ *Compare Tab*,
  which works on the (Expert-only) settings-file tabs, and RUN CWATM ▸ *Create batch*
  — both hidden **and** disabled below Expert (Compare Tab because an invisible
  QAction would still answer its F8 shortcut; Create batch by the same pattern, as
  an Expert-level power tool). A **section header** whose
  items are all hidden is hidden with it (`_section_headers`, filled by
  `_add_menu_section`), so no title is left standing with nothing under it. Driven by
  `main_window._apply_experience_level` (`_LEVEL_ALLOWED`) →
  `SettingsEditor.set_locked_sections(names)` (hides locked sections;
  `apply_folds` / `unfold_all` / `set_content_preserving` all skip locked
  sections so `_folded` stays the user's own fold set); the locked set is
  **recomputed from the current section list after every file load**, so it
  stays correct across files.
- **Editor extras**: a **line-number gutter** showing **file line numbers**
  (numbers jump across a folded section) plus the ▾/▸ fold markers
  (`src/gui/widgets/line_number_gutter.py`; its font follows the editor's —
  `_gutter_font()` shrinks the **pixel** size, because the editor's font comes
  from a stylesheet in px and its `pointSizeF()` is therefore -1; capped at 16 px
  so a long line number cannot run into the fold marker in the fixed 62 px
  width), and **hover
  tooltips**: hovering a CWatM variable name (e.g. `discharge`) shows its
  long_name / unit / description from `cwatm/metaNetcdf.xml` (cached in
  `src/gui/utils/meta_netcdf.py`, shared with both Analyse windows).
- **Bookmarks**: Settings ▸ Toggle Bookmark (Ctrl+F2) — or **clicking a line's
  number in the gutter** (section-header rows keep their fold-toggle instead) —
  marks the editor's current line with an **orange dot** in the gutter; F2 /
  Shift+F2 jump to the next / previous bookmark (wrapping, auto-unfolding a hit
  inside a folded section); Ctrl+Shift+F2 clears all. Stored as
  `QTextBlockUserData` (`_BlockMarks` in `settings_editor.py`), so they
  survive same-line edits (including left-window field auto-apply); a
  line-count-changing programmatic replace or a file load clears them.
- **Changed-line highlight**: every line that differs from the last loaded/saved
  file content gets a **light-blue background** (`#dcecff`) — computed ~120 ms
  after an edit by difflib against the `_saved_text` baseline and applied as
  `ExtraSelection`s (FullWidthSelection). Cleared by Save/Save As
  (`mark_saved()`) and on load (`load_text()`); works for editor typing and
  left-window field changes alike.
- **Bookmark Change / Goto last change**: Preferences ▸ Editor & Dates ▸ **Bookmark Change** (persisted
  `editor/bookmark_change`) toggles `SettingsEditor._auto_bookmark_changed`; when on,
  `_recompute_change_highlights` (the same debounced diff that drives the blue
  highlight) auto-bookmarks each changed row via `_auto_bookmark_changed_rows`, which
  **skips a row if a bookmark already sits ±1 or ±2 lines away** (so adjacent changes
  collapse to one mark). Turning it on bookmarks the already-changed lines.
  Settings ▸ **Goto last change** (F5) → `SettingsEditor.goto_last_change`: jumps to
  the block of the most recent edit (tracked via the document's `contentsChange`
  signal, reset to "none" on load), falling back to the bottom-most line that differs
  from `_saved_text` when no edit has been recorded.
- **Duplicate-key highlight**: lines whose keyword appears more than once are
  drawn a **strong red** (`duplicate_line`, `#ff8f8f` in the normal theme — visibly
  stronger than the Check-settingsfile missing-file red so the two are
  distinguishable; wins over both the changed-line blue and the missing-file red).
  Matches CWatM's parsing (`configuration.py`): `out_*` keys are per-section
  (`outDir[sec]`/`outTss`), so those only count as duplicates **within the same
  section**; all other keys go into the flat `binding` dict, so a repeat
  **anywhere** silently overrides the earlier value and is flagged
  (`_duplicate_key_rows` in `settings_editor.py`). Note: the stock Morava
  settings legitimately shows the `PathSoil` pair red — it *is* a real override.
  Priority (later wins) in `_recompute_change_highlights`: changed-line blue <
  inactive-section/key missing file (`inactive_line`, dimmed orange — Check
  settingsfile, gating option off) <
  **wrong-extension** (`wrongext_line`, **light** orange — Check settingsfile: the file
  exists under a different raster extension; **no bookmark**, `set_wrongext_rows`) <
  Check-settingsfile missing (`error_line`, light red) < duplicate key
  (`duplicate_line`, strong red) < Compare-settings **diff** (`diff_line`, orange —
  `set_diff_rows`) < alignment **filler** (`filler_line`, light gray —
  `set_filler_rows`) < **current** jumped-to diff (`current_diff_line`, darker orange —
  `set_current_diff_rows`) < **edited-now-equal** (`matched_line`, lighter orange —
  `set_matched_rows`, a Compare-settings edit that made a line equal to the other side;
  cleared by the Save re-diff) < **Compare Tab** (`compare_line`, light green painted at
  **alpha 128** so the colour underneath still shows — `set_compare_rows`, Settings ▸
  Compare Tab / F8). The three `diff`/`filler`/`current_diff` levels are used only by
  the Compare settings window.
- **Date calendar popups**: the Start/Spin/End date fields use `CWatMCalendar`
  (`date_manager.py`, subclass of `QCalendarWidget` with a custom `paintCell`):
  selected day = filled accent circle, today = thin accent ring, the **other two
  date fields** shown as small dots (green = Start, orange = Spin, red = End;
  side by side when equal), and days **outside the meteo-forcing time coverage
  dimmed** — the coverage comes from `_forcing_time_range` (the same F4 semantic
  check) via `settings_check._forcing_range_for_calendar`, computed lazily on the
  first popup open and cached in `DateManager` until the next file load
  (`invalidate_forcing_range` in `set_dates_from_config`). All colours are theme
  tokens read at paint time; the popup chrome (nav bar, headers, no grid/week
  numbers) is styled by QSS in `DateManager.retheme()`. **Two picker styles**
  (Preferences ▸ Editor & Dates ▸ **Web-style date picker**, persisted `display/date_picker_web`,
  default ON): the fields are sized exactly to the date text
  (`setFixedWidth(sizeHint)` in `retheme`); *web-style* = a calendar button
  right of each field **carrying the field's handle colour** (background at 70%
  transparency, border + `_calendar_icon` glyph in the full colour —
  green/orange/red; the field's spin arrows are removed, `NoButtons`) opening a
  frameless, rounded, drop-shadowed popup (`_CalendarPopup`, `Qt.Popup` — closes
  on outside click/Esc = cancel; a click on a day only selects it, **OK** - or a double-click / Enter - sets the field; **«/»** in the header step a year, ‹/› a month, *Today* jumps to today); *classic* (unticked) =
  the `QDateEdit` with its drop-down arrow, but the arrow (and F4 / Alt+Down, and a click on the chip) opens the **same popup with OK** (`_ClassicDropDown` event filter), never Qt's own calendar, which takes a date on the first click. The header's year field (a click on the year) has no arrows (`NoButtons`; typing, wheel and arrow keys work). Both use
  the same `CWatMCalendar` cells; `set_web_picker` switches live. The three fields are **chips** (colour dot + name +
  date + calendar button; a click anywhere on a chip opens the popup) inside one rounded
  **card** (`QFrame#dateCard`) that also holds a **Days: n** summary and, below the chips,
  the **`DateTimeline`**. Inside the card a QSS reset zeroes the left panel's
  margin/padding, and the date edits keep `UpDownArrows` (hidden by a 0-width QSS
  sub-control) because `NoButtons` under a stylesheet leaves the inner line edit 1 px wide.
  Below the
  date row sits the **`DateTimeline`** (option 4, Preferences ▸ Editor & Dates ▸ **Date timeline**,
  `display/date_timeline`): a custom-painted three-handle timeline — green =
  Start, orange = Spin, red = End on an axis covering the dates + forcing
  range, forcing coverage as a light band (`changed_line` token), Start→End as
  two accent segments (Start→Spin dimmed = spin-up, Spin→End full = the run, each named under the bar when wide enough), a tick on today, year labels at the axis ends. The **date row,
  output box and timeline share one width** — all end at the right edge of the
  date row's last element (`_cap_output_box_width`, re-synced on resize and on
  a picker-mode switch). In the new design the **output box fills the blank space instead**: it ends where the small map ends (as wide as the left side's content), and with the map slid in it is as wide as the card (`_cap_output_box_width`). Dragging a
  handle writes the date into its field (fields stay the source of truth;
  `dateChanged` repaints the timeline), **clamped between its neighbours** so
  Start ≤ Spin ≤ End can never be violated by dragging; clicking the track
  jumps the nearest handle; the dragged handle shows its date above the track.
  The lazy forcing-coverage read is shared with the calendars
  (`refresh_forcing_range`, triggered on popup open or first timeline click).
- **Window geometry memory**: the Timeseries, NetCDF and Basin windows remember
  their size/position across sessions (QSettings `geometry/<key>`, keys
  `timeseries`, `timeseries_point`, `netcdf`, `basin` —
  `src/gui/utils/window_geometry.py`); on first open they use the default
  placement (NetCDF left of centre, its point-timeseries right of centre).
- **Screen-relative default sizes**: every secondary window's hardcoded
  `.resize(W, H)` default goes through `window_geometry.scaled_default_size(widget,
  base_w, base_h)` — a pure function (not part of the geometry-memory mixin, since
  several windows using it, e.g. Check Data, Preferences, ad-hoc `QDialog` sub-dialogs,
  don't use that mixin) that scales the base size by the widget's screen's **logical**
  pixel size against a 1920×1080 reference (clamped 0.55×–1.35×) — logical pixels
  because Qt/Windows don't reliably report physical screen size, especially over RDP,
  and logical pixels already account for the OS's per-monitor scaling. So a 15" laptop
  opens smaller default windows than an 18" screen; a window with saved geometry
  (above) ignores this and restores the saved size instead.
- **Save HTML**: both Analyse windows have a **Save HTML** button that saves the
  current self-contained Plotly plot (plotly.js inlined) to a user-chosen `.html`;
  the dialog suggests the resolved **PathOut** directory
  (`analysis_timeseries.resolved_pathout_dir`, walks the widget parent chain to
  the main window).
- **Global display decimals**: `src/gui/utils/display_format.py` holds one setting
  (`get_decimals`/`set_decimals`/`fmt`/`spec`, default 3) driving how many decimals
  numeric values show across the GUI (live discharge, the basin viewer's click
  read-out **lat/lon + area** and marker-tooltip coordinates, and the NetCDF
  **cell-value and lon/lat hovers** + point labels). Set via **Preferences ▸ Display ▸
  Show Decimals**, restored from `QSettings` at startup. Coordinates written back
  into the settings file (gauge / mask copy) keep their fixed 4-decimal precision -
  that is data serialisation, not a display. Newly opened displays pick up the
  current value; on-the-fly read-outs update immediately.
- **Global initial transparency**: the same `display_format.py` also holds
  `get_transparency`/`set_transparency` (0–100, default 100) — the **start value** of
  the transparency slider in the **NetCDF** and **Show Basin** viewers (read in their
  `__init__`, so each newly opened window opens at that transparency; changing it later
  via the slider is per-window). Set via **Preferences ▸ Display ▸ Transparency**, restored from
  `QSettings` (`display/transparency`) at startup.
- **Analyse window placement**: the **NetCDF** window opens shifted a bit **left** of
  the screen centre; the **Timeseries** window spawned from *NetCDF ▸ Display
  timeserie* opens a bit **right** of centre (via `_position_offset` in
  `analysis_netcdf.py`) so the map and its point plot sit side by side.
- **Auto-apply of field changes**: changing Start/Spin/End Date, PathOut, or MaskMap
  updates the in-memory settings content (and the editor view) automatically after a
  ~500 ms debounce — **without saving to disk**. Save / Run flush any pending change
  first.
- **Undo / redo covers field changes too**: every programmatic edit
  (`SettingsEditor.set_content_preserving`) is a single undoable step — even a
  line-count-changing one (it uses a select-all + insert inside one edit block, never
  `setPlainText`, so the undo stack is preserved). `SettingsEditor` overrides
  `undo`/`redo` (and handles Ctrl+Z/Ctrl+Y in `keyPressEvent`, since QPlainTextEdit's
  built-in key handling bypasses the public slots) and emits `undoRedoPerformed`; the
  main window's `_sync_fields_from_editor` then re-derives the Date/PathOut/MaskMap/
  Gauges **widgets** from the reverted text (they would otherwise stay stale and
  re-poison `_live_content` / the next save), recomputes the Save-dirty colour vs the
  `_clean_content` snapshot (taken at load/save in `_mark_clean`), and re-runs the
  gauge-in-mask check. Loading/reloading a file still uses `setPlainText`, which
  intentionally clears the undo stack (no undo across a load).
- **Unsaved-changes indicator**: the **Save** and **Save As** buttons turn light blue
  when there are unsaved edits (editor text or field changes) and return to normal
  after a save or load (`_set_save_dirty`). The same dirty state drives the Exit prompt.
- **Title label**: the settings `Title` value is shown right of the "Loaded: …"
  label in the same colour (green on load, blue on Save As).
- **Output box**: the CWatM output area is a **read-only `QPlainTextEdit`**
  (appends are O(1); scrollback capped at **5000 lines** via `maximumBlockCount`),
  left-aligned with the progress clock centred/left **below** it. Its text is
  selectable and copyable (Ctrl+C, or right-click → standard menu + "Copy all
  output"). Errors appear in dark red; auto-scrolls only when already at the bottom.
  Its scrollbars are the **blue rounded** theme-token style (`accent` handle,
  `surface_bg` groove, radius 6) — the same look as the settings editor's, set in
  `_output_box_style` (vertical **and** horizontal).
- **Live progress line**: per-timestep "date + discharge" output (printed by CWatM
  with a leading `\r`) overwrites a single line in place instead of accumulating,
  mirroring the console.
- **Live discharge sparkline**: a small custom-painted widget
  (`src/gui/widgets/discharge_sparkline.py`, no Plotly/WebEngine — off the
  fast-startup budget) sits **right of the progress clock** and plots the discharge
  value as the run streams. Fed from the **same** `\r` progress line the output box
  overwrites — `output_box.append_to_cwatminfo` parses the `<timestep> <date>
  <discharge>` line (`parse_progress`: date `dd/mm/yyyy`, discharge = last token) and
  calls `discharge_sparkline.add_from_progress_line`; cleared at the start of every run
  (`run_controller.run_cwatm`). Shows a **rolling ~3-month window** (`_WINDOW`, 92 days
  by date; falls back to a point cap when dates are absent) and **fades out towards the
  left** — each segment's opacity is `255 * frac**_FADE_GAMMA` where `frac` is its
  **horizontal position** (0 = left edge → fully transparent, 1 = right = newest →
  opaque; `_FADE_GAMMA` 1.5 biases the fade so the trace dissolves before the clock
  rather than butting up against it). Bare trace + latest-point
  marker only (no frame, title, or corner read-outs); reads theme tokens at paint time
  (repainted by `_retheme`). The newest-point marker is usually a dot, but a slow random
  timer (`_tick_animal`, ~8%/0.6 s to appear, ~20%/tick to leave so it lingers ~3 s)
  occasionally turns it into a small **animal cameo** (`_draw_animal`, size 15) tilted to
  the local slope and facing forward in time — a playful touch, live sparkline only.
  Switches at the top of `discharge_sparkline.py`: `USE_IMAGE_ANIMALS = True` (the
  standard; no Preferences control) makes the selectable animals the images in
  `assets/ani/` (`<name>.png` → `<Name>`, `<name>_<N>x<N>.png` → `<Name>` / `<Name>
  <N>x<N>`, scanned by `image_animals()`; own spec line; drawn at
  `_ANIMAL_LOOK_IMAGE` whatever the resolution) instead of the emoji `ANIMALS` — the
  emoji path is kept, `False` restores it. Image name → Shop code is
  `account_shop.ANIMAL_CODES` (`ANIMAL_NAMES` the reverse; the old emoji names map to
  the same codes). `animals_always = True` shows the animal as the newest-point marker
  all the time; `False` = only now and then. `_ANIMAL_LOOK_EMOJI` / `_ANIMAL_LOOK_IMAGE`
  = (half size, shift) per mode, `_ANIMAL_KEEP_INSIDE = False`. The
  animal is chosen in **Preferences ▸ Display ▸ Select animal** (the Shop animals,
  `ANIMALS` registry + `display/animal`; `set_animal` applies it live).
- **New design**: the redesign (all three themes since `theme.NEW_DESIGN_THEMES = ("normal", "dark", "mikhail")`; removing a theme from that tuple is the way back to its previous look, every helper then returns its fallback) — Inter type, the three dates in **one box** (three rows separated by thin lines, `QFrame#dateGroup`) inside the card, the names given one width (`DateManager._align_names`) so the dates start in one column in every language, the timeline's spin-up/run segments, the Accelerator window's card style, the **Excel** row (path of `Excel_settings_file` + *Open* → the Excel editor; shown only when the file has that key; same auto-apply as PathOut/MaskMap/Gauges) and the small **mask picture** beside the path fields (`widgets/mask_preview.py`: the cached mask context's basin, cropped + max-pooled by `basin_viewer.mask_preview_image`, gauges as dots by `mask_preview_points`, a click opens Show Basin; it sits **beside the date chips** in `main_window.date_card_outer` (no frame around the block; the only rounded frame is the map's own, around the picture and its Area / Days strip), and the **MaskMap, Gauges, PathOut and Excel rows sit under the chips**, so the map beside it is as tall as all of that (`_arrange_basin_fields` moves the row holders and is re-run on a theme switch; other themes keep the column PathOut, MaskMap, Gauges, Excel), **as tall as the card**, with a strip under the picture: the basin's **Area** and the run's **Days** (`MaskPreview.set_days`, fed by `DateManager.days_listener`; no *Days* label in the card any more) and a legend (green = basin, red dot = gauge); the **Length** (`basin_viewer.mask_preview_stats`: the sum of the cell areas on a sphere, and the longest distance across the basin; geographic masks only) is in the tooltip, `~` marks an approximate basin there; the map **slides in and out**: a slim handle `‹` / `›` (`map_handle`) at its left edge animates the container `map_slider`'s width to 0 (`_set_map_collapsed`; **not remembered** - the map is shown at every start; `_apply_map_dock` re-applies it on a theme switch), and the **left side decides its own width**: in the new design `_fit_left_panel` bounds the left container to exactly what its content needs (a maximum width of the layout's minimum + 24 px, at most 60 % of the screen), with the map slid out or in (the container follows the slide frame by frame - `_follow_map_slide` - so the editor's edge and the grip move with the map; `_resize_left_for_map` refits at the end), so the settings editor gets every pixel the left side does not need (the splitter grip stays: dragging it makes the width the user's own - `_left_user_sized` - until the map is slid in or out, which fits it to the content again; what must **not** widen it: the *Loaded: file / Title* and working-directory lines may be cut short, minimum width 1, full text in the tooltip, and the discharge trace's minimum width is 100 px in the new design); the picture is scaled to **fill** its area but **never so far that a part of the basin is cut off**, centred on the basin (`mask_preview.picture_rect`); without a buildable mask it draws an **approximate** basin from the Academy's bundled 30 arcmin ups grid for the outlet — the MaskMap when it is one `lon lat` pair, else the first gauge — `_approximate_basin_context`; an empty frame says *No map* when there is no outlet). In the new design the three date chips are **stacked** and the RUN hint labels sit **under** the button, so the left panel stays narrow and the settings editor keeps its width at half screen — shows in the themes of `theme.NEW_DESIGN_THEMES`; a theme outside it keeps the previous look (plain date row with `Start Date:` labels, one accent bar, plain Accelerator window), switching live in `DateManager.retheme`. The **Date timeline** setting (`display/date_timeline`) has no stored default: until the user sets it, it is hidden in the new design and shown elsewhere (`main_window.date_timeline_shown`).
- **Line-number gutter**: as wide as the marker column (bookmark dot + fold arrow, 26 px) plus the digits of the last line number (`_apply_width`). A small **`#`** right above line 1 (new design) switches the **line numbers** off - the narrow marker column stays - and on again (`editor/line_numbers`, one setting for every tab, `set_numbers_visible`). The orange dot is a **bookmark** (click a line number, Ctrl+F2, *Bookmark Change*, or Check settingsfile); no bookmark = no dot.
- **Editor button row (new design)**: Save · Save As · Fold All · Unfold All · Top · Down · Font+ · Font- are **vector icons** (`widgets/toolbar_icons.py`, painted from the button text token, `main_window._apply_toolbar_symbols`, re-run on a theme switch) with the English words as tooltips - words are cut short in other languages; other themes keep the words.
- **Banner logo**: Normal keeps the CWatM icon with the title "CWatM" (new design; elsewhere "CWatM GUI") and, on the right, the small IIASA emblem recoloured to the logo blue `#00599D` (`_set_banner_iiasa_pixmap`); **Dark shows the same title with the brighter flat drop `assets/cwatm_small_dark.ico`** (the window icon, `_set_banner_icon_pixmap`); **a theme in `MainWindow.WORDMARK_THEMES` (Mikhail) shows the text wordmark `WordmarkLogo`
  (`widgets/wordmark_logo.py`: *CW* + a plain raindrop outline as the *a* + *tM*,
  painted from theme tokens) — toggled by `_apply_mikhail_banner_logo` (Mikhail's decorative image logo `cwatm_companion.png` shows only if the theme is not listed there); the new design's banner is thin, the wordmark is set in a monospace face with a left margin, and the IIASA logo is the emblem `assets/iiasa-emblem-white.png` (56 px high; white in the dark themes, tinted blue in Normal; a theme outside the new design keeps the SVG logo).
- **Taskbar icon**: the app sets a Windows AppUserModelID and `assets/cwatm.ico` so
  the taskbar shows the CWatM icon (see `cwatm_gui.py`). **The window icon (title bar)** is `assets/cwatm_small.ico` in Normal and `assets/cwatm_small_dark.ico` - the same drop in a brighter blue, made from the original by lifting its brightness - in Dark and Mikhail (`theme.window_icon_name`, applied by `main_window._apply_window_icon` at start and on a theme switch).
- **CWatM Academy look and open levels**: `src/gui/utils/academy_theme.py` gives the Academy the colours of the GUI's Mode (Normal / Dark / Mikhail; no selector of its own); `main_window._retheme` → `AcademyWindow.retheme` lets an open Academy follow a switch. Its `PALETTE` is **one dict changed in place**, which all `academy_*.py` widgets use as `_C` - never copy it. Levels above `academy_window.LAST_OPEN_LEVEL` (2) are greyed out and not selectable; `go_to_level` stops at it.
- **Colour themes (Preferences ▸ Display ▸ Mode)**: `src/gui/utils/theme.py` holds three token
  sets — **normal** (token values = the previously hardcoded colours, so Normal
  renders exactly like before), **dark**, **mikhail** (black + amber CRT). Every
  main-window/editor/gutter/clock/output-box stylesheet is built from
  `theme.c(token)`; a switch (`menu_builder._set_theme_mode`) applies Fusion
  style + a theme QPalette + small app QSS (Normal restores the platform style
  and default palette) and calls `main_window._retheme()`, which re-applies all
  widget styles live. Dynamic state colours are remembered and re-applied:
  `_filename_state` (none/loaded/saveas/error), `_gauges_state` (in/out mask),
  `_run_btn_state` (idle/ready/running), save-dirty flag. The highlighter,
  changed/duplicate line backgrounds, gutter, and progress clock read theme
  tokens at paint time. **Secondary windows are themed at construction time**
  (they are built fresh on every open, so they pick up the current mode; an
  already-open one keeps its colours until reopened): Options, Check Data
  (incl. the result table's True/False cell colours via `_cell_true_bg`/
  `_cell_false_bg`), Basin viewer (window/title/info/scrollbars; the native
  canvas and OSM map stay light — they are the data/map content), the About
  dialog, and both Analyse windows — their **Plotly figures** switch to
  `plotly_dark` + theme paper/plot/font/grid colours via
  `theme.plotly_template()/plotly_layout_overrides()/themed_plot_page()`
  (Normal keeps `plotly_white`, byte-identical output). Saturated branded
  buttons (RUN blue/red, basin blue/red/gray, Compare) are white-on-colour and
  intentionally theme-independent. **Rule: never hardcode a colour in GUI
  chrome — use a theme token.** Second rule from the same family: a **`QToolButton`
  stylesheet sizes its font in `pt`, not `px`** (the menu bar's ⋮, the tab bar's `+`,
  the Excel toolbar). A pixel size leaves the widget's `QFont` with
  `pointSize() == -1`, and a QToolButton is one of the widgets Qt's style asks for a
  *point* size — that is the source of the console line `QFont::setPointSize: Point
  size <= 0 (-1)`. Everything else (editor, labels, plain buttons) keeps px.
- **GUI language (Preferences ▸ Display ▸ Language)**: `src/gui/utils/i18n.py`. The
  English texts stay in the code; **every translation lives in one table,
  `translations/ui_strings_languages.csv`** (`No, English`, then one column per
  language — German, Italian, Hungarian, Romanian, Serbian, Croatian, Slovak, Bulgarian,
  Czech, Ukrainian, French, Spanish, Chinese (Simplified); a new language = a column + an
  entry in `i18n.LANGUAGES`/`_COLUMNS`, and in `_COLON` when the language writes another
  colon than `:` (Chinese: a `Label:` row becomes `译文：`, full-width);
  bundled by the spec, synced by `build_release.ps1`). **No widget calls a translate function** — an
  app-wide event filter swaps QAction texts on `ActionAdded`/`ActionChanged`, button and
  label texts on `Polish` and before every `Paint` (so a later `setText` never shows
  English), and shows tooltips translated on `ToolTip` without changing the stored
  tooltip. The English source is kept per object (`_i18n_source`), so the switch is live
  both ways. Rules: **a new UI string is translated by adding a CSV row** (a `{…}`
  placeholder makes a template — `Run '{name}'`; captured values are translated only
  when they are catalog words, e.g. `cell`, `3 rows`); **never branch on a displayed
  `text()`** (in German it is not the English literal); **English installs no filter**
  (zero cost). Covered: buttons, labels, actions, tooltips, **window titles** and input
  **placeholders** (`_retext_widget`: `Show` / `WindowTitleChange` / `Polish` / `Paint`), and
  `QMessageBox` texts (they are labels). Not covered: combo items, table headers, tab titles,
  rich-text (link) labels and progress-bar texts — `i18n.tr()` exists for the few of those
  that matter: the Preferences category list items, and in the account windows the
  *Read the full privacy notice* link and the badge progress text (those windows are built
  fresh on every open, so a construction-time `tr()` follows a switch). A text that is a
  number or a count is built so that **no word needs a plural** (`💧 10`, `Droplets still
  needed: {n}`), because a template cannot inflect. The table loader normalises `\r\n` to `\n` (a CRLF checkout leaves `\r\n` inside multi-line fields). **Coverage is enforced**:
  `tools/i18n_gap.py` finds the texts the GUI puts on screen, and
  `tests/test_i18n_backlog.py` fails for a text that is neither a table row nor on the
  shrinking backlog `translations/untranslated_baseline.txt` (translate texts, then
  `python tools/i18n_gap.py --write-baseline`); the account, Shop and login windows must be
  **fully** translated (`tests/i18n_probe.py`).
- **`/mnt/wdrv/...` paths (settings made for Accelerator)** are read from the mounted drive **W:** whenever it is mounted: `basin_viewer._local_drive_path` (applied by `_resolve_settings_placeholders` and the viewer's `_resolve_placeholders`) → `accelerator_run.drive_path`; a local run reads a temporary copy with the same conversion (`run_controller._local_run_copy`). Without the drive the value stays as written.
- **Claude control (CWatM MCP server)**: Claude Desktop / Claude Code start the bridge
  `CWatM_model.exe --mcp` (source: `python cwatm_model.py --mcp`; dispatched in
  `cwatm_model.py` before anything heavy is imported) — **the console model exe, never the
  windowed `CWatM_GUI.exe`**, whose stdio is not a usable pipe. The bridge
  (`utils/mcp_bridge.py`) speaks MCP over stdio, **standard library only, no Qt** (the `mcp`
  SDK would bring back pydantic/httpx/anyio), and forwards each tool call to the running GUI
  over a **`QLocalServer`** (`components/control_server.py`: a per-user named pipe / Unix
  socket, `UserAccessOption`, **no network port**) with the random token from
  `control.json`. Invariants: (1) **one tool list** — `control_tools.TOOLS` (pure, shared by
  bridge and GUI) and `ControlCommands.tool_<name>` are the same set
  (`tests/test_claude_control.py`); (2) every handler is **a second face on existing
  behaviour** — edits go through `set_content_preserving` + `_sync_fields_from_editor` (one
  undo step, the left-window boxes follow), load through `load_recent_file`, save through
  `save_file`, run through `run_cwatm` (after `run_guard.output_problems`); (3) **no handler
  opens a modal dialog before it replies** — a question the GUI would ask is answered with an
  error (unsaved changes, duplicate tab, a file that exists), a modal viewer is opened by
  `QTimer.singleShot` after the reply; (4) QtNetwork is imported only when the tick is on
  (fast-startup rule); (5) every call that changes something is written to the output box
  (`ClaudeControlMixin._claude_activity`, `control_tools.CHANGING`) and the **● Claude** label
  in the menu-bar corner shows for 90 s after a call; (6) **the first GUI keeps Claude** —
  a second GUI with the tick on does not serve (on Windows a second `listen` on the same
  pipe name would succeed and overwrite the token in `control.json`); it checks with
  `control_tools.windows_pipe_exists` (`WaitNamedPipeW`), **never by connecting**, since a
  probe connection made a request of Claude's arriving at that moment get lost. A new tool = an entry in `TOOLS` + a
  `tool_<name>` handler (+ `CHANGING` if it changes something).
- **Asset paths**: never load assets with a relative path (`QPixmap("assets/...")`
  only worked when the CWD happened to contain an assets/ copy — in the frozen
  build assets live in `_internal/`, not next to the .exe). Always resolve through
  `src/gui/utils/assets.py: asset_path()` (checks `sys._MEIPASS`, the exe folder,
  then the source root).

### Gauges, mask and PathOut checks
- **Gauges field**: under MaskMap (see `create_gauges_controls`), linked to the
  settings `Gauges` entry; auto-applies like the other fields.
- **Gauge-in-mask check** (`basin_viewer.py`: `build_mask_context`, `gauges_inside`):
  works for a **file-based** MaskMap (raster) *and* a **coordinate-based** MaskMap (a
  basin is generated via CWatM's mask routine / `mainwarm -vgm`). The check is always
  based on the **current left-window boxes**, not the saved file: `_live_content()`
  substitutes the live **MaskMap / Gauges / PathOut** box values into the settings
  content, and `_update_warnings` calls `_rebuild_mask_cache()` first (which rebuilds
  the mask only when the MaskMap box value changed vs the cache key, so it is cheap but
  never stale). For a **coordinate-based** MaskMap the basin is generated from a
  **temporary .ini holding the live content** (written next to the settings file so
  placeholders/relative paths resolve identically, deleted afterwards) — never run
  `mainwarm -vgm` on the on-disk file, it is stale after Copy Mask / Copy Gauge.
  `save_file`
  re-syncs the date/PathOut/MaskMap/Gauges boxes from the saved content (editor-text
  edits to those lines would otherwise leave stale box values poisoning
  `_live_content()`). The Gauges field text is coloured **blue** if all gauges are
  inside the basin, **red** if any is outside.
- **The mask is built off the GUI thread** (`utils/mask_context_builder.py`,
  `main_window._rebuild_mask_cache(background=True)`): load, Save / Save As, a changed
  working directory and an edited MaskMap start a daemon thread (reading the raster /
  ups.nc from a network drive or running CWatM's mask routine takes seconds to minutes and
  froze the window). Meanwhile `_mask_context` is None (no gauge warning; the small map
  shows the approximate basin) and `_on_mask_built` redoes the gauge check and the map; a
  stale result (a newer build was started) is dropped and one for another tab is stored in
  that tab. Callers that need the mask at once (Set max Gauge, Show Basin's Copy Mask)
  call `claim_mask_build(maskmap)` (every running background build of the tab is stale,
  an edit of the same MaskMap starts none), build in `busy_load.run_with_busy_dialog`
  and hand the result to `install_mask_context(token, ctx)`; on Cancel
  `release_mask_build()` builds it in the background. **Never run `mainwarm -vgm` or
  `build_mask_context` in the GUI thread**: CWatM's mask routine keeps its state in
  module globals, and two at once mixed two masks ("boolean index did not match") or
  crashed the GUI.
- **No file on a network drive is read in the GUI thread after a load.** The meteo-forcing
  coverage (calendar dimming, the timeline's coverage band) is read by
  `DateManager.set_forcing_job_provider` → `main_window._forcing_range_job`: the GUI thread
  takes a snapshot (settings text, working dir), a daemon thread opens the first/last
  NetCDF, the result returns as a queued signal and is dropped when another file was
  loaded meanwhile. Found with `hang_watchdog` (the GUI stood 55+ s in `xr.open_dataset` on
  a `W:` file; on a lazily fetching mount such as `accli mount` the first read of a meteo file can pull gigabytes, so the read is also **not scheduled after a load while the timeline is hidden** - the new design's default - but only when a calendar opens or the timeline is clicked). A new check that opens an input file must follow the same pattern.
- **NetCDF reads never overlap** (`src/gui/utils/netcdf_lock.py`): HDF5 is not thread-safe,
  and two threads inside it crash the process (access violation in `hdf5.dll`). Every
  NetCDF read **off the GUI thread** runs inside `with NETCDF_LOCK:` (the mask build,
  the forcing-coverage job, `busy_load.run_with_busy_dialog`); a read **in the GUI
  thread** never waits for it - `with try_netcdf() as free:` and do without the data when
  it is busy (the small map's approximate basin). Background mask builds are kept
  **per tab** (`SettingsTab.mask_build_token`): a build is stale only when a newer one
  started for the same tab.
  Show Basin, Create new Mask, Copy Mask and Set max Gauge load ups.nc + the mask the same way (`src/gui/utils/busy_load.py` `run_with_busy_dialog`, also importable from `basin_viewer2`: a
  daemon thread behind a modal busy dialog with a **Cancel** button, and it **reuses the main window's mask context** when that came from a coordinate MaskMap (`basin_viewer2.data_from_context`: the context keeps `basin_data`, so ups.nc and the mask are not read/generated a second time); the GUI thread spins an event loop and **never** blocks in a `wait()` — Esc and the close button do nothing), so a click on the small map never freezes the window.
- **Warning label** to the right of RUN CWATM shows problems in red:
  - "Gauge is not inside the basin! Change manually or use Tools/Set Gauge."
  - "PathOut does not exists! You can use Tools/Create PathOut Folder."
  The gauge check runs on load, on **Save / Save As** (forced rebuild), after field
  edits, and after the basin viewer's **Copy Mask / Copy Gauge**; the **PathOut** check
  (`basin_viewer.pathout_exists`, placeholders resolved) runs only on load/save.
- **Set Gauge** (`find_largest_ups_gauge`): sets Gauges to the cell centre with the
  largest upstream area (from ups.nc) that is inside the mask, formatted to 4 decimals.
- **Create PathOut Folder**: `os.makedirs` of the resolved PathOut, then clears the
  warning.

### Check settingsfile (Settings menu)
`SettingsCheckMixin.check_settingsfile` (`src/gui/components/settings_check.py`, mixed
into the main window) walks the **editor content** (not the saved file) line
by line. A value is treated as a **filename/path** if it contains a `$(…)` placeholder,
ends in a known data extension (`.nc/.tif/.map/.txt/.csv/.xlsx/…`), or is an absolute
path (`X:\`, `\\`); coordinate pairs, dates (`DD/MM/YYYY`) and plain numbers are skipped.
**Keys whose first 4 letters are `path` (case-insensitive — `PathRoot`/`PathOut`/
`PathMaps`/…) are directory paths**: they are **always** checked (regardless of the
value heuristic) and **strictly** — plain `os.path.exists` only, with **no** NetCDF
without-extension / date-suffix fallbacks. Placeholders are resolved with
`basin_viewer._resolve_settings_placeholders` against a
`ConfigParser(interpolation=None, strict=False)` of the same content; a value whose
placeholder stays **unresolvable** (the referenced key/section does not exist, e.g.
`$(PathRott)` or `$(FILE_PATHS:NoSuchKey)`) is **flagged as its own problem category**
("unresolved placeholder(s)" in the summary, line marked red + bookmarked) — only when
the content failed to parse (no ConfigParser) is it skipped. Relative paths resolve
against the settings-file directory. For non-`path` keys existence is lenient — `glob` for `*`/`?`,
plus fallbacks for a NetCDF stored without `.nc` or with a date suffix (`glob(p+'*')`,
`p+'.nc'`) — so it never
false-flags. **Wrong-extension (orange, no bookmark)**: before flagging a missing file
red, `wrong_extension_alt` tries the same base name with the other interchangeable
raster extensions (`.nc/.nc4/.tif/.tiff/.map`); if one of those **exists** (e.g. the
value says `cellarea.map` but `cellarea.nc` is on disk) the line is drawn a **light orange**
(`wrongext_line`, `set_wrongext_rows`) with **no bookmark** and a quiet
"exists as …" note in the summary — a likely wrong-extension typo, not a hard miss.
Only for non-`path` keys. **Disabled-section / disabled-key gating**: parts CWatM only reads when
an `[OPTIONS]` switch is on. Two granularities, both mirrored read-only from the
`checkOption(...)` / `returnBool(...)` guards in `cwatm/`:
- **Whole sections** (`_SECTION_GATED_BY`): `GROUNDWATER_MODFLOW` ←
  `modflow_coupling`, `GLACIER` ← `includeGlaciers`, `WATERDEMAND` ←
  `includeWaterDemand`, `LAKES_RESERVOIRS` ← `includeWaterBodies`,
  `RUNOFF_CONCENTRATION` ← `includeRunoffConcentration`, `INFLOW` ← `inflow`,
  `ENVIRONMENTALFLOW` ← `calc_environflow`, `ROUTING` ← `includeRouting`.
- **Individual keys** anywhere (`_KEY_GATED_BY`, finer than section): `initLoad` ←
  `load_initial`, `initSave` ← `save_initial`, `albedoMaps` ← `albedo`,
  `downscale_wordclim_*` (prefix rule → prec/tavg/tmin/tmax/… all covered) ←
  `usemeteodownscaling` (**not** `meteomapssamescale`, which only rescales — it gates
  no file), `initLoad_pySnowClim` ← `load_initial_pySnowClim`, `initSave_pySnowClim` ←
  `save_initial_pySnowClim`, `smallLakesRes` & `smallwaterBodyDis` ← `useSmallLakes`,
  `EnvironmentalFlowFile` ← `use_environflow` (a **separate** option from the
  `[OPTIONS]` `calc_environflow` section gate), `irrNonPaddy_fracVegCover` ←
  `static_irrigation_map`. All entries are **direct** (key active only when the
  option is on).
- **Value gates** (`_KEY_GATED_BY_VALUE`, `_value_gate_phrase`): a file key CWatM reads
  only when another key's **numeric** value meets a condition (not a boolean on/off).
  Currently `averageBaseflow` & `averageDischarge` ← `swAbstractionFrac < 0`
  (`water_demand.py:719-724`: `loadmap` runs only inside `if swAbstractionFrac < 0`; a
  `>= 0` value uses a fixed fraction and never reads the files). When the gate is **not
  met** the missing file is dimmed (same inactive treatment, no bookmark) with a note
  `skipped averageDischarge - swAbstractionFrac = 0.8 >= 0 (read only when < 0)`; an
  unparseable/missing gate value is conservative (treated as active → flag a real miss).
- **Groundwater-MODFLOW input is soft** (`_is_modflow_input`, a separate rule): a
  `PathGroundwaterModflow*` path key, or any file routed through a
  `$(PathGroundwaterModflow…)` placeholder (`modflow_basin`/`topo_modflow`/`chanRatio`/
  `cwatm_modflow_indices`/…), is **dimmed light orange, no bookmark** when missing
  instead of red — MODFLOW input is normally preprocessed/optional, not a hard error
  (applies whether or not the `GROUNDWATER_MODFLOW` section is active; an off section is
  already dimmed by the section gate). To stay consistent, the `_OPTION_REQUIRES`
  dependency check treats `PathGroundwaterModflow` as **set-only** (`_REQUIRE_SET_ONLY`)
  — a set-but-missing input dir no longer flags `modflow_coupling` red, though a missing
  `path_mf6dll` (the solver DLL) still does.

When the gating option is **explicitly** false (`false/0/no/off`; missing = active,
conservative — via `_explicitly_off`), a missing **file** in that section / for that
key is drawn **dimmed orange** (`inactive_line` token, `SettingsEditor.set_inactive_rows`)
with **no bookmark**, and the summary gets one quiet note per section/key
(`skipped [GLACIER] - includeGlaciers = False (…)` / `skipped albedoMaps - albedo = False (…)`).
**Option roll-up (the reverse)**: when a **section-gated** option is **on** (enabled)
and its section contains a red row (a missing file or an unresolved placeholder), the
feature's `[OPTIONS]` **switch line itself** is also marked red + bookmarked — pointing
the user at the option that pulled in the broken section (`gated_active_problem` →
`options_rows` row → `rollup`; summary `… includeGlaciers = True -> see the red line(s)
in [GLACIER]`). Only for the section-gated options (their switch lives in `[OPTIONS]`)
and only when the switch line actually exists in the file.
**Only file existence is gated** — unresolved placeholders and `out_*` key/value
checks stay global, because CWatM resolves placeholders (`ExtParser` Error 116)
and collects output keys (`configuration.py:272`) for *every* section at parse
time regardless of options. Every missing value's line is added to
`SettingsEditor._error_rows` (drawn
a **light red** — its own `error_line` token, distinct from the stronger `duplicate_line`
red so a missing file reads differently from a duplicate key — in
`_recompute_change_highlights`, above the changed-line blue) **and bookmarked**
(`bookmark_rows`, additive — F2/Shift+F2 jump between them). A **summary is written to the
output box** (`append_to_cwatminfo`) listing **only the problem lines**, one compact line
each: `line N: key = value` (+ `-> resolved` inline when it differs), in dark red.
`_error_rows` clears on file load.
- **Bookmarks added by the check are tagged check-owned** (`_BlockMarks.check`), and each
  run first calls `clear_checking` so re-running doesn't accumulate stale marks.
- **Clearing the check** (`settings_check.clear_checking` → `SettingsEditor.clear_checking`)
  clears `_error_rows` (removes the red) and unsets **only the check-owned** bookmarks —
  the user's own bookmarks survive — and logs a note to the output box. It is reached by
  pressing **F4 a second time**: Check settingsfile is a **single toggle** menu item
  (`toggle_check_settings`) that runs the check when nothing is marked (relabelling itself
  "Clear checking") and clears when marks are shown (relabelling back).
- **Semantic checks** (`_semantic_settings_problems(content, config, base_dir)`, run after
  the file-existence pass): beyond "does the file exist", it validates
  - the **simulation date ordering** — `StepStart` must be a real date, and
    `StepStart ≤ SpinUp ≤ StepEnd` (comparing only values that are dates, since
    `SpinUp`/`StepEnd` may legitimately be an **integer** timestep count);
  - **option dependencies** (`_OPTION_REQUIRES` table) — an option switched **on** whose
    required keys are unset **or** whose required **path** key points to a non-existent
    location (resolved + `os.path.exists`); the **option's own line** is flagged (so a bad
    dependency shows on the option, not only on the path line). Example:
    `modflow_coupling = True` needing `path_mf6dll` / `PathGroundwaterModflow` /
    `nameModflowModel` / `Modflow_resolution`. Keys in `_REQUIRE_SET_ONLY` (e.g.
    `PathGroundwaterModflow`) are checked only for **being set**, not for existence (see
    the groundwater-MODFLOW soft rule above). Easy to extend with more options;
  - **output keywords** — every `out_*` key (outside `[OPTIONS]`) is validated against
    CWatM's output grammar (mirrored from `configuration.py` / `globals.py` /
    `output.py appendinfo`, read-only): `OUT_..._Dir`, `OUT_TSS_<type>`,
    `OUT_TSS_<AreaSum|AreaAvg>_<type>` (TSS types: daily, monthtot/avg/end,
    annualtot/avg/end, totaltot/avg) and `OUT_MAP_<type>` (adds monthmid, totalend,
    once, 12month; **no** AreaSum/AreaAvg for maps). Important because CWatM
    **silently ignores** an invalid map key (e.g. `OUT_MAP_AreaSum_MonthTot`) — no
    error, just no output; TSS typos at least raise Error 130/131 at run start.
    The **values** of valid output keys (comma-separated variable names) are checked
    against the `cwatm/metaNetcdf.xml` varname catalogue (`meta_netcdf.all_varnames`),
    mirroring CWatM's runtime Error 132 (`output.py checkifvariableexists`):
    case-sensitive (a case-insensitive hit gets a "wrong case — use 'X'" message),
    `[index]` stripped, the special `WaterCycle` / `WaterBalance` tables allowed, first item `None`/empty =
    output disabled (skipped), unknown names get a difflib closest-match hint;
    best-effort — non-identifier tokens or an unreadable xml flag nothing.
    **Array dimensions** are checked too (`var_dims.dim_problem`, the module Tools ▸
    Add output variables uses to *offer* the same indices): multi-dim variables need
    an index (`actualET` → `actualET[1]`) — the sets are mirrored from the allocation
    lists in `cwatm/hydrological_modules/` (read-only): per-land-cover `(6, cells)`
    (`landcoverType.py landcoverAll+landcoverVars`, index 0..5 = forest, grassland,
    irrPaddy, irrNonPaddy, sealed, water), per-soil-land-cover `(4, cells)`
    (`landcoverVarsSoil` + `w1/w2/w3`, 0..3), `(soilLayers=3, 4, cells)` needing two
    indices (`soilVars` e.g. `rootDepth[0][1]`), `soildepth` `(3, cells)`, and the
    per-crop lists from `evaporation.py` (crop index, no upper bound). Flags a
    missing/extra/non-numeric/out-of-range index; an index on a variable *not* in
    these sets is never flagged (other modules allocate 2-D vars the GUI doesn't
    track). **Independently, any entry that is not a plain name with numeric indices**
    (`discharge[<expression>]`, a `$(…)` placeholder, an empty entry, …) is flagged as
    CWatM would refuse it at start (Error 135) — `run_guard.output_problems`, the same
    rule that **stops a run early**;
  - the **run window inside the meteo-forcing time coverage** (`_forcing_time_range`) —
    resolves the first readable forcing entry (`PrecipitationMaps` → `TavgMaps` →
    `E0Maps` → `ETMaps`), globs its NetCDFs and reads the **first & last** (name-sorted)
    file's time axis (cheap even for many yearly files), and warns if `StepStart` is
    before the forcing starts or `StepEnd` (when a date) is after it ends — the most
    common "crashes hours into a run" error. Best-effort: any read error skips silently.

  Problem lines are marked red + bookmarked like missing files, and listed in the
  output-box summary (`N settings problem(s):`). Easy to extend (returns `(row, message)`
  tuples).

### Output-box log file (Preferences ▸ Output)
- Default location is `<PathOut>/cwatm_out.txt` (placeholders resolved); **Set output
  box file** overrides it with a custom path kept in memory. The **Write output box**
  tooltip shows the current effective path.
- The file is **appended**, not overwritten. Each run is delimited by a header written
  straight to the file (not shown in the box): a `====` line, the date/time, a `----`
  line; and a blank line is written after the run's content
  (`_finalize_output_file`).
- The file **handle is opened once per run and kept open** until finish/error/stop
  (`_close_output_file_handle`); lines are flushed by the ~150 ms display throttle,
  not per line (per-line open/append/flush was a real slowdown on network shares).
- **Check settingsfile → log file**: when **Write output box** is on, running
  **Check settingsfile** (F4) also writes its whole summary to the log file, not just
  the output box. The check opens the file for the duration of the summary
  (`_open_output_file_note("Check settingsfile")` — same `====`/date/`----` header
  block as a run, then `_finalize_output_file`); `append_to_cwatminfo` writes to the
  open handle, so the box and file get the same lines. No-op if a run is already
  writing the log (the summary just appends to that active run's log instead).

### Secondary-window internals → `documentation/CWatM_GUI_Internals.md`
The per-feature deep dives for the secondary windows live in
[`documentation/CWatM_GUI_Internals.md`](documentation/CWatM_GUI_Internals.md) (kept out
of this always-loaded reference to keep it lean): **Settings-file tabs · Excel sheet
editor · Compare settings · Output Explorer · Windowed Run CWatM · Batch Run · Journal of
Runs · Restore settingsfile · Change Options · Check Data · Add output variables**.
Their menu entries + one-line behaviour are in the Menu Bar table above; their
module files in [Core Modules](#core-modules) below.

## Architecture

The application is structured with a modular architecture for better maintainability.

### Core Modules

- **`cwatm_gui.py`**: Main entry point and application launcher with global exception handling
- **`src/gui/components/main_window.py`**: Main window class orchestrating all components (inherits the mixins below)
- **`src/gui/components/menu_builder.py`**: `MenuBuilderMixin` — builds the full menu bar and maintains the History menu
- **`src/gui/components/run_controller.py`**: `RunControllerMixin` — start/stop the threaded CWatM run, progress/finish/error handling, run-log file, menu locking, post-run cleanup
- **`src/gui/components/output_box.py`**: `OutputBoxMixin` — the CWatM output box (throttled appends, `\r` progress overwrite, copy actions)
- **`src/gui/components/tab_manager.py`**: `SettingsTabsMixin` + `SettingsTab` — the **settings-file tabs** (tab bar below the button row, one `SettingsEditor`/`LineNumberGutter`/`TextDisplayManager` page per tab in a `QStackedWidget`, the per-tab state the main window is re-pointed at on every switch, the Delete/Copy/Add-empty context menu, the `tabs/files` persistence and `open_files_in_tabs` used by *Load previous settings at start*), plus the pure `next_copy_path()` naming rule — see the Settings-file tabs behavioral note
- **`src/gui/components/settings_check.py`**: `SettingsCheckMixin` — the whole **Check settingsfile** (F4) pass: the file-existence walk over the editor content (placeholder resolution, the `path*`-key strict rule, the section/key/value gating tables, the MODFLOW-soft rule, wrong-extension detection), `_semantic_settings_problems` (date ordering, `_OPTION_REQUIRES` dependencies, `out_*` grammar + varname/index validation), `_forcing_time_range`, and the toggle/clear/label plumbing — see [Check settingsfile](#check-settingsfile-settings-menu)
- **`src/gui/components/find_replace.py`**: `FindReplaceMixin` — the combined non-modal **Find & Replace** window (shared Find box + Find/Replace tabs, Count, "Replace all in selection", its own status bar) plus `find_next`/`find_previous`/`_find_in_editor`; searches the **active tab's** editor through `self.text_area`
- **`src/gui/utils/badge_images.py`**: `badge_pixmap` — the round river-badge medals from `assets/badges/<code>.png` (medal found and cropped automatically)
- **`src/gui/components/account_ui.py`**: `AccountMixin` — the CWatM account in the main window: the menu-bar account button, the one `AccountWorker`, the login state and the background re-login at start (see *Gamification backend*)
- **`src/gui/widgets/account_dialogs.py`**: `AcceleratorLoginDialog` (open the Accelerator login page, type the code, consent tick), `AcceleratorAccountWindow` (points, droplets, badges, leaderboard opt-in, location consent, Export / Reset my CWatM history, Log out), `AdditionsWindow` (feature + Field Test badges), `LeaderboardWindow`; all talk only through `mw.account_worker()`
- **`src/gui/utils/accelerator_*.py`**: the Accelerator login and the client of the points service — `accelerator_config` (server URLs, `points_service_url()`, keyring entry), `accelerator_auth` (device-flow login, rotating refresh token, thread-safe access-token cache), `accelerator_store` (the refresh token in the OS keyring), `accelerator_account_client` (`AcceleratorAccountClient`: every worker operation is one method — status, `award_run`, Shop, rewards, Academy, feature runs, Field Test, locations, leaderboard, export, reset)
- **`src/gui/utils/account_*.py`**: `account_config` (account on/off, `PRIVACY_VERSION`), `account_errors` (`AccountError`, Shop refusals), `account_worker` (`QThread`), `account_runs` (which runs count, the sent metadata, the per-user offline queue `account_pending.json`), `account_shop` (the Shop's pure rules: earned / balance (= droplets) / owned, `item_state`, animals for sale, the animal-name ↔ item-code map)
- **`accelerator_backend/`**: the **points service** (a separate component, standard library only, runs as an Accelerator *interactive routine*; own tests in `accelerator_backend/tests/`, README there): `points_service.py` (HTTP routes), `game.py` (Shop prices, Academy, feature tiers, Field Test, decay, location cell), `award_run.py` + `badges.py` (the point rules), `event_store.py` (one small file per event), `identity.py` (token → account number via Accelerator), `wkube.py` (dispatch)
- **`src/gui/components/claude_control.py`**: `ClaudeControlMixin` — Preferences ▸ Claude in the main window: start/stop the control server, the **● Claude** corner label, `control_settings.json`, *Add to Claude Desktop / Claude Code*
- **`src/gui/components/control_server.py`** + **`control_commands.py`**: the local `QLocalServer` (token check, one JSON line per request, GUI thread) and one handler per tool (`ControlCommands.tool_<name>`; a subclass of `GuiCommands` that adds the Claude-only tools and Claude's wording of a refusal, `CommandError.claude`)
- **`src/gui/components/plugin_menus.py`**: `PluginMenusMixin` — the plugins in the main window: `start_plugins` (called after the warm-up), `_plugin_event`, the Configure ▸ Plugins… action (opens `widgets/plugins_window.py`; install / uninstall / on-off / reload live there), the top-level Plugins menu, the editor's right-click items; built at construction as a plain action and an empty menu, so nothing of `plugin_api` is imported before plugins start. A plugin's text is shown with `&` escaped (never a mnemonic)
- **`src/gui/components/gui_commands.py`**: `GuiCommands(mw, caller)` — the **shared command layer** of Claude control and plugins (`cmd_get_state`, `cmd_get_value`, `cmd_set_value`, `cmd_list_pathout`, `cmd_read_output` (only inside PathOut; text head or NetCDF summary), `cmd_open_viewer`, `cmd_run_cwatm`, `cmd_run_status`). One implementation, a second face on existing behaviour; the `caller` names who acted (status bar, output-box line via `activity_line`). With `save_first=False` (the plugin rule) a run with unsaved changes is refused - nothing is written to disk
- **`src/gui/utils/settings_text.py`**: pure (no Qt) text operations on the settings — `find_key`, `section_range`, `section_of`, `strip_comment`, `rewrite_value` (keeps indentation + inline comment; the Options window uses it too), `set_key_in_text`
- **`src/gui/plugin_api/`**: the plugin framework (`plan_plugins.md`), all **standard library only, no Qt** (a later plugin process has no Qt; `tests/test_plugin_runner.py` checks it). `protocol.py` = the message contract (`PLUGIN_API`, the op list `OPS`, `EVENTS`, the runner↔host `INTERNAL` messages, permissions, error codes, `check_request` / `check_manifest`); `transport.py` = `InProcessTransport` (two queues, every message JSON-encoded even in-process); `api.py` = `PluginAPI` (the `api` a plugin gets; importable as `cwatm_plugin`); `runner.py` = `PluginRunner` (loads the entry **by path** as `cwatm_plugin_<id>`, one daemon thread per plugin, callbacks never nested - an event during a call runs after it, every exception reported as `_error`, `stop()` time-limited). **`host.py` is the one Qt file**: `PluginHost` (one per main window) reads every plugin's messages on the GUI thread (the transport's `notify` emits a queued signal), checks each request **again** with the manifest's permissions — the plugin side is never trusted — and runs it through `GuiCommands` (a plugin run never saves); it only records menu/right-click items (`items`, `items_changed`), shows a plugin's text as **plain text, non-modal**, and disables a plugin after 3 errors in a row. Plugins start only after the background warm-up (a cold first mask build holds the GUI thread long enough to time out a plugin's first call). **`manager.py`** = `PluginManager`: scans `src/gui/plugins/` (built-in, frozen `_internal/plugins/`; **on** by default) and `%LOCALAPPDATA%\CWatM_GUI\plugins\` (installed; **off** by default) for `plugin.json` - reading JSON only, no plugin code - keeps the user's choice in `plugins/enabled/<id>`, and is created by `CWatMMainWindow.start_plugins`, which `cwatm_gui._start_plugins_when_warm` calls after the warm-up; **constructing the window imports nothing of `plugin_api`** (`tests/test_plugin_manager.py`). The main window announces `settings_loaded` / `settings_saved` / `run_started` through `_plugin_event` and shuts the plugins down in `closeEvent`. **`installer.py`** (no Qt) checks a plugin zip **before anything is unpacked** and installs through `<id>.installing` → swap (old copy kept as `<id>.old` until the swap worked), so a failed install never leaves half a plugin; a running plugin is stopped (`PluginManager.stop_and_wait`) before its files change. **Plugins are data**: the spec copies `src/gui/plugins` to `_internal/plugins` and keeps them out of the PYZ, `tools/import_all.py` skips them; the built-in plugins are `src/gui/plugins/discharge_stations/` (*Discharge at a station*: reads PathOut's `discharge*.csv` through `read_output` paging, `read_outputs` only) and `src/gui/plugins/explain_line/` (*Explain that line*: the editor's right-click item sends the line + ±6 lines to **Claude Code** as `claude -p` with the user's own login - the prompt on **stdin**, fixed flags only, `--tools ""` + `--strict-mcp-config`, in an empty temp folder - Claude answers in Markdown under fixed headings, shown via `show_text(markdown=True)`, the host's QTextBrowser window that renders Markdown with `MarkdownNoHTML` + `make_links_safe`; `read_settings` only), `src/gui/plugins/explain_result/` (*Explain the result*: Plugins ▸ Explain the result ▸ *Explain the results in PathOut* - reads up to 3 `discharge*.csv` station tables and one basin table (a daily `WaterBalance_areasum` first, else `WaterCycle_areasum`) through `read_output` paging, reduces them in pure Python to a numeric summary (per station mean/P10/P50/P90/extremes, mean by calendar month and year, a cold-start note; the basin terms in mm per calendar month and year - fluxes summed, storages averaged, area = the row's `cellArea`; the `[OPTIONS]` switches + run dates) and sends **only that summary** to Claude Code exactly like *Explain that line* (its `find_claude`/`ask_claude` are copied, plugins cannot import each other); Claude must name a cause only when the numbers show it; shown via `show_text` (the answer only, not the summary), saved as `result_explanation.md` in PathOut), `src/gui/plugins/mascot_tips/` (*Mascot tips*: on `settings_loaded` / `settings_saved` one tip not yet shown for that file this session, on `run_finished` a run tip; Plugins ▸ Mascot tips ▸ *Give me a tip* (cycles) / *Show all tips for this file*; the rules are the pure `tips_for(settings_text, state)` - the GUI's red warnings, routing/lakes/water demand/irrigation off, cold start, > 10 years, no discharge / WaterCycle output, MODFLOW, glaciers, PET from files; `read_settings` only, nothing sent. Shown with the op **`show_tip`**: `widgets/mascot_bubble.py` `MascotBubble`, a child frame of the main window above the discharge sparkline with a **random** animal of `assets/ani` for every tip (bought or not - the Shop only decides the sparkline's animal; `mascot_name`); the 64 px image drawn at the screen's device pixels so it stays sharp - plain text, theme tokens, 15 s, one at a time - `PluginHost._show_tip`) and `src/gui/plugins/map_animator/` (*Map animator*: Plugins ▸ Map animator ▸ *Animate <discharge*.nc>* - one item per file in PathOut, re-made on load/save/run - writes `<file>_animation.html` into PathOut, a self-contained pulsing river map in a **tilted 3D view** (each river cell a line to its downstream cell from the settings' `Ldd` when it is on the output grid, else the neighbour with the largest larger mean; ribbon width = long-term mean × the step's discharge / mean, plus a **wall** standing on it whose height = the step's discharge (`(q / 2.5·max mean)^0.85`, Height slider), walls drawn back to front; drag = turn + tilt, wheel = zoom, right-drag = move; the land is one mask image laid on the ground in affine-mapped triangles - never one polygon per cell, which took 10 s per camera change; colour = the step's percentile in the cell's own series on River Pulse's 256-colour verdigris ramp, dry = brick red, wet = deep teal; at most 12000 cells × a 12-million cell-frame budget, data zlib+base64 in the page) and opens it with `open_viewer("browser")`, the host's viewer that hands an `.html` inside PathOut to the desktop browser - never to the GUI's QtWebEngine. It opens the NetCDF itself under the GUI's `NETCDF_LOCK` (in-process only; `read_output` gives no data of a NetCDF)), `src/gui/plugins/map_animator2/` (*Map animator2*: a copy of Map animator - fix a shared bug in both - with one item *Animate a discharge NetCDF…* that asks for two files with the op **`choose_file`** (a file dialog, answered later like `render_figure`) - the discharge (daily or monthly, any folder; title + Ldd from the file's own attributes, `run_info`) and the precipitation (Cancel = without); a page next to a chosen file may be opened in the browser (`PluginSession.chosen`, the one exception to *inside PathOut*); the precipitation is **always metres per day** (× 1000, its `units` is not read), matched by date (the coarser of the two time steps) and nearest cell (`prepare_layer`), drawn in 2D under the walls, in 9 discrete classes, light grey < 0.5 → blue ≥ 100 mm/day (`RAIN_BOUNDS`; the bytes are on a square-root scale), and **yellow** for a dry spell: < 0.5 mm (`DRY_MM` = `RAIN_BOUNDS[0]`) for > 5 / 10 / 20 / 50 / 100 days in a row, counted in Python on every day of a daily file (`spell`); with a **monthly average** file on either side (`layer.period` = `month`) finer classes (0.5 … 12 mm/day) and dry *months* in a row (1/2/3/4/6), the chart's bars as outlines, `monthtot`/`annualtot` files are refused, redrawn once per step + camera (`drawRain`); the chart below the map = basin-mean precipitation bars (`layer.mean`) with the discharge line over them, at most **one year** wide and always with **every** time step, also when the map is thinned by `stride` (`sparkWindow`: the marker runs to the middle, then the series scrolls); *Create mp4* on the page (`makeVideo`): the browser's own H.264 encoder (WebCodecs, **software first** - the hardware one left black blocks) + a small mp4 writer in the page (`mp4File`), no library; its save window is the GUI's, in the discharge file's folder (op `save_address` → `plugin_api/page_saver.py` `PageSaver`: `127.0.0.1` only, started on first use, a random token per page, only a page from disk (`Origin: null`), one file per answered save window; GUI closed = the browser's own save window); writes `<file>_animation2.html`), `src/gui/plugins/low_flow/` (*Low flow analysis*: *Low flow table* (`show_table`) and *Write a Word report of the low flows* (`low_flow_report.docx` in PathOut) from a **daily** `discharge*.csv`; low-flow year = starts in the station's wettest month, 7QT by log-Pearson III + bootstrap, droughts below the fixed Q90; pure Python; its `.docx` writer, csv reader and figure layout are the GUI's **`plugin_api/report_tools.py`**, shared with *Report export* - **no plugin may need another plugin's files**, since each can be uninstalled), and `src/gui/plugins/report_export/` (*Report export*: Plugins ▸ Report export ▸ *Write a Word report of the run* - `cwatm_report.docx` in PathOut (the next free `cwatm_report_<n>.docx` while it is open in Word): settings summary (run period, MaskMap, Gauges, PathOut, the `[OPTIONS]` on/off, the main input maps), per station of a `discharge*.csv` the time series, seasonal cycle, flow duration curve and statistics, the mean per year, the basin water balance of a WaterBalance/WaterCycle AreaSum table (per year, the mean month, mm/yr and share of precipitation, storages), the mean map of a `discharge*.nc` (read under `NETCDF_LOCK`, reduced by a block maximum, the discharge table's stations marked), the result files; a part without its file says which output to add; **when the plugin *Explain the result* is running** (op `plugin_running`) its explanation is fetched first - its code loaded by path from the sibling folder (`_load_sibling`), Claude asked through it - and put on top as *What the results show* (Markdown → Word: headings, bullets, bold), or a note why it is missing. The `.docx` is written with the **standard library** (a zip of XML parts, no python-docx); the figures are **plain Plotly dicts drawn by the op `render_figure`**; opened with `open_viewer("document")`; nothing is sent anywhere); a plugin's `open_viewer` path must lie inside PathOut (`PluginHost._op_open_viewer`; `browser` = an `.html` in the desktop browser, `document` = `host.DOCUMENT_EXT` in its desktop program). **`render_figure`** and `choose_file` are the ops answered **later** (`host._Later`: the handler returns it, `_send_later` answers when done, a stopped plugin is not answered): a Plotly figure's JSON → PNG by `utils/plotly_render.py` `PlotlyRenderer` - one hidden QtWebEngine page (own never-shown top-level widget, like the pre-warm) with plotly.js inlined (written once per plotly version into the per-user cache), `Plotly.toImage` at `scale = dpi / 96`, the data URL read back in 1 MB pieces, jobs one at a time; made on the first call, closed in `PluginHost.shutdown`. Plotly's own `to_image` needs kaleido, which is not bundled; the author guide is `documentation/CWatM_GUI_Plugins.md` (Help ▸ Writing plugins) - keep it in step with `protocol.OPS` / `EVENTS`
- **`src/gui/utils/control_tools.py`** + **`mcp_bridge.py`**: no Qt — the tool list `TOOLS`, the shared files (`control.json`, `control_settings.json` in `%LOCALAPPDATA%\CWatM_GUI`), the bridge/GUI commands, the Claude Desktop/Code config helpers; and the stdio MCP server (`CWatM_model.exe --mcp`)
- **`src/gui/widgets/shop_window.py`**: `ShopWindow` / `open_shop` — the Shop (levels + sparkline animals), built on `account_dialogs._AccountDialogBase`; every purchase confirmed, decided by the server (`buy` → `shop_buy`)
- **`src/gui/components/main_window_styles.py`**: `MainWindowStyleMixin` — the main window's stylesheet builders (left/right panel, field, output box, editor + font css, run button, modern/save-dirty buttons, level button, filename + gauges state colours). Pure presentation, every colour a `theme.c(token)`; owns `_LEVEL_COLORS`
- **`src/gui/components/config_parser.py`**: Configuration file parsing and formatting logic
- **`src/gui/managers/date_manager.py`**: Date input validation and management
- **`src/gui/managers/file_manager.py`**: File I/O operations and management
- **`src/gui/managers/text_display.py`**: Text area operations and cursor management (plain text only)
- **`src/gui/widgets/settings_editor.py`**: `SettingsEditor` — the plain-text settings editor (`QPlainTextEdit` + `IniHighlighter` + section folding via block visibility)
- **`src/gui/utils/mask_context_builder.py`**: `MaskContextBuilder` — the background build of the gauge-check mask (daemon thread, result as a queued signal; `basin_viewer` is imported inside the thread)
- **`src/gui/widgets/preferences_window.py`**: Configure ▸ Preferences… (Ctrl+, / the ⋮ menu-bar button) — `PreferencesWindow`, the modal, categorised settings dialog (category list + stacked pages + OK/Cancel/Apply) that replaced the Configure menu's items; buffers edits and applies only the changed keys through the main window's existing handlers — see [Preferences window](#preferences-window-configure--preferences)
- **`src/gui/widgets/options_window.py`**: Tools ▸ Change Options — the `[OPTIONS]` switches as tick boxes, grouped by topic with an ⓘ explanation, a filter and *Revert all*. **Non-modal** (a tick applies at once). Invariant: the parse **strips an inline comment before the boolean test** and `_rewrite_value` **keeps what followed the value**, so `includeGlaciers = False  # …` neither disappears from the window nor loses its comment; the edit goes through `set_content_preserving`, so a tick is **one undo step** — see `CWatM_GUI_Internals.md`
- **`src/gui/utils/option_help.py`**: the text behind those ⓘ badges — `text(option)`, `has()`, plus `GROUPS`/`KNOWN`/`group_of()` for the grouping and the *Add option…* list. Adding a switch is one entry
- **`src/gui/widgets/check_data_window.py`**: Tools ▸ Check Data — `CheckDataWindow`, CWatM's `-c` data analysis. Three invariants: it runs in a **`QThread`** (it opens every input file — in the GUI thread it froze the app), the window is therefore **not modal**, and its output goes to the window's **own log pane** (`_LogTee`, filtered to the worker thread) rather than the main output box behind a dialog. Double-clicking a result row jumps to that settings key — see `CWatM_GUI_Internals.md`
- **`src/gui/utils/var_dims.py`**: which model variables are **arrays** and what index an output value needs (`DIM6`/`DIM4`/`DIM3X4`/`DIM3`/`DIMCROP`, mirrored read-only from the allocation lists in `cwatm/hydrological_modules/`). One copy, two users: `main_window`'s Check settingsfile calls **`dim_problem(base, idx)`** to flag a missing/extra/invalid index, and `output_variables_window` calls **`index_options(base)`** to offer the valid ones **by name** (`1 - grassland`, `0,2 - top soil layer, irrPaddy`; a suffix of `None` = "ask", for the open-ended per-crop lists) plus `needs_index`/`hint_of`/`kind_of`
- **`src/gui/widgets/output_variables_window.py`**: Tools ▸ Add output variables — `OutputVariablesWindow`, a topic-grouped, filterable picker of the metaNetcdf output variables that fit the current `[OPTIONS]`, marking what the settings file already writes and resolving an array variable's index **by name** through `var_dims.index_options`. Every insert goes through `set_content_preserving` (**one undo step**) — see `CWatM_GUI_Internals.md`
- **`src/gui/widgets/excel_sheet_window.py`**: `ExcelSheetWindow` — Tools ▸ Excel Crops/Reservoirs: an editable, lazy `QTableView` over a whole xlsx workbook (openpyxl), reproducing each sheet's colours, with formulas, clipboard blocks, a fill handle, per-sheet undo/redo and column/row insert+delete. Two rules that keep it usable: the workbook is **read in a `QThread`** (openpyxl takes tens of seconds for a cold file on a share), and **never measure or enumerate the whole sheet** — `resizeRowToContents`/`selectedIndexes()` walk every cell and froze the GUI for minutes on the 367×1021 sheet. **openpyxl is the right library here** (XlsxWriter cannot read an existing workbook; xlwings needs a real Excel) — see `CWatM_GUI_Internals.md`
- **`src/gui/utils/cell_formula.py`**: the Excel editor's formula engine — `is_formula` (leading `=`, or a bare expression whose every token is a number / cell ref / known function / operator) + `evaluate` over an **ast whitelist** (never `eval`), cell refs (`I3`), ranges (`A1:B3`), SUM/AVERAGE/MIN/MAX/COUNT/ABS/ROUND/SQRT/LOG/…, errors as `#DIV/0!`-style markers
- **`src/gui/utils/cell_fill.py`**: the Excel editor's autofill series — `extend_series(values, count)`: number series with a constant step, text+trailing number (`Crop1`→`Crop2`), weekday/month/quarter lists, else repeat the block (basic copy)
- **`src/gui/widgets/basin_viewer.py`**: Basin **data loader** (`BasinViewer`: ups.nc/mask loading, placeholder resolution), the `BasinDataHelpers` mixin (ups/mask RGBA, gauge/mask field readers, gauge-in-mask check — shared with Show Basin), the app-lifetime `osmtile://` scheme handler + `_get_tile_handler`, and the module-level gauge-in-mask & PathOut checks (`build_mask_context`, `gauges_inside`, `pathout_exists`, `find_largest_ups_gauge`).
- **`src/gui/widgets/basin_viewer2.py`**: **Show Basin** — the folium (Leaflet) basin viewer in **EPSG:4326** (see the Basin Viewer section); `BasinWindow2(BasinDataHelpers, …)`
- **`src/gui/widgets/analysis_timeseries.py`**: Analyse ▸ Timeseries — Plotly line chart of a result `.csv`, with unit/long_name/description from `cwatm/metaNetcdf.xml`; File/Action menu bar (Action also holds Flow duration/regime), Backward/Forward stayed buttons
- **`src/gui/widgets/analysis_netcdf_base.py`**: `NetcdfDataBase` — the **shared NetCDF data layer** (no UI): xarray file reading via dask (`_open_dataset_safe(..., chunks={})`) → per-timestep grids, coordinate/variable guessing, settings-`Title` + `metaNetcdf.xml` lookups, a **shared per-window dataset handle** + **point-series cache** (`_shared_point_dataset`/`_point_series` keyed `(lati, loni, full)`), and the lazy per-cell time-series re-read (`_point_series(..., full=)` — full = every timestep for **Total Timeseries**/Flow duration/regime, else the strided map frames for **Fast Display Timeserie**); plus the colour-scale / play-speed tables.
- **`src/gui/widgets/analysis_netcdf.py`**: Analyse ▸ NetCDF — `NetcdfWindow(NetcdfDataBase)`: renders the `.nc` variable as a Leaflet **ImageOverlay** (RGBA data-URI PNG per timestep, `image-rendering:pixelated`) over an **OSM WMS** basemap in EPSG:4326 (folium page served same-origin through the shared `osmtile://` handler, WMS providers from `basin_viewer2`); File/Action/**Display** menu bar (Display = a popup for colour scale/basemap), Play/slider/Speed/Log-scale inline, the OSM-transparency slider in the row below Play, HTML colour-bar, click read-out, a **right-click map menu** mirroring Action, Flow duration/regime on the last-clicked point, and clicked points as **numbered pin icons** (`L.divIcon`) coloured to match the Timeseries lines.
- **`src/gui/widgets/analysis_flow_duration.py`**: `FlowDurationWindow` — Timeseries/NetCDF ▸ Action ▸ **Flow duration**: per-year exceedance-probability curves (Weibull plotting position) + cross-year average and percentile bands over one point/column's series; see `CWatM_GUI_Internals.md`
- **`src/gui/widgets/analysis_flow_regime.py`**: `FlowRegimeWindow` — Timeseries/NetCDF ▸ Action ▸ **Flow regime**: per-year daily/monthly seasonal cycle (29 Feb dropped) + cross-year average and percentile bands over one point/column's series; see `CWatM_GUI_Internals.md`
- **`src/gui/widgets/analysis_watercycle.py`**: Analyse ▸ Watercycle — Plotly `Sunburst` of a `WaterCycle_areasum_monthtot.csv` water balance (computation ported from `Watercycles1.py`); title = settings Title, subtitle = station lon/lat (csv row 2/3 col 2), Save HTML like Timeseries, plus **Save CSV** (bottom-left, suggested `watercycle.csv`: every wedge's km³ / mm/yr / percent / discharge for the current station + month window - `_csv_data`, written by `analysis_plot_base.write_table_csv`)
- **`src/gui/widgets/analysis_flowdiagram.py`**: Analyse ▸ Flow Diagram — Plotly `Sankey` of the same `WaterCycle_areasum_monthtot.csv` water balance (computation ported from `sankey_waterbalance_month.py`); reuses the Watercycle window's header, station lon/lat subtitle, month **range slider**, Save HTML and **Save CSV** (suggested `flowdiagram.csv`: one row per flow, mm/yr) (`RangeSlider`/`WatercycleWindow` csv-parsing helpers imported from `analysis_watercycle.py`)
- **`src/gui/widgets/analysis_full_waterbalance.py`**: Analyse ▸ Full Waterbalance — `FullWaterbalanceWindow(PlotlyWindowBase)`: one scrolling page with the summary table + all part sunbursts of a `WaterBalance_areasum_daily.csv`; the (large) csv is read once in a `QThread` behind a busy dialog, station switches only recompute
- **`src/gui/utils/full_waterbalance.py`**: the Full Waterbalance computation (no Qt) — a port of `develop/Toolkit/check_waterbalance/watercycle.ipynb` cells no 02-22 (`read_waterbalance_csv`, `compute`); keep it in sync with that notebook
- **`src/gui/utils/progress_clock.py`**: Circular progress indicator for CWatM execution
- **`src/gui/widgets/discharge_sparkline.py`**: `DischargeSparkline` — live custom-painted discharge-vs-timestep plot next to the progress clock (fed from the `\r` progress line; no Plotly/WebEngine)
- **`src/gui/widgets/output_explorer.py`**: Analyse ▸ Output Explorer — `OutputExplorerWindow`, a PathOut file tree whose double-click dispatches each result to the matching viewer
- **`src/gui/widgets/batch_runner_window.py`**: RUN CWATM ▸ Batch Run… — `BatchRunnerWindow`, a scenario table (base .ini + per-row key overrides → temp .ini) running up to N in parallel via `CWatMProcessWorker`. **A batch is expensive, so nothing starts before `_preflight`**: a missing/duplicate PathOut blocks, because silent result-mixing is the worst failure mode here. Each scenario gets its **own `output_sink`**, so parallel runs cannot interleave; temp files are keyed by **row number**, never the sanitised name (names can collide) — see `CWatM_GUI_Internals.md`
- **`src/gui/widgets/run_ledger_window.py`**: RUN CWATM ▸ Journal of Runs — `RunLedgerWindow`, a table of past runs (open results / reload settings)
- **`src/gui/utils/run_ledger.py`**: Persistent run log (`run_ledger.json`) — `add_entry`/`load_entries`/`make_entry`/`remove_entries`/`set_note`, per-run **settings snapshots** (`snapshots/`, diffed by Compare settings), plus the configurable folder + retention (Preferences ▸ Run History). `make_entry` also records `log_path` (the run's output log, for the journal's *Show log*) and `batch_id` (shared by one Batch Run's scenarios, so the journal can fold them into one row)
- **`src/gui/utils/netcdf_stats.py`**: Analyse ▸ NetCDF ▸ Action ▸ Calculate mean / Calculate percentile — `compute_statistic` (pure, no Qt; run on `analysis_netcdf._StatisticWorker`): reduces the viewed variable over time (dask, a percentile rechunks time to one chunk), writes one map with **all original global + variable attributes** plus `source_file`/`source_folder`/`source_file_created`/`source_file_modified`/`source_time_range`/`statistic`/`created` and a `history` line; refuses to overwrite the original. A window closed mid-calculation lets the worker finish detached (`_DETACHED_WORKERS`)
- **`src/gui/utils/metrics.py`**: Goodness-of-fit scores (KGE / NSE / PBIAS / RMSE) for the Timeseries observed-vs-simulated comparison
- **`src/gui/utils/cwatm_process_worker.py`**: Subprocess CWatM worker (QProcess; default run mode — real Stop, crash isolation). Optional `output_sink(text, is_error)` ctor arg routes run output to a caller's box instead of the global `sys.stdout`/`sys.stderr` (used by the Hidden Run windows; default `None` = main-window behaviour). `model_command(file_path)` (public — also used by `batch_file_creator.py`) is the one place that decides frozen-vs-source and builds the program/args/workdir to launch the model child
- **`src/gui/utils/batch_file_creator.py`**: RUN CWATM ▸ Create batch — pure logic (`build_batch_script`/`suggested_batch_name`) building the `.bat` file content from `cwatm_process_worker.model_command`; the QFileDialog/QMessageBox wiring (`create_run_batch_file`) lives in `run_controller.py`
- **`src/gui/utils/accelerator_mount.py`**: the W: mount through the `accli` tool, always as an argument list in a separate process. `run` sets **`ACCLI_GUI=1`** (accli 2.3+ only opens its one-time administrator dialog for the NFS/certificate setup when told a person is at the GUI; without it the mount stops with exit code 3 `ACTION REQUIRED`) and shows that line first.
- **`src/gui/utils/accelerator_run.py`** + **`src/gui/widgets/accelerator_run_window.py`**: RUN CWATM ▸ Run CWatM on Accelerator — job script/payload (`build_command`, `build_dispatch_payload`), `dispatch`, `fetch_job_log` + `parse_job_log` (pure, tested in `tests/test_accelerator_run.py`), and `AcceleratorRunWindow` + `AcceleratorRunWorker` (`QThread`: dispatch, then poll every 15 s until Accelerator's `job_completed`). The image source (`IMAGE_SOURCE`: repo, branch `cwatm-docker-image`, `Dockerfile`) is the one place to change if the image moves
- **`src/gui/widgets/hidden_run_window.py`**: RUN CWATM ▸ Windowed Run CWatM (the module keeps the older "hidden run" name) — `HiddenRunWindow`, a non-modal window running CWatM in its **own process** (`CWatMProcessWorker` + `output_sink`), so several run in parallel, independent of the main run. Own progress/elapsed, a pre-flight that creates the resolved PathOut, a Journal entry (`kind="hidden"`), geometry key `hidden_run` cascaded per open window, and a confirmation before closing while a run is in progress — see `CWatM_GUI_Internals.md`
- **`src/gui/utils/cwatm_model_runner.py`**: Child-process side of the subprocess run (no Qt; stdout marker protocol)
- **`cwatm_model.py`** (root): entry script of `CWatM_model.exe` (the frozen child process)
- **`src/gui/utils/cwatm_worker.py`**: Threaded CWatM execution worker (in-process fallback)
- **`src/gui/utils/display_format.py`**: Global display-decimals setting (Preferences ▸ Display ▸ Show decimals)
- **`src/gui/utils/nearest_city.py`**: `city_label(lon, lat)` → `"26 km from Břeclav (CZ)"` (haversine to the nearest place in **`assets/geonames_cities15000.tsv`** — GeoNames `cities15000`, cut to name/lat/lon/country, CC BY 4.0, **credited in Info ▸ About CWatM** — keep that credit while the file ships); `""` when the pair is not lon/lat (projected x/y station) or the list is unreadable. Read once on first use, numpy imported lazily. Shown right of the station lon/lat in every Analyse window that shows one (Timeseries title / NetCDF point header, NetCDF click read-out, the Watercycle family's subtitle via `WatercycleWindow._station_text`, Full Waterbalance) — **not** in Show Basin
- **`src/gui/utils/i18n.py`**: GUI language (Preferences ▸ Display ▸ Language) — the pure `Catalog` (exact + `{…}` template lookup, reverse lookup) over `translations/ui_strings_languages.csv`, and the app-wide event filter that applies it (`install` at startup, `set_language` live)
- **`src/gui/utils/theme.py`**: Colour themes (Preferences ▸ Display ▸ Mode: Normal / Dark / Mikhail) — token sets, app palette/QSS, persistence
- **`src/gui/utils/typography.py`**: the GUI's type — Inter (bundled in `assets/fonts/`, OFL) + six size/weight roles (title 24 · heading 16 · subheading 14 · body 13 · small 12 · caption 11 px; weights 400/600 only). `font_css(role, fallback_px, fallback_weight)` / `px` / `family_css` are what the stylesheet builders call, `apply_app_font` runs from `theme.apply_app_theme`. **Rollout switch**: it applies in the themes of `theme.NEW_DESIGN_THEMES` (currently all three; `theme.new_design()`); for a theme outside it every helper returns its fallback, so that theme renders as before. The main window's buttons, the About dialog, **Preferences**, the **account/login/badge windows** and the **Shop** already use them; a new hardcoded `font-size`/`font-family` in GUI chrome should too
- **`src/gui/utils/assets.py`**: `asset_path()` — absolute asset resolution (source, `_internal/`, exe folder)
- **`src/gui/utils/run_guard.py`**: the early check of output entries (`security.md` #1). The current `cwatm/` parses entries with `data_handling.parseoutvar` (pattern `_OUTVARNAME` = a name `[A-Za-z_]\w*` + whole-number indices `[n]`/`[-n]`, fullmatch) and stops with **Error 135** otherwise, and copies attributes with `setattr` - no code runs. **`output_problems(content)`** gives **exactly CWatM's verdict** (same pattern `OUTVARNAME`, same parsing: configparser, case-sensitive keys, `OUT_` keys outside `[OPTIONS]`, `*_Dir` excluded, comma-split + strip, an empty FIRST entry = "None" as in `splitout`, every other empty entry refused, continuation lines) on the raw value, so a `$(…)` placeholder in an entry is refused too; `tests/test_run_guard.py` compares it with CWatM's own `parseoutvar`. **`confirm_safe_to_run(parent, content, title, what)`** stops a run early with the lines named, called by `run_controller.run_cwatm` / `create_run_batch_file` (via `_run_guard_ok`, on the file on **disk**), `HiddenRunWindow._preflight`, and `BatchRunnerWindow._preflight` (`check()`, per scenario). Check settingsfile (F4) marks the same lines. If CWatM's pattern changes, change `OUTVARNAME` with it (the test fails until both match)
- **`src/gui/utils/web_assets.py`**: what the map windows may load and run (`security.md` #2). **`PINNED`**: the remote files folium emits (Leaflet 1.9.3 js/css + 3 PNGs) → a file shipped in **`assets/web/`** + its SHA-256 (= Leaflet's published integrity). `basin_viewer2._inline_remote_assets` inlines **only** those (`pinned_bytes`); an unpinned `<script>`/stylesheet is **removed, never fetched** — no code from the network ever runs. A folium upgrade with new URLs fails `tests/test_web_assets.py` (add the files + hashes here). Also `user_cache_dir(name)` (per-user tile/WMS cache, not the shared temp dir) and **`sandbox_must_be_off()`**, used by `cwatm_gui._configure_qtwebengine`: Chromium's sandbox stays **on** unless QtWebEngineProcess runs from a network path (UNC / mapped drive — e.g. a source run from P:) or on a non-Windows system; `CWATM_GUI_WEBENGINE_SANDBOX=1/0` forces it
- **`src/gui/utils/open_path.py`**: `open_path()` — show a file/folder in the desktop's handler, portably: `os.startfile` on Windows (unchanged behaviour), else `QDesktopServices`, else `xdg-open`/`open`/`gio`. **Use it instead of `os.startfile`**, which does not exist off Windows — it is what the three "open this" actions (Analyse ▸ Open PathOut Folder, Journal of Runs PathOut, Output Explorer's `.html`/`.txt` fallback) call; returns False instead of raising, so each caller shows its own message. **A program or script is never opened** (`RUNNABLE_EXTENSIONS`: .exe/.bat/.cmd/.vbs/.js/.ps1/.lnk/.hta/.msi/.sh/.desktop/…) — `os.startfile` would *run* it, and Output Explorer passes whatever sits in a (possibly shared) PathOut — its folder is shown instead (`security.md` #11). **Starting processes**: always an argument list (`QProcess.start(program, [args])`, `subprocess` with a list), never a shell — `tools/check_invariants.py` rejects `shell=`, `os.system`, `os.popen` and single-string `subprocess` commands; the one shell script the GUI writes (Create batch, `batch_file_creator._quote`) doubles `%` and refuses `"`/line breaks. **Links in rich-text views** go through **`open_link` / `make_links_safe(browser)`** (http/https/mailto, local non-program files, `#anchors`; never `setOpenExternalLinks(True)`). `check_invariants.py` also forbids pickle/marshal/shelve/unsafe yaml, `verify=False`, secret-key/JWT literals, and any `setHtml`/`insertHtml`/`setMarkdown`/`appendHtml` without a `# html-safe: <reason>` note (`sast.md` step 4; an `eval`/`exec` rule is deliberately left out)
- **`src/gui/utils/uninstall_helper.py`**: `CWatM_GUI.exe --forget-login` (a child mode dispatched before any Qt import, like `--run-cwatm`) — the uninstaller's helper that drops the keyring login; the `[Code]` section of `installer/CWatM_GUI.iss` asks the user first (default: keep) and then deletes `%LOCALAPPDATA%\CWatM_GUI` and `HKCU\Software\IIASA\CWatM_GUI`. A new place the app stores user data must be added to that section **and** to the privacy notice
- **`src/gui/utils/hang_watchdog.py`**: `HangWatchdog` — a GUI-thread heartbeat plus a daemon thread; when the window has not answered for 4 s the stack of **every thread** goes to `gui.log` (WARNING, again every 10 s, and a line when it answers again). Started in `cwatm_gui.py` after the window shows; it is how a "Not Responding" on a user's machine is located
- **`src/gui/utils/gui_log.py`**: Diagnostic logging — swallowed exceptions go to a rotating `%LOCALAPPDATA%/CWatM_GUI/gui.log` (UI behaviour unchanged)
- **`src/gui/utils/warning_filters.py`**: The third-party warnings the GUI silences — currently only rasterio 1.5.0 × numpy 2.5 ("Setting the shape on a NumPy array has been deprecated", raised inside `rasterio._io.read()` but **attributed to the caller**, i.e. `cwatm/management_modules/data_handling.py:317/654`, so it looks like a CWatM problem). Three nets, because a user's machine may enable DeprecationWarnings (`PYTHONWARNINGS`, IDE, older build): `apply()` installs the message-matched filter **and** exports `PYTHONWARNINGS` (called at the top of `cwatm_gui.py` and of `cwatm_model_runner.py`, before numpy/rasterio/cwatm are imported; `cwatm_process_worker.start()` also puts it in the child's `QProcessEnvironment`), and `LineSuppressor` drops the warning's lines on the way to the output box (`cwatm_process_worker._forward` for every child run — main/Hidden/Batch — and `print_redirector` for in-process prints). Delete the module + its call sites once a fixed rasterio ships
- **`src/gui/utils/window_geometry.py`**: `GeometryMemoryMixin` — persists window size/position of the Analyse/Basin windows via QSettings
- **`src/gui/utils/temp_page.py`**: `TempPageMixin` — temp-file lifetime for the Plotly viewers (Timeseries / Watercycle / Flow Diagram). `_load_temp_page(html, prefix)` writes the rendered page, **deletes the one it replaces** and loads it into `self.web_view`; the window drops its last page in `done()` (the funnel both the X button and Esc reach — a `closeEvent` override alone misses Esc). Those pages inline plotly.js, so each is several MB and each redraw — every tick of a debounced range slider — would otherwise orphan one. Mix it in **before** `GeometryMemoryMixin`/`QDialog`
- **`src/gui/utils/meta_netcdf.py`**: Cached varname → (unit, long_name, description) lookup from `cwatm/metaNetcdf.xml` (editor hover tooltips); also `all_varnames()` (Check settingsfile output-name validation), `output_varnames(high_only=)` (Add output variables — data vars, excluding no-type / `_`-prefixed names, `list(...)` tables and Flag/Number/String scalar types; `high_only` keeps only `priority="high"`), and `dim_of()`/`priority_of()` (the metaNetcdf `dim`/`priority` attributes, parsed alongside the type)
- **`src/gui/widgets/line_number_gutter.py`**: Line-number gutter widget for the settings editor
- **`src/gui/widgets/compare_settings_window.py`**: Tools ▸ Compare settings — `CompareSettingsWindow` (two side-by-side `SettingsEditor` panes; left preloaded from the main window, right has a Load button; differing lines marked red via `diff_rows` + `set_error_rows`)
- **`src/gui/widgets/restore_settings_window.py`**: Tools ▸ Restore settingsfile — `RestoreSettingsWindow` (summary card + NetCDF metadata table + Preview / Compare / Restore / Show Inputfiles / Export, each enabled by what the file actually holds), `SettingsPreviewWindow` and `InputFilesWindow`. Invariant: `read_netcdf_attrs` reads **all** globals in **one** file open, and because CWatM records only an input file's **base name**, existence is resolved through the stored settings file's folders (`candidate_dirs`) — see `CWatM_GUI_Internals.md`

### Module Dependencies
```
cwatm_gui.py
    └── src/gui/components/main_window.py
            ├── src/gui/components/menu_builder.py    (mixin)
            ├── src/gui/components/run_controller.py  (mixin)
            ├── src/gui/components/output_box.py      (mixin)
            ├── src/gui/components/tab_manager.py     (mixin; owns the per-tab
            │       settings_editor.py + line_number_gutter.py + text_display.py)
            ├── src/gui/components/settings_check.py  (mixin; Check settingsfile)
            ├── src/gui/components/find_replace.py    (mixin; Find & Replace)
            ├── src/gui/components/main_window_styles.py (mixin; QSS builders)
            ├── src/gui/components/config_parser.py
            ├── src/gui/managers/date_manager.py
            ├── src/gui/managers/file_manager.py
            ├── src/gui/managers/text_display.py
            ├── src/gui/widgets/options_window.py
            ├── src/gui/widgets/check_data_window.py
            ├── src/gui/widgets/basin_viewer.py
            ├── src/gui/widgets/analysis_timeseries.py
            ├── src/gui/widgets/analysis_netcdf.py
            ├── src/gui/widgets/settings_editor.py
            ├── src/gui/widgets/line_number_gutter.py
            ├── src/gui/utils/progress_clock.py
            └── src/gui/utils/cwatm_worker.py
```

### CWatM Integration
- **Subprocess execution (default)**: `CWatMProcessWorker`
  (`src/gui/utils/cwatm_process_worker.py`) runs the model in a **separate OS
  process** via `QProcess`. Child side: `src/gui/utils/cwatm_model_runner.py`
  (no Qt imports) calls `run_cwatm.mainwarm(settings, ['-lg'], stub)` and talks
  back over stdout: model output streams through unchanged; the model-side
  progress hook fires the stub's `progress_clock.setValue`, emitted as
  `@@CWATM_GUI:PROGRESS:<pct>@@` lines; a final `@@CWATM_GUI:RESULT:...@@` carries
  (success, last_dis). The parent strips the markers and forwards the rest
  **one write per line** to `sys.stdout`/`sys.stderr` (so `PrintRedirector`, the
  `\r` overwrite and dark-red stderr behave exactly like in-process prints).
  Benefits: **Stop is a real `kill()`** (works when the model hangs in C code), a
  segfault cannot take the GUI down, fresh interpreter each run (no
  `sys.modules` purge, no `gc.get_objects()` cleanup). Child command: frozen →
  `_internal/CWatM_model.exe <ini>` (hidden inside `_internal/` so users only see
  `CWatM_GUI.exe`; root location checked for older builds; falls back to
  `CWatM_GUI.exe --run-cwatm <ini>`); source → `python -u cwatm_model.py <ini>`
  (`cwatm_gui.py --run-cwatm <ini>` still works, dispatched before any Qt import).
  **Both entry scripts must stay multiprocessing-safe**: CWatM runs MODFLOW in a
  `multiprocessing` **spawn** child, which re-imports the main script as `__mp_main__`
  with the parent's `sys.argv` — so `cwatm_gui.py`'s `--run-cwatm` dispatch runs only
  under `if __name__ == "__main__"`, and both
  scripts call `multiprocessing.freeze_support()` first (frozen, the spawn child is the
  exe itself with `--multiprocessing-fork`). The source child is `cwatm_model.py`, not
  `cwatm_gui.py`, so the MODFLOW child re-imports a few lines instead of Qt + the GUI.
- **In-process fallback**: the "Run model in separate process" toggle unticked (the
  action still exists and persists `run/subprocess`, but is **not shown in the UI**
  — created standalone in `_init_configure_state`, default ON) → the old
  `CWatMWorker` `QThread` path (same signals
  `finished(bool, object)`,
  `error(str)`, `progress(int)`; cooperative stop + netCDF/file cleanup). The
  worker hands the model a proxy whose `progress_clock.setValue` re-emits the
  `progress` signal (no cross-thread widget calls).
- **Print Redirection System**: custom `PrintRedirector` class captures all stdout and redirects it to the cwatminfo display (immediate, per-print updates).
- **Progress clock**: updated each timestep by a **pre-existing GUI hook inside
  `cwatm/management_modules/output.py`** (model-side integration point — do not edit it,
  per the hard rule) using `dateVar['intStart']`, `dateVar['intEnd']`, `dateVar['curr']` —
  it calls `gui.progress_clock.setValue(pct)`, which both run modes intercept
  (marker line in the subprocess; signal proxy in-process).

### Gamification backend (`accelerator_backend/`)
Optional login + points for full runs + river badges + the Shop + the CWatM Academy
progress, on **IIASA's Accelerator**: the login is Accelerator's (device flow), the data
lives in a small **points service** (an Accelerator interactive routine, address
`accelerator_config.points_service_url()`, override `CWATM_GUI_POINTS_URL`, empty = account
off). **Detail in [`documentation/CWatM_GUI_Account.md`](documentation/CWatM_GUI_Account.md)**;
service routes / storage in [`accelerator_backend/README.md`](accelerator_backend/README.md).
The invariants:
- The GUI holds **no server key** — only the user's own access token, which the service
  verifies against Accelerator (`/user/me`, read-only). The service identifies the caller
  **only** by that token; nothing identity-like in a request body is trusted. Points are
  written only by the service (`/claim`, `/academy`), purchases only by `/buy` /
  `/reward`. No paths or settings content are sent — only the settings **fingerprint**
  (`run_ledger.settings_fingerprint`, `Title`/`PathOut`/`OUT_*` left out) + timesteps; one
  point per distinct setup.
- **Points vs droplets**: **points** (= counted runs + 5 per Academy level) are earned for
  good — they decide the badges and the leaderboard rank; **droplets** (the service's
  `balance` = points − purchases − decay) are spent in the Shop and fade while the GUI is
  unused. Both computed, never stored.
- The refresh token lives only in the **OS keyring** (`accelerator_store.py`);
  `accelerator_auth` is thread-safe; the client is used only from the one `AccountWorker`
  `QThread` owned by `AccountMixin` — never from the GUI thread. Dialogs `submit` and react
  to their own op; they never set the login state. A sleeping service needs 1–2 minutes to
  wake: calls wait long, an unreachable service is `offline` and the offline queue retries.
- The run hook is `run_ledger.add_entry` listeners — a new run path counts by recording it
  in the journal. Offline/failed awards queue in `account_pending.json`, sent only at **the
  same user's** next login.
- A run is written to `account_pending.json` **before** its request is sent and removed when answered; a location counts as sent only when the service answered `recorded` (`_on_location_answer`). No request waits longer than 30 s for an answer (`_wake_service` does the waiting for a sleeping service).
- Run locations go in their own request (`record_location`), **never inside `award_run`**,
  only with consent (default **no** everywhere, checked by the service against the profile)
  and only for `awarded` runs; the service keeps one count per 0.5° cell with **no user and
  no date**. The user's own location is not stored at all.
- **Profile choices** (leaderboard, name, country, run locations) are saved only through `_submit_profile` / `account_remember_choice`, which also remember them locally; the service's profile wins unless it was lost or never got the last change (`_apply_saved_choice`). An `identity_only` status (login / restore) says nothing about points or profile.
- **Consent**: the login dialog's tick is required; the agreed `PRIVACY_VERSION` is sent
  with the first activity ping and kept in the profile with the time. A stored login
  without an agreement to the current version is logged out at start (`account/privacy_agreed`).
- **The privacy notice must match the code** — `tests/test_account_privacy.py` ties them
  (every kind of stored data, the numbers, the processors); changing what is stored or sent
  means changing `documentation/CWatM_GUI_Privacy.md` and `PRIVACY_VERSION`; `tests/test_privacy_hosts.py` also fails for an outside host the policy does not name and for any plain `http://` URL.
- **Deleting**: *Reset my CWatM history* removes everything the service stores for the user
  (the user stays logged in); the Accelerator account itself is Accelerator's — the GUI says
  *contact Accelerator support*. The anonymous aggregates (location counts, the Field Test
  record) contain no user and stay.
- **Guiding principle**: the gamification must never stop a serious user — the
  session-only **Cheat** tick (*Cheat - and get the Expert level without buying it*,
  Preferences ▸ Account) opens every level, logged out too; it is **on at every start**
  (`main_window._cheat_levels = True`, never persisted — an untick lasts one session).

## Technical Details

### Requirements
- Python 3.8+
- PySide6
- Qt framework components
- CWatM model components (for running configurations)
- NumPy / pandas (data processing)
- xarray (for NetCDF data handling in basin viewer)
- rasterio (mask data visualization + EPSG:3857 overlay warping)
- configparser (for INI file processing)
- netCDF4 (for reading NetCDF global attributes in settings restoration)
- **PySide6 QtWebEngine** (basin viewer OpenStreetMap view + Timeseries plot)
- **folium** (basin viewer OSM map) and **plotly** (Analyse ▸ Timeseries line chart)
- **requests** (fetching OSM tiles / downloading Leaflet through Python)
- **pyshp**, **dask**,
  **keyring** (the Accelerator login token) — imported lazily at its call sites; packaging
  notes (keyring backends, the dask trim, GUI-exe-only bundles) in
  [`documentation/CWatM_GUI_Build.md`](documentation/CWatM_GUI_Build.md)

### Key Components
- **CWatMMainWindow**: Main application window with split-panel layout
- **ConfigParser**: Handles INI file parsing, validation, and formatting
- **DateManager**: Manages date input widgets and validation
- **FileManager**: Handles all file operations (load, save, save as)
- **TextDisplayManager**: Manages text display area and cursor operations
- **PrintRedirector**: Custom stdout redirector for real-time output capture in cwatm_gui.py
- **OptionsWindow**: Dedicated window for managing boolean configuration options
- **ProgressClock**: Circular progress indicator showing CWatM execution progress
- **CWatMWorker**: Threaded worker for non-blocking CWatM model execution
- **BasinViewer**: Advanced NetCDF basin data visualization with coordinate display
- **CheckDataWindow**: Data validation window for checking CWatM configuration files with NetCDF comparison
- **CWatM Integration**: Direct access to CWatM model execution through `cwatm.run_cwatm`

### File Formats Supported
- INI configuration files (.ini)
- Text files (.txt)
- NetCDF files (.nc) for data validation and comparison
- CSV files (.csv) for check results output
- All file types (*)

## Installation
```bash
pip install -r requirements.txt          # runtime (pinned, UTF-8)
pip install -r requirements_build.txt    # + PyInstaller, only for building the exe
pip install -r requirements_dev.txt      # + pytest, only for running the tests
python cwatm_gui.py
```
Do **not** install the GDAL wheel — the rasterio wheel ships its own GDAL (see
`requirements.txt` and `CWatM_GUI_Build.md`).

The application starts in maximized window mode for optimal viewing of configuration files.

### Running on Linux (source run; the exe/installer are Windows-only)
**The complete guide is [`cwatm_gui_linux.md`](cwatm_gui_linux.md)** — system packages
per distro (including the no-root unpack path), the venv, `gui.sh`, remote displays
(Xming/VcXsrv/X2Go/VNC/WSLg) and a troubleshooting section for every error seen so far.
The invariants that belong here:
- **`gui.sh`** is the Linux counterpart of `gui.bat`/`gui.vbs`: interpreter order
  `$CWATM_GUI_PYTHON` → `$VIRTUAL_ENV` → `venv2/` → `venv/` → `python3` (a shared
  checkout's `venv/` is the **Windows** one — `Scripts/python.exe`, no `bin/python` —
  hence `venv2/`), a readable refusal when PySide6 or Qt's **system** libraries are
  missing (`ldd` on `libqxcb.so`; only a warning for the QtWebEngine set, since just the
  map/plot windows need it), and `--check` as the one-command diagnosis. It exports the
  **software-GL** environment (`QT_OPENGL=software`, `LIBGL_ALWAYS_SOFTWARE=1`,
  `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu --disable-gpu-compositing
  --disable-software-rasterizer --no-sandbox`) plus `QT_X11_NO_MITSHM` on a non-local
  `DISPLAY` — that is what makes a forwarded X11 session usable at all, because every
  map/plot window is QtWebEngine = Chromium. `QT_XCB_GL_INTEGRATION=none` is **opt-in**
  (`CWATM_GUI_XCB_NO_GL=1`): it is what produces *"Cannot create platform OpenGL
  context, neither GLX nor EGL are enabled"*.
- **`.gitattributes` pins `*.sh` to LF** — a CRLF shebang makes bash fail with
  `bad interpreter: …^M`.
- **Library clashes are the recurring Linux failure mode**: a wheel (rasterio bundles
  curl/krb5 in `rasterio.libs/`) or a conda env ships a second copy of a system library,
  and the loser of the load order cannot resolve a symbol — `ffi_type_uint32`
  (libwayland-server via QtWebEngine → the viewers die) and `krb5_ser_context_init`
  (libgssapi_krb5 via curl/GDAL → rasterio/netCDF4 die). `CWATM_GUI_PRELOAD_SYSLIBS=1`
  puts the distribution's copies first (`_CLASH_LIBS` in `gui.sh`), and `--check`
  test-imports the whole stack and names the fix.
- **Interpreter version**: the pins are resolved for 3.12, but nothing in the GUI or in
  `cwatm/` imports a stdlib module removed in 3.13 (checked against the full PEP 594
  removal list), so a newer Python only risks a *wheel* being missing — install with
  `--only-binary=:all:` and relax that one pin.
- **What differs on Linux**: `%LOCALAPPDATA%` does not exist, so `gui.log` and the run
  ledger fall back to the temp dir (`gui_log.py` / `run_ledger.py`) — point
  Preferences ▸ Run History at a permanent folder. Opening a file/folder goes through
  `src/gui/utils/open_path.py` (see Core Modules), never `os.startfile`. The frozen-exe
  child-process paths never apply: from source the model child is
  `sys.executable -u cwatm_model.py <ini>`, which is also the way to run the
  model **headless** with no Qt at all.

### Building a release — `build_release.ps1`
**Full detail (spec contents, installer, version scraping, signing) in
[`documentation/CWatM_GUI_Build.md`](documentation/CWatM_GUI_Build.md).** The rules:
- The venv is **`venv/`**; `gui.bat` / `gui.vbs` start the GUI from source with
  `pythonw.exe` (the model child is forced to console `python.exe`).
- Spec: **`cwatm_gui_dir.spec`** (one-folder). Code ships **only in the PYZ**; it builds
  `CWatM_GUI.exe` **and** `CWatM_model.exe`, which is moved into **`_internal/`** —
  never rename `_internal`. Do not trim `dask.widgets`.
- **Never build on P:** — always through the script, which builds in the local copy
  `C:\work\CWatM_GUI` (a build artefact, never a working copy; `sync` overwrites it)
  and copies `dist\CWatM_GUI` + the setup back (`copyback` is not optional — the shipped
  exe is the copied-back one):

```powershell
pwsh -NoProfile -Command "& '.\build_release.ps1'"                    # full release
pwsh -NoProfile -Command "& '.\build_release.ps1' -Steps sync,build"  # exe only
pwsh -NoProfile -Command "& '.\build_release.ps1' -ForceVenv"         # after a pip install
```
  (`-Command`, not `-File` — with `-File`, `-Steps a,b` arrives as one string.) Steps:
  `venv` · `sync` · `build` · `installer` · `copyback`.
- **Version**: only `__version__ = "X.YZ"` in `src/gui/__init__.py` (one line); the
  About dialog and the `.iss` read it. **`/creategui` adds a build letter** and counts
  it up per build (`1.14` → `1.14.a` → `1.14.b` …, `z` → `aa`;
  `.claude/skills/creategui/bump_build.ps1`, restored with `-Set <old>` when the build
  fails); only the `X.YZ` part is changed by hand. Keep the installer's fixed `AppId` GUID.
- Installer: `installer/CWatM_GUI.iss` (Inno Setup 7, per-user, no admin); `ISCC.exe` is
  at `C:\Apps\Inno Setup 7\` or `%LOCALAPPDATA%\Programs\Inno Setup 7\`.

### Watercycle template scripts (repo root — canonical balance computation)
The two Analyse water-balance windows do **not** invent their own maths — each
**ports** the balance computation from a stand-alone template script that lives in
the repo root (run directly against a `WaterCycle_areasum_monthtot.csv`). Keep the
widget in sync with its template when the CWatM water-balance variables change.
**Row convention** (`WatercycleWindow._load_data`/`_select_station`, shared by Flow
Diagram): the csv may be daily, monthtot or annualtot — the row length (`_row_days`,
`_rows_per_year`, `_period_unit`) comes from the date spacing. CWatM writes a row as
storage + `cellArea` = **last value**, discharge = the period's **mean m³/s**, fluxes =
**total** (`cwatm/.../output.py`), so the basin area is `cellArea_sum_m3[0]` as is and a
discharge volume is `m³/s × row days × 86400`. A csv of an older CWatM (cellArea and
discharge summed over the days — recognised by a cellArea that varies between rows) is
normalised to that convention on load. The templates below still describe the old
summed layout:

- **`Watercycles1.py`** → **Analyse ▸ Watercycle** (`analysis_watercycle.py`,
  `_build_figure`). Reads the csv with `pd.read_csv(csv, skiprows=3)`; `cellArea`
  is `cellArea_sum_m3[0] / days_in_month[0]` (the monthly cell-area is summed over
  the month's days). Builds the `Vars` table (flux/store, grouped into Inputs /
  Outputs / Storage / Evapotranspiration / Transpiration), sums fluxes over the
  window and takes the store change (`end − baseline`), then assembles the Plotly
  **Sunburst** (mm/yr = `Σm³ / cellArea × 1000 / nyears`; discharge kept as m³/s).
- **`sankey_waterbalance_month.py`** → **Analyse ▸ Flow Diagram**
  (`analysis_flowdiagram.py`, `_build_figure` + `_build_balance_links` +
  `build_sankey`). Same csv/`cellArea` convention; builds a `bal` dict of long-term
  **mm/yr** averages per variable, derives the rain/snow runoff split, and defines
  the fixed-layout **Sankey** nodes (`Precipitation → Rain/Snow → Soil / Groundwater
  / Runoff → Waterbodies → Discharge`, plus Withdrawal / Consumption / Glacier) and
  the link list. Colour/gradient helpers (`_adjust_color`, `build_sankey`,
  `_GRADIENT_JS`) are ported verbatim.

Both GUI widgets differ from their template only in that they run over the
**slider-selected month window** (not a hardcoded year range) and read the station
lon/lat + settings `Title` from the csv header instead of hardcoded strings.

## Tests & CI

```bash
pytest                       # the whole suite (~290 tests)
python tools/check_invariants.py    # the structural rules below, no dependencies
python tools/check_requirements.py  # every requirements file parses, -r includes resolve
python tools/import_all.py          # import all of src/gui + build the main window
```

`tests/` covers the **pure logic** — the layer that is otherwise only ever exercised by
hand: `cell_formula` (the ast whitelist, and that `is_formula` does not over-claim),
`cell_fill`, `metrics`, `var_dims`, `i18n` (catalog rules, the shipped CSV's consistency, a live en→de→en switch), `tab_manager.next_copy_path`, `temp_page`,
`run_ledger`, and the **Check settingsfile semantic pass** (`settings_check`, run on a
bare host object — its only `self` use is a pure method, so it needs no window).
`conftest.py` sets `QT_QPA_PLATFORM=offscreen` before the first PySide6 import, so
nothing needs a display.

Two rules for this suite:
- **Match the code, not the assumption.** Where a test disagreed with the code, the code
  was checked against `cwatm/` first — `OUT_TSS_Daily = none` really is an error, because
  CWatM's sentinel test is `!= "None"`, case-sensitive (`configuration.py:249`).
- **A known defect gets an `xfail(strict=True)`, never a softened assertion** — the suite
  stays green, the bug stays recorded, and a fix turns the xfail into a failure instead
  of rotting.

Three invariants the suite exists to hold (each a defect it caught — see
`CWatM_GUI_History.md`):
- **A cell value that is only numbers joined by `-` or `/` is data, not arithmetic**
  (`cell_formula._DATA_NOT_FORMULA_RE`). `1-2`, `10-2020`, `2026-08-13` are ids, ranges
  and dates, written to the workbook as typed. A leading `=` still computes them — that
  is Excel's rule too — and `cell_fill._as_number()` agrees about the same cell.
- **`$` is stripped before `ast.parse`** (`cell_formula._strip_abs_marks`), so an
  absolute reference works standalone (`=$B$2`) and not only inside a range.
- **A journal row is identified by its `uid`** (`run_ledger.make_entry` /`_entry_key`),
  so two parallel runs of the same file stay distinct; the (ts, settings, pathout) key
  is only the fallback for journals written before the uid existed.

`tools/check_invariants.py` enforces what this file states as always-true: no silent
`except: pass`, no literal exotic line separator (e.g. U+2029 — write it as an escape)
in a source file, no `os.startfile` outside `open_path.py`, and no heavy import on the startup path.
`.github/workflows/ci.yml` runs all of it plus a Windows job that installs the pinned
stack and imports every GUI module, and a **`secrets`** job: gitleaks (version + SHA-256
pinned in the workflow) over the whole git history with **`.gitleaks.toml`** — default
rules plus the Google session cookie (the GUI holds no server key). GitHub secret scanning + push protection are on for
the repo as well. A **`bandit`** job runs Bandit (`.bandit.yaml`, version pinned in
`requirements_dev.txt`) on `src cwatm_gui.py cwatm_model.py tools` - explicit targets,
**never `exclude_dirs`** (Bandit matches them as path substrings: `cwatm` excluded the
whole `cwatmpublic` repo) - listing every finding and **failing only on HIGH severity /
MEDIUM+ confidence**. A Bandit suppression is written `# nosec B110` with
`# B110 accepted: <why>` on the line above (`check_invariants.py` enforces both). The SAST roadmap is `sast.md`, the findings register `security.md`.

## Development Notes
- Built with PySide6 for cross-platform compatibility
- **Fast startup / lazy imports**: at launch only PySide6 + the light
  GUI modules are imported — `basin_viewer` (numpy/xarray/rasterio/QtWebEngine) and
  `check_data_window` (→ `cwatm.run_cwatm` → pandas/netCDF4) are imported
  lazily at their call sites, and `cwatm_gui.py` warms the heavy stack up in a
  background daemon thread ~0.5 s after the window shows. **Keep it that way**: do
  not add module-level imports of cwatm / xarray / rasterio / plotly to
  `main_window.py` or anything it imports at the top level. The frozen splash
  closes only after `window.show()`.
  **Lazy-importing the module is not enough on its own** — the module's *own* top
  level must stay light too, because `basin_viewer` is imported as soon as any
  settings file is loaded into a tab (gauge-in-mask check), which happens during
  `CWatMMainWindow.__init__`. So `xarray`/`rasterio` are imported **inside** the
  functions that use them, `cwatm.run_cwatm` only in the coordinate-MaskMap branch,
  and the construction-time tab defers its check (`defer_warnings=True` →
  `QTimer.singleShot(0, …)`). Right after `CWatMMainWindow()` returns, none of
  `basin_viewer`/`xarray`/`rasterio`/`cwatm.run_cwatm` may be in `sys.modules`.
  **The QtWebEngine pre-warm view must hang off its own never-shown top-level
  `QWidget`** (`WA_DontShowOnScreen`), never the main window — embedding the first
  `QWebEngineView` into the visible window recreates its HWND (a visible flash). Both
  stories: `CWatM_GUI_History.md`.
  **`CWATM_GUI_STARTUP_PROFILE=1`** (env var, optional) times the milestones from module
  top through main-window construction/show, entering the event loop, and the
  background warm-up / QtWebEngine pre-warm — logged at **DEBUG to `gui.log` only**,
  never printed to the console or the output box (`cwatm_gui.py`, `_profile()`; the
  `gui_log` import/logger itself is created lazily, only when the flag is set, so the
  `--run-cwatm` child-process path is unaffected when it is off). On a rebuilt frozen
  exe with warm OS caches, main-window construction (not the two warm-up delay
  constants) is the dominant startup cost — the delays fire at their configured offsets
  and the work they gate (pandas/cwatm.run_cwatm/xarray/rasterio import, QtWebEngine
  pre-warm) is effectively free once it runs.
- Settings editor is plain text at all times (`QPlainTextEdit` + `QSyntaxHighlighter`) — what you save is exactly `toPlainText()`, folding only hides blocks
- Implements real-time date validation with signal connections
- Modular architecture allows for easy extension and maintenance
- **Unsaved-changes styling**: the Save / Save As buttons are recoloured light blue via `_set_save_dirty` whenever there are unsaved edits
- **Real-time Print Capture**: Custom stdout redirection system for immediate output display
- **Global Exception Handling**: Comprehensive error handling prevents application crashes
- **Thread Safety**: All CWatM operations run in separate threads with proper signal handling
- **Resource Management**: Automatic cleanup of file handles and NetCDF datasets after an interrupted run **of the in-process fallback only** (`cleanup_file_operations` returns at once unless `_in_process_run_used` is set - it closes every open file of the process, so it must never run for a subprocess run or just because a window closes; `tests/test_file_cleanup_scope.py`); the process std streams, the `gui.log` stream and the run-log handle are protected from this cleanup (`_protected_file_objects`)
- **Diagnostic log**: swallowed/guarded exceptions are recorded in `%LOCALAPPDATA%/CWatM_GUI/gui.log` (rotating, via `src/gui/utils/gui_log.py`) — check it when "nothing happened". **Qt's own messages land there too** (`cwatm_gui._install_qt_message_handler`, installed in `_create_app` before the `QApplication`): a warning/critical is logged **with the Python stack that triggered it**, plus Qt's own `QMessageLogContext` (category/file/line — usually only filled in a debug build) and a **widget line** (`focus=` / `under-mouse=` / `active-window=`, class + objectName). The stack names the call site when Python caused it; when the stack stops at `app.exec()` the message came from **inside Qt's C++ event loop** and the widget line is the only clue left. (`QFont::setPointSize: Point size <= 0 (-1)` comes from a **pixel**-sized font reaching a Qt style that asks for its point size - e.g. `QDateEdit.setCalendarPopup` under the app font - so the **app font is set in points** (`typography.apply_app_font`: the body px converted at the screen's logical dpi), like the QToolButton `pt` rule in the Colour themes note.) Chromium/QtWebEngine messages arrive from C++ callbacks the same way. **Three lines are filtered off the console** (`expected_messages`) because they are Chromium complaining about the configuration `_configure_qtwebengine` deliberately asks for — *"Sandboxing disabled by user"* (`--no-sandbox`, set only where it is needed (`web_assets.sandbox_must_be_off`), e.g. to launch `QtWebEngineProcess.exe` from a network share), *"--use-gl=angle is set with --disable-gpu. Expect troubles!"* and *"GPUInfo not initialized on GpuInfoUpdate"* (software WebGL with the GPU off). They are still recorded in `gui.log` at DEBUG, and **`CWATM_GUI_QT_VERBOSE=1`** puts them back on the console. Never silence a message here without that pairing: filtered means *logged elsewhere*, not lost. The message is still written to the **real** console (`sys.__stderr__`, `None`-guarded for `pythonw.exe`) and never to the redirected `sys.stderr`, so a run from a terminal looks unchanged and Qt chatter stays out of the CWatM output box
- **Native Qt Graphics**: Custom drawing routines for high-performance data visualization

## Data Visualization internals → `documentation/CWatM_GUI_Internals.md`

The rendering/interaction deep dives for the map & plot viewers live in
[`documentation/CWatM_GUI_Internals.md`](documentation/CWatM_GUI_Internals.md):
**Basin viewer** (infra `basin_viewer.py` + folium Show Basin `basin_viewer2.py`) ·
**Timeseries** · **NetCDF** · **Watercycle** · **Flow Diagram**. Their module files are
listed in [Core Modules](#core-modules); the always-true rules they depend on
(EPSG:4326, the shared `osmtile://` handler, the fast-startup / theme-token rules) stay
in this file.




