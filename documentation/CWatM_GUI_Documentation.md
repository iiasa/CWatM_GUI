# CWatM GUI — Documentation and User Manual

## Version 1.20

A graphical user interface for the **Community Water Model (CWatM)** developed by
IIASA. The application lets you load, edit, validate and run CWatM settings files,
inspect the model set-up on a map, edit the reservoir/crop Excel workbook, and
visualise the model results — all without leaving the GUI. A guided course, the
**CWatM Academy**, introduces new users step by step.

> The screenshots show version 1.20 with the example set-up `Danube_1min/Morava`
> (`settings_morava_1min.ini`, 2010-2019) and its output folder, plus a scenario of it with
> deeper soil (`soildepth_factor = 1.5`) for the comparison views.

---

## Table of Contents

1. [Introduction](#1-introduction)
2. [Installation and Requirements](#2-installation-and-requirements)
3. [Getting Started](#3-getting-started)
4. [User Interface Overview](#4-user-interface-overview)
5. [Menus and Keyboard Shortcuts](#5-menus-and-keyboard-shortcuts)
6. [Editing Settings](#6-editing-settings)
7. [Gauges, Mask and PathOut Checks](#7-gauges-mask-and-pathout-checks)
8. [Check settingsfile](#8-check-settingsfile)
9. [Running the Model](#9-running-the-model)
10. [Show Basin](#10-show-basin)
11. [Check Data](#11-check-data)
12. [Excel Editor (Crops / Reservoirs)](#12-excel-editor-crops--reservoirs)
13. [Result Analysis](#13-result-analysis)
14. [Configuration and Appearance](#14-configuration-and-appearance)
15. [CWatM Academy](#15-cwatm-academy)
16. [CWatM Account, Badges and the Shop](#16-cwatm-account-badges-and-the-shop)
17. [Plugins](#17-plugins)
18. [Working with Claude](#18-working-with-claude)
19. [Building the Executable and Installer](#19-building-the-executable-and-installer)
20. [Troubleshooting](#20-troubleshooting)
21. [Versioning](#21-versioning)

---

## 1. Introduction

CWatM is a large-scale hydrological model. Its behaviour is driven by a plain-text
**settings file** (`.ini`) that points at input maps/meteo, defines the simulation
period, and switches processes on/off. This GUI wraps the whole workflow:

- a **syntax-highlighted editor** for the settings file with folding, bookmarks,
  change tracking and duplicate-key detection;
- convenience fields for the **dates, PathOut, MaskMap and Gauges** that write back
  into the settings automatically;
- **validation** tools (gauge-in-mask, PathOut existence, missing-file checks,
  Check Data);
- a one-click **Run** that streams the model output live with a progress clock and a
  discharge sparkline — plus **Windowed** runs in parallel, **Batch** runs of many
  scenarios, and a **Journal** of every past run;
- an **Excel editor** for the reservoir/crop workbook;
- **map and plot** windows to inspect the basin and the results, including several
  views of the **water balance** (sunburst, Sankey, chord, weekly and annual fluxes, the
  full balance of every part of the water cycle);
- **plugins** that add their own menu entries: low-flow analysis, Word reports, animated
  river maps, explanations by Claude, and your own;
- the **CWatM Academy**, a guided ten-level introduction with a small map game;
- an optional **CWatM account** with points, river badges, a leaderboard and a Shop.

The account is optional: loading, editing, running and analysing work without it. Only the
CWatM Academy, the leaderboard, the Shop and runs on Accelerator need a login.

---

## 2. Installation and Requirements

**Requirements**: Python 3.10+ (3.12 recommended), PySide6 (incl. QtWebEngine), NumPy,
pandas, xarray, rasterio, netCDF4, folium, plotly, openpyxl, requests, and the CWatM
model package. The optional **MODFLOW** coupling needs `flopy` + `xmipy` (and the
MODFLOW 6 `libmf6` library); the optional **CWatM account** uses `keyring`.
All pinned versions are in `requirements.txt`.

```bash
pip install -r requirements.txt          # runtime (pinned)
pip install -r requirements_build.txt    # + PyInstaller, only to build the exe
pip install -r requirements_dev.txt      # + pytest, only to run the tests
python cwatm_gui.py                       # run from source
```

Do **not** install a separate GDAL wheel — rasterio ships its own GDAL.

A pre-built **`CWatM_GUI.exe`** (one-folder build) or the per-user **installer**
(`CWatM_GUI_Setup.exe`) can be run with no Python installation. See
[Building the Executable and Installer](#19-building-the-executable-and-installer).

**Linux**: the GUI runs from source (the exe and installer are Windows-only). Start it
with `./gui.sh`; `./gui.sh --check` diagnoses a missing library. The full guide —
system packages, the virtual environment, remote X displays (X2Go, VNC, Xming, WSLg) and
troubleshooting — is in `cwatm_gui_linux.md` in the GUI folder.

---

## 3. Getting Started

1. Start the application (`python cwatm_gui.py` or `CWatM_GUI.exe`). The window opens
   **maximised**.
2. **File ▸ Load .ini** (Ctrl+O) and pick a settings file — or drag a `.ini`/`.txt`
   file onto the window, or start `CWatM_GUI.exe <settings.ini>`.
3. The settings appear in the editor on the right; the dates, MaskMap, Gauges, PathOut and
   Excel fields on the left are filled in from the file, and a small map shows the basin.
4. Edit as needed, then **RUN CWATM ▸ Run CWATM** (Ctrl+R).

New to CWatM? Click **CWatM Academy** in the menu bar — it walks you through loading,
checking, running and analysing a model in ten short levels ([§15](#15-cwatm-academy));
it needs a CWatM account login.
The **skill level** button next to the editor (Beginner / Advanced / Expert) decides how
much of the settings file and of the menus you see; start with Beginner and switch up
when you need more.

![Main window with a settings file loaded](figures/screenshot_loaded.png)

---

## 4. User Interface Overview

- **Banner** (top): the CWatM logo and title and the IIASA emblem. It can be hidden with
  **Preferences ▸ Display ▸ Show Header** to give the panels more room.
- **Menu bar** (directly below the banner): the whole application is menu-driven - see
  [Menus](#5-menus-and-keyboard-shortcuts). Its right corner holds the **Shop** button
  (once you own the Breg badge), the **account** button (*Log in*, or your name with your
  points and droplets) and **⋮** (Preferences).
- **Left panel**: one card with everything that describes the run:
  - the **Start / Spin / End** dates, each with a 📅 calendar button;
  - **MaskMap**, **Gauges**, **PathOut** and **Excel** (the workbook of
    `Excel_settings_file`; the **green arrow** opens it in the [Excel editor](#12-excel-editor-crops--reservoirs));
  - a **small map** of the basin (blue; orange in *Mikhail*) with the gauges (red dots). The strip below it gives
    the basin's **Area** and the run's **Days**; hovering it also shows the length of the
    basin. **Click the map** to open Show Basin. The slim handle **‹ / ›** at its left edge
    slides the map out and in, which leaves more room for the editor.
- Below the card: the **RUN CWATM** button with a *changed-fields* hint and the warnings,
  the **output box** (a read-only, copyable log of the run), the circular **progress
  clock** and the live **discharge sparkline**.
- **Right panel**: the **settings editor** (plain text with syntax colours, line numbers,
  fold markers and bookmarks), with the **tab bar** above it - one tab per open settings
  file ([§6](#6-editing-settings)). The row of **icon buttons** holds Save, Save As, Fold
  All, Unfold All, Top, Down, Font+ and Font-; hover an icon to read its name. Right of them
  sits the colour-coded **skill-level** button (green Beginner, blue Advanced, gray Expert -
  click to cycle). The small **#** above line 1 hides or shows the line numbers.

Drag the grip between the two panels to give either side more room.

---

## 5. Menus and Keyboard Shortcuts

Menu bar (left → right): **File · Settings · Tools · RUN CWATM │ Analyse ·
Plugins │ Configure · CWatM Academy · Help · Info**. Recently opened files
are listed directly in the **File** menu, and **CWatM Academy** is a
clickable button, not a dropdown.

Some entries depend on the **skill level**: *Beginner* hides the advanced ones (marked
*Adv.* below), and a few are shown to *Expert* only. Nothing is removed — switch the
level and they come back.

Inside the longer menus the items are grouped under **bold section headers** (for
example Settings has *View · Find & Replace · Edit · Bookmarks & Changes · Check &
Compare*; Tools has *Basin & Gauges · Outputs · Setup & Data*).
**Configure** holds *Preferences…*, the settings window described in
[§14](#14-configuration-and-appearance) (the **⋮** button on the far right of the menu bar
opens it too), and *Plugins…* ([§17](#17-plugins)). The **Plugins** menu appears a few seconds
after the start, once a plugin has added an entry.

![The Tools menu with its section headers](figures/screenshot_menubar.png)

| Menu | Item | Shortcut | Action |
|------|------|----------|--------|
| File | Load .ini | **Ctrl+O** | Load a settings file |
| File | Reload | **Ctrl+L** | Reload the current file from disk |
| File | Save .ini | **Ctrl+S** | Save to the current file |
| File | Save As | **Ctrl+Alt+S** | Save to a new file |
| File | Change Working Dir | — | Pick the folder that relative paths in the settings resolve against |
| File | (recent files) | — | Up to **6** recently opened settings files, listed directly in the File menu between Save As and Exit |
| File | Exit | — | Quit (prompts if there are unsaved changes) |
| Settings | Fold All / Unfold All | **Alt+0 / Alt+Shift+0** | Collapse / expand all sections |
| Settings | Top / Down | **Alt+T / Alt+D** | Jump to start / end of the file |
| Settings | Find | **Ctrl+F** | Open the Find & Replace window on the Find tab |
| Settings | Find next / Find previous | **F3 / Shift+F3** | Repeat the last search forwards / backwards (wraps) |
| Settings | Replace | **Ctrl+H** | Open the Find & Replace window on the Replace tab |
| Settings | Undo / Redo | **Ctrl+Z / Ctrl+Y** | Undo/redo editor **and** left-window field changes |
| Settings | Toggle Bookmark | **Ctrl+F2** | Bookmark the current line (orange gutter dot) |
| Settings | Next / Previous Bookmark | **F2 / Shift+F2** | Jump between bookmarks (wraps) |
| Settings | Clear all Bookmarks | **Ctrl+Shift+F2** | Remove every bookmark |
| Settings | Goto last change | **F5** | Jump to the most recently changed line |
| Settings | **Check settingsfile** | **F4** | **Toggle:** flag missing files/paths (relabels to *Clear checking*); press F4 again to clear — see [§8](#8-check-settingsfile) |
| Settings | Compare settings | — | Side-by-side diff of two settings files (differing lines orange, synced scrolling, Next/Previous Diff); both sides stay aligned while you edit. With several tabs open, the **active** tab and the tab next to it are preloaded |
| Settings | **Compare Tab** | **F8** | *(Expert only)* **Toggle:** colour every line that differs from the neighbouring tab light green, **in both tabs**, right in the editor; F8 again clears it — see [§6](#6-editing-settings) |
| Tools ▸ *Basin & Gauges* | Show Basin | — | Basin viewer on an OSM map — see [§10](#10-show-basin) |
| Tools ▸ *Basin & Gauges* | Set max Gauge | — | Set Gauges to the largest-upstream point in the mask |
| Tools ▸ *Outputs* | Create PathOut Folder | — | Create the resolved PathOut directory (CWatM does not create it) |
| Tools ▸ *Outputs* | Add output Watercycle | — | *(Adv.)* Add `OUT_TSS_AreaSum_Daily = WaterCycle` — the input of the Watercycle views |
| Tools ▸ *Outputs* | Add output WaterBalance | — | *(Adv.)* Add `OUT_TSS_AreaSum_Daily = WaterBalance` — the input of Full Waterbalance |
| Tools ▸ *Outputs* | Add output variables | — | Insert an output variable that fits the current `[OPTIONS]` on an `OUT_…` line — grouped by topic, searchable by name/unit/description, **✓** on what the file already writes, and array variables ask which index (e.g. *1 - grassland*) |
| Tools ▸ *Setup & Data* | Change Options | — | *(Adv.)* Boolean `[OPTIONS]` window |
| Tools ▸ *Setup & Data* | **Excel Crops/Reservoirs** | — | *(Adv.)* Open the settings Excel workbook — all its sheets (*Crops*, *Reservoirs*, *Reservoirs_downstream*, …) on tabs below the table — see [§12](#12-excel-editor-crops--reservoirs) |
| Tools ▸ *Setup & Data* | Check Data | — | *(Adv.)* Validate the settings by running CWatM's data checks (in the background, with its output and a sortable/filterable result table) |
| Tools ▸ *Setup & Data* | Restore settingsfile | — | *(Adv.)* Open a CWatM output `dis*.nc`: summary card + all its metadata, **preview** the settings file stored inside, **compare** it with the loaded one, restore it to a new file, list **and check** its input files |
| RUN CWATM | Run CWATM | **Ctrl+R** | Run / stop the model |
| RUN CWATM | Run CWatM + error message | — | The same run with CWatM's `-e` flag: an error message names the code line where the error happened |
| RUN CWATM | **Journal of Runs** | — | *(Adv.)* Table of past runs; open results, show the log, reload settings, re-run, compare settings or results — see [§9](#9-running-the-model) |
| RUN CWATM | Windowed Run CWatM | — | *(Adv.)* *Run CWatM in a separate window* — its own process, several in parallel — see [§9](#9-running-the-model) |
| RUN CWATM | **Batch Run…** | — | *(Adv.)* Run many scenarios from the loaded file (base .ini + per-row overrides, N in parallel) — see [§9](#9-running-the-model) |
| RUN CWATM | **Run CWatM on Accelerator…** | — | *(Adv.)* Run the model on IIASA's Accelerator instead of your PC — see [§9](#9-running-the-model) |
| RUN CWATM | Create batch | — | *(Expert only)* Write a Windows `.bat` that runs the current settings file without the GUI |
| Configure | **Preferences…** | **Ctrl+,** | The window holding **every** GUI setting, on eight pages — see [§14](#14-configuration-and-appearance) |
| Configure | **Plugins…** | — | *(Adv.)* Turn plugins on or off, install, uninstall and reload them — see [§17](#17-plugins) |
| _(menu bar)_ | **⋮** | — | The button on the far right of the menu bar — opens the same Preferences window |
| Analyse | Open PathOut Folder | — | Open the resolved PathOut directory |
| Analyse | **Output Explorer** | — | Browse PathOut; double-click a result to open the right viewer |
| Analyse | Timeseries | — | Plot a result `.csv` (+ Load observed / metrics, range slider, Flow duration / regime) |
| Analyse | NetCDF | — | Show a result `.nc` on a map (+ Fast/Total timeserie, Compare A−B, mean/percentile, Save as .tif) |
| Analyse ▸ Watercycle | Watercycle | — | Water-balance **sunburst** (visible at every level) |
| Analyse ▸ Watercycle | Flow Diagram | — | *(Adv.)* Water-balance **Sankey** |
| Analyse ▸ Watercycle | Chord Analysis | — | *(Adv.)* The same flows as a **chord diagram** (experimental) |
| Analyse ▸ Watercycle | Mean Weekly Fluxes | — | *(Adv.)* Mean seasonal cycle, week by week, one panel per component (experimental) |
| Analyse ▸ Watercycle | Annual bars | — | *(Adv.)* One stacked column per complete year |
| Analyse | Full Waterbalance | — | *(Adv.)* Balance table + sunbursts of **every** part of the water cycle (needs the WaterBalance csv) |
| Plugins | (one sub-menu per plugin) | — | *(Adv.)* The entries of the running plugins — see [§17](#17-plugins) |
| CWatM Academy | (button) | — | The guided introduction — see [§15](#15-cwatm-academy) |
| Help | CWatM GUI Documentation / Features / **FAQ** | — | This manual / the feature tour / common questions & troubleshooting |
| Help | Writing plugins | — | *(Adv.)* The guide for writing your own plugin |
| Help | Privacy policy | — | What the GUI stores on your PC, which servers it contacts, and what the optional CWatM account keeps |
| Help | CWatM Homepage | — | Open the CWatM website in your browser |
| Help | CWatM GUI Forum | — | Questions, problems and ideas: the GUI's GitHub issues page |
| Info | About CWatM | — | Versions of the GUI and of the bundled CWatM model (GitHub branch + commit) |
| Info | World Map | — | Where CWatM has been run (anonymous counts per 0.5° cell) — see [§16](#16-cwatm-account-badges-and-the-shop) |
| Info | Leaderboard | — | *(only while logged in)* Ranking of the users who opted in |

While CWatM is running the GUI stays fully usable (you can analyse results, browse the
ledger, edit another tab, …) — only **Save** is disabled, because the run uses the
file on disk. **Save As** still works.

---

## 6. Editing Settings

The editor **is** the settings file at all times — what you save is exactly what you
see. Highlights:

- **Syntax highlighting**: section headers bold, comments grey, `True`/`False` in
  blue/red. Hovering a CWatM variable name shows its unit / description.
- **Folding**: double-click a `[SECTION]` header (or the ▾/▸ gutter marker) to
  collapse it; folded sections are still saved and searched.
- **Bookmarks**: mark lines (Ctrl+F2 or click a line number) and jump with F2 /
  Shift+F2. Preferences ▸ Editor & Dates ▸ *Bookmark Change* can auto-bookmark changed lines.
- **Change tracking**: lines that differ from the last save get a **light-blue**
  background; **Goto last change** (F5) jumps to the most recent edit.
- **Duplicate keys** are drawn in a **strong red** — CWatM flattens all sections into
  one dictionary, so a repeated key silently overrides the earlier value. (This is a
  deeper red than the light-red used by Check settingsfile for a missing file.)
- **Left-window fields** (dates, PathOut, MaskMap, Gauges, Excel) auto-apply into the
  settings after a short debounce (without saving to disk); a blue hint right of RUN
  CWATM lists which fields differ from the file. Undo/Redo cover these too.
- **Date fields**: click a date (or its 📅 button) to open the calendar. **‹ / ›** step a
  month, **« / »** a year, and a click on the year lets you type it; **Today** jumps to
  today. A click on a day only selects it: **OK**, Enter or a double-click takes it over,
  **Cancel**, Esc or a click outside leaves the date as it was. The coloured dots mark the
  other two dates (green Start, orange Spin, red End), and days outside your forcing data are
  dimmed. A draggable **timeline** below the fields can be switched on in **Preferences ▸
  Editor & Dates ▸ Date timeline**.

  ![The calendar of the End date](figures/screenshot_calendar.png)
- **Change Options** (Tools) lists the boolean `[OPTIONS]` flags as tick boxes, grouped
  by topic, with a **filter box**, a **Changed only** tick, a **dot** on everything you
  changed and **Revert all** to undo the lot. Hover the small **ⓘ** beside an option to
  read what it controls and what True/False mean. **Add option…** offers switches CWatM
  understands that your file does not define yet. The window is not modal, so the editor
  stays visible; ticking a box is a single **Ctrl+Z** away, and a comment written after
  the value is preserved.

![Options window](figures/screenshot_options.png)

### Several settings files at once (tabs)

The bar above the editor holds **one tab per settings file**, so a base run and its
variants can be open side by side. A loaded file — from **File ▸ Load .ini**, the recent
files, or dropped onto the window — goes into the **active** tab; the small **+** right
of the last tab opens an empty one for the next file.

- **The active tab is what everything works on**: RUN CWATM, the date / PathOut /
  MaskMap / Gauges fields, Check settingsfile, Show Basin, Check Data, Compare, the Excel
  editor and the Analyse windows all use the file of the tab you are looking at.
  Switching tabs swaps the whole left panel with it.
- **Each tab keeps its own** undo history, bookmarks, folded sections, changed-line
  highlights and Check-settingsfile marks. A tab with unsaved edits shows a **`*`**;
  **Save** only ever writes the active tab, and on exit you are asked once per unsaved
  file.
- **The same file can only be open once.** Loading a file another tab already has brings
  you to that tab, and *Save As* onto another tab's file is refused — two tabs on one
  file would mean two versions of the text, and the second save would quietly discard the
  first tab's work.
- **Close** a tab with the **✕** that appears on it under the mouse; **reorder** tabs by
  dragging them.

**Right-click a tab** for:

| Item | What it does |
|------|--------------|
| **Delete Tab** | Close it (asking about unsaved changes). Deleting the last tab empties it instead. |
| **Copy Tab** | Write what the tab currently shows — unsaved edits included — to a new file in the same folder (`settings.ini` → `settings_2.ini`) and open it in a new tab next to it. |
| **Run CWatM** | Run **this tab's** settings file (as saved on disk) in its own **Windowed Run** window — independent of the main run and of the other tabs, so a second scenario can run beside the first. See [§9](#9-running-the-model). |
| **Link scrolling** | Scroll this tab and the **previous** one together and keep the **same sections folded** in both, so switching between them lands you on the same lines. Greyed out on the first tab; ticking several in a row links them all. |

Two comparisons use the tabs: **Settings ▸ Compare Tab (F8)** colours every line that
differs from the neighbouring tab light green **in both tabs** (F8 again clears it,
nothing is written), and **Settings ▸ Compare settings** opens with the active tab left
and the neighbouring tab right.

![Two tabs — the Morava set-up and a scenario — with Compare Tab (F8) colouring the lines that differ](figures/screenshot_tabs.png)

![Compare settings: the active tab left, its neighbour right](figures/screenshot_compare_settings.png)

Tabs belong to the **Expert** skill level and can be switched off in **Preferences ▸
Editor & Dates ▸ Use Tabs** (on by default) — that hides only the bar, never the open
files. With **Load previous settings at start** (Preferences ▸ Startup & Model) ticked,
all open tabs are reopened on the next start.

### Adding output variables

**Tools ▸ Add output variables** picks what CWatM should write, without looking anything
up in the documentation. Opening it **jumps the editor to the end of the file** (as
*Settings ▸ Down* does), because `[OUTPUT]` is the last section — the `OUT_…` lines you
are about to add to are then on screen, and so is the cursor a click inserts at.

- Only the variables that **fit your `[OPTIONS]`** are listed (no glacier output when
  glaciers are off), **grouped by topic** — snow, meteo, evaporation, soil, groundwater,
  lakes, routing, water demand, crops, balance totals, static maps.
- The **filter box searches the unit, long name and description as well as the name**,
  so *evapo* finds `actualET`.
- A **✓ (green, bold)** marks every variable your settings file already writes; the
  tooltip names the `OUT_…` keys and lines it appears on, and clicking it again removes
  it. **Only variables already in the settings file** turns the list into an overview of
  your outputs.
- Variables marked **`[index]`** are arrays — `actualET` is calculated per land cover and
  must be written `actualET[1]`. You are asked which one **by name** (*1 - grassland*,
  *0,2 - top soil layer, irrPaddy*), so an index can no longer be wrong or forgotten.
  Check settingsfile flags a wrong index from the same table.
- **Left-click** inserts at the editor cursor (on an `OUT_TSS_…` / `OUT_MAP_…` line);
  **right-click** chooses output type and time step and creates the key if needed.
- By default only the recommended (high-priority) variables are shown; **Load all
  Variable** shows all ~580. What your file already uses is listed either way, and the
  list re-reads the file whenever you come back to the window — there is no Refresh
  button.

![Add output variables](figures/screenshot_add_output.png)

---

## 7. Gauges, Mask and PathOut Checks

The GUI continuously validates the **live** field values (not just the saved file):

- **Gauge-in-mask**: the Gauges field text is **blue** when every gauge lies inside
  the basin, **red** if any is outside. It works for a file-based MaskMap *and* a
  coordinate-based one (the basin is generated on the fly).
- A **warning label** right of RUN CWATM shows problems in red, e.g. *"Gauge is not
  inside the basin!"* or *"PathOut does not exist!"*.
- **Tools ▸ Set max Gauge** places the gauge on the largest-upstream cell in the mask.
- **Tools ▸ Create PathOut Folder** creates the resolved output directory.

![Gauge-not-in-basin warning](figures/screenshot_gauge_warning.png)

---

## 8. Check settingsfile

**Settings ▸ Check settingsfile** (F4) scans the settings as shown in the editor and
checks every value that can be identified as a **filename or path** (a `$(…)`
placeholder, a data-file extension such as `.nc/.tif/.map/.txt/.csv/.xlsx`, or an
absolute path). Placeholders are resolved from the other settings entries. **It is a
toggle** — after a scan the menu item becomes **Clear checking**; press **F4** again to
remove all the marks and bookmarks (your own bookmarks are kept).

Lines are colour-coded by severity:

- **Red + bookmarked** — the file/folder **does not exist** at all. Press **F2 /
  Shift+F2** to jump between them. Keys whose name starts with **`path`**
  (`PathRoot`, `PathOut`, `PathMaps`, …) are treated as **directories** and checked
  strictly.
- **Light orange, no bookmark — wrong extension.** The file exists but under a
  **different raster extension** than written (e.g. the value says `cellarea.map` but
  `cellarea.nc` is on disk). A likely typo, not a hard error — so it is a soft mark.
- **Dimmed light orange, no bookmark — not read.** A missing file that CWatM will not
  actually read is not flagged as an error, only dimmed. This covers:
  - a section whose `[OPTIONS]` switch is **off** (e.g. `[GLACIER]` with
    `includeGlaciers = False`), or an individual key whose gating option is off;
  - a **value-gated** file, e.g. `averageDischarge` / `averageBaseflow` are read only
    when `swAbstractionFrac < 0`; with `swAbstractionFrac ≥ 0` a missing one is dimmed;
  - **groundwater-MODFLOW input** (`PathGroundwaterModflow*` and the files routed
    through it — `modflow_basin`, `topo_modflow`, …), which is normally preprocessed
    and optional.

**Semantic checks** run too: the simulation **date ordering**
`StepStart ≤ SpinUp ≤ StepEnd`; **option dependencies** — an option switched **on** whose
required keys are missing **or point to a non-existent path** (e.g.
`modflow_coupling = True` with a bad `path_mf6dll`) — the **option line itself** is
marked, not just the path line; the validity of every `OUT_…` **output key and its
variable names**, including the **index** an array variable needs (`actualET` →
`actualET[1]`, the same table *Add output variables* offers the indices from); and
whether the run window fits inside the **meteo forcing** data's
time range (reading the precipitation/temperature NetCDFs' time axis) — catching the
common *"StepEnd is past my forcing data"* crash **before** you waste a run.

A concise summary — **only the problem lines**, with each category explained — is
written to the output box.

![Check settingsfile: a missing workbook marked red and bookmarked, the summary in the output box](figures/screenshot_check_settings.png)

---

## 9. Running the Model

**RUN CWATM ▸ Run CWATM** (Ctrl+R) starts the model; the same item becomes **Stop**
while it runs.

- Output streams **live** into the output box (per-timestep date + discharge
  overwrite a single line, as on the console); errors show in dark red.
- The **progress clock** shows the percentage plus **elapsed** and estimated
  **remaining** time, frozen as *run time* / *failed after* / *stopped after* at the
  end.
- **Run mode**: the model runs in its **own OS process** — Stop is an immediate kill
  (works even if the model hangs in C code) and a model crash cannot take the GUI down.
- **Live discharge sparkline**: next to the progress clock, a small plot of the
  discharge at the first gauge over the last ~3 months. The trace is brightest on the
  right (newest) and fades out towards the left. Every so often a little animal
  (Preferences ▸ Display ▸ **Select animal**) swims along the trace.
- **Output-box log file** (Preferences ▸ Output): the run log can be appended to a file
  (`<PathOut>/cwatm_out.txt` by default, or a custom path).
- **Run CWatM + error message** runs the same model with CWatM's `-e` flag: when it
  fails, the error message also shows the code lines where the error happened — useful
  when reporting a problem.
- **Output entries are checked before the run starts**: an `OUT_…` entry CWatM would
  refuse (anything but a variable name with numeric indices) stops the run at once,
  with the lines named, instead of failing after the model has been set up.

Every finished run — main, Windowed or Batch — is recorded in the **Journal of Runs** (below).

![A run in progress: progress clock with elapsed / remaining time, the live discharge sparkline, and the output box](figures/screenshot_run.png)

### Run CWatM on Accelerator

**RUN CWATM ▸ Run CWatM on Accelerator…** runs the model on **IIASA's Accelerator** instead
of your PC. It needs the Accelerator login (the account button) and access to an Accelerator
project that holds your input data.

- By default the job uses **the settings open in the GUI**, as shown in the editor. In
  *Project and settings source* you can name another project, or a settings file that already
  lies in the project.
- **Nothing is uploaded or copied**, so the paths in the settings must point to data in the
  project (`/mnt/wdrv/…`). When the Accelerator drive is mounted as **W:** on your PC, the GUI
  reads such paths from there, so the small map and the checks work too.
- **Run on Accelerator** starts the job. The window shows its log, a progress circle and, at the
  end, the project folder with the results. **Download and open the results** saves
  them in a folder of your choice and opens the Output Explorer.
- **Mount** connects the project as drive W: on your PC, for small tests that run here.
- **Stop watching** ends only the watching - the job itself goes on.

![Run CWatM on Accelerator](figures/screenshot_accelerator.png)

### Create batch *(Expert)*

**RUN CWATM ▸ Create batch** writes a Windows `.bat` file that runs the **current
settings file** exactly the way Run CWATM does — the same model, from the same working
directory — but without the GUI, e.g. to start it on another machine or from a
scheduler. You choose where to save it (suggested name `Run_<settings>.bat`), and the
folder opens afterwards. The batch runs the file **on disk**, so unsaved edits are
pointed out first.

### Windowed Run CWatM

**RUN CWATM ▸ Windowed Run CWatM** opens a small **separate window** that runs CWatM on
a settings file in its **own process**, independent of the main window — so the main
GUI stays fully usable and **several Windowed Run windows can run at once** (e.g. to run
different settings files in parallel).

Each window opens **pre-loaded** with the settings file currently open in the main
window (shown in **bold green**); a **Load** button picks a different `.ini`, **Use
current** takes whatever the main window has loaded now, and an `.ini` can be dropped
onto the window. Press **Run CWatM** (it toggles to **Stop CWatM** while running) and the
run streams into that window's own output box, with a progress bar and elapsed/remaining
time; the run is recorded in the Journal of Runs like any other.

The **⚙ gear button** (right of Load) chooses **which CWatM** the window runs:
- **Use predefined** (default) — the model installed with the GUI, e.g.
  `C:\Apps\CWatM_GUI\_internal\CWatM_model.exe`;
- **User defined** — type (or **Browse…** for) another model: a `CWatM_model.exe`
  (`P:\watmodel\CWatM_model.exe`), a CWatM folder, a `run_cwatm.py`, or a whole command
  line such as `python P:\watmodel\cwatmpublic\develop\run_cwatm.py`. The settings file
  and the flag `-l` are added at the end; the green line below the field shows the command
  that will run, or why it cannot.

Nothing changes until you press **Apply** (enabled only for a real change and a
command that can run); **Close** discards what was not applied. The applied choice is
remembered, and it applies **only to Windowed Run CWatM** — unless you also tick the red
**"WARNING: Expert only. Use this model for the main RUN CWATM too"** (only possible with
User defined): then the main **RUN CWATM** button and **Run CWatM + error message** run
that model as well (with `-l`, resp. `-l -e`). The main window then shows
**⚠ User-defined CWatM: …** in red right of the RUN button, and the output box names the
model at the start of every run. Untick the box to get the standard CWatM back. Batch
Run always uses the predefined model. A user-defined model that is not the GUI's own
`CWatM_model.exe` reports success by its exit code, and its progress bar follows the
date of the per-timestep output line.

Two other places open the same window on a file of their own: a **right-click on a
settings tab ▸ Run CWatM** ([§6](#6-editing-settings)) runs that tab's file, and the
Journal of Runs' **Re-run** starts a past run again.

![Windowed Run CWatM running a scenario](figures/screenshot_windowed_run.png)

### Batch Run

**RUN CWATM ▸ Batch Run…** runs **many scenarios** derived from the loaded settings
file. A **table** where each row is a scenario:

- a **Scenario** name and its own **PathOut** (defaulted to `<base PathOut>_<name>` so
  runs don't collide; the folder is created automatically);
- per-scenario **key = value overrides** — add a column with **Add key column**, which
  takes the key from the settings-editor's **cursor line** (put the cursor on the key
  you want to vary, e.g. `SnowMeltCoef`, then press the button).

Set **Parallel runs** (1 = sequential) and press **▶ Run all**; each row shows a live
**Progress / Status**. **Stop all** kills everything; **Clear** starts fresh. The
scenario table is **remembered** between sessions. Each finished scenario is written to
the Journal of Runs.

For a **parameter sweep** (sensitivity analysis / manual calibration), press **Sweep…**
and enter one `key: values` line per parameter — the values as a **list**
(`SnowMeltCoef: 3.5, 4.0, 4.5`) or a **range** `min:max:step` (`3.5:4.5:0.5`). Several
keys generate the **full grid** of combinations; the rows (with their own PathOut per
combination) are filled in for you.

![Batch Run](figures/screenshot_batchrun.png)

### Journal of Runs

**RUN CWATM ▸ Journal of Runs** is a sortable, filterable table of your **past runs**
(main, Windowed and Batch) — time, Title, PathOut, duration, success and last discharge.
Runs **still in progress** appear live at the top, the scenarios of one Batch Run fold
into **one row**, and the last column is a **Note** you can type into. Select a run and
use the **File / Action / Clean** menus or the right-click menu:

- **Open results** — its PathOut in the Output Explorer (or the folder itself);
- **Show log** — the run's output log;
- **Load settings** — reopen its settings file in the main window;
- **Re-run** — start it again in a Windowed Run window;
- **Compare settings** — mark **two** runs (Ctrl/Shift+click) and diff the settings each
  one actually used (a snapshot is kept per run, so the diff is correct even if you edit
  the file later); **Compare results** overlays the same result `.csv` of
  the marked runs in one Timeseries plot;
- **Delete entry** / **Clear Journal**, and **Export CSV** of the table.

Where the ledger is stored and how long runs are kept are set in **Preferences ▸ Run
History** (default: keep 60 days under
`%LOCALAPPDATA%\CWatM_GUI`).

![Journal of Runs](figures/screenshot_runledger.png)

---

## 10. Show Basin

**Tools ▸ Show Basin** opens the basin viewer — a Leaflet (**EPSG:4326**) map with the
`ups.nc` upstream-area river network and the catchment **mask** overlaid on an OSM
basemap, drawn in native lon/lat (no reprojection blur). Projected x/y grids (e.g.
UTM33) are shown on the raw x/y without an OSM basemap.

![Show Basin](figures/screenshot_basin.png)

- **Markers**: red pins = the gauges (numbered `1..N`, taken from the Gauges box),
  a blue **M** = the mask-start, black = the last clicked cell. Hovering a gauge shows
  its **name** (from `GaugesNames` in the settings, matched to `Gauges` in order),
  coordinates and upstream area.
- **Click** anywhere to read the coordinates, basin area and mask state in the strip
  under the map.
- **Buttons** (also in the **Mask** and **Gauge** menus): Hide/Show Mask, Create new
  Mask, **Copy Mask**, Zoom to Mask, Clear Gauge / Create Gauge / **Copy Gauge**
  (accumulate several gauges, then commit them all to the Gauges box). Create new Mask
  and Copy Mask generate the basin behind a small progress window. The **File** menu loads a **GeoJSON**
  or **Shapefile** overlay (e.g. a basin outline). **Clicking a gauge pin removes
  it** from the working list. **Copy Mask** also removes from Gauges every station
  that lies outside the new mask (typically left over from the previous basin); if none
  is left, the mask outlet becomes the gauge.
- **Data ↔ Terrain slider** (on the map, bottom left): left shows only the data, the middle
  the data over the full map, right only the terrain. The start value comes from
  **Preferences ▸ Display ▸ Initial map transparency**. A **Basemap** dropdown switches the
  map style (OSM, Topographic, Terrain, Terrain dark, Dark).

---

## 11. Check Data

**Tools ▸ Check Data** runs CWatM's own data checks against the settings (input maps,
resolutions, extents) and lists any trouble in a table. It works only with a
**file-based MaskMap** (not coordinates) — with a coordinate MaskMap the **Run Check**
button is disabled and says why. It can also compare against an existing discharge
NetCDF, and **Restore settings from discharge map** opens that file in
[Restore settingsfile](#137-restore-settingsfile--what-a-result-file-remembers).

> **Check Data overwrites the results in PathOut.** CWatM opens its output files during the
> check too, so the files of an earlier run are replaced by files with one day only. If you
> want to keep them, enter another PathOut and save before you press **Run Check**. When
> PathOut holds results, the GUI asks before it starts the check.

The check **runs in the background**: the window (and the rest of the GUI) stays usable
while it reads every input file, with an elapsed-time counter, and **CWatM's output
appears in the log pane** below the table — including the traceback when something
fails. Because CWatM reads the settings **from disk**, unsaved changes are pointed out
before the check starts, with the option to save first.

The result table can be **sorted** by any column and narrowed with the **filter box**;
rows with a problem are tinted across their whole width, and the line above the table
counts them (*"312 rows · 7 not valid · 3 date mismatches"*). **Select trouble** keeps
only those rows, **Copy Table** and **Export CSV** take what is on screen, and a
**double-click on a row jumps to that key** in the settings editor. The result CSV is
written to `<PathOut>/check_cwatm1.csv` by default.

![Check Data](figures/screenshot_checkdata.png)

---

## 12. Excel Editor (Crops / Reservoirs)

**Tools ▸ Excel Crops/Reservoirs** — directly below *Change Options* — opens the workbook named in the
settings `Excel_settings_file` in an editable table that **reproduces the sheet's cell
colours** (fill and font).

- **Sheet tabs**: just like in Excel, a **tab bar below the table** (above the
  "N rows × M columns" line) lists **all** the workbook's sheets — *Crops*,
  *Reservoirs*, *Reservoirs_downstream*, *Reservoir_transfers*, … Click a tab to switch;
  a sheet holding unsaved edits is marked with a `*` on its tab.

  ![Excel Crops](figures/screenshot_excel_crops.png)

  ![Excel Reservoirs](figures/screenshot_excel_reservoirs.png)

- Cells are **editable**; **Save / Save As** write the edits of **every** sheet you
  changed back through the workbook, **preserving all other sheets and styling**.
  **Reload** re-reads the workbook from disk and **Load** opens a different `.xlsx` in
  the same window (both ask first if there are unsaved edits). Very large sheets load
  instantly (the table is lazy — only the visible cells are read).

- **Closing with unsaved edits** asks **Save / Discard / Cancel** and names the sheets
  that still hold changes, so nothing is lost by closing the window.

- **Loading does not freeze the GUI**: the workbook is read in the background — the
  window shows *Loading …* and comes alive when the file is there. This is what you
  notice with a workbook on a network drive, where reading a megabyte can take half a
  minute.

### Working in it like in Excel

| What | How |
|------|-----|
| **Formulas** | Type `2+3.5`, `2 + I3`, `=(A1+B1)/2`, `=SUM(C2:C10)`. The cell shows the **result**; clicking into it shows the formula again, and it recalculates when a referenced cell changes. Functions: `SUM`, `AVERAGE`, `MIN`, `MAX`, `COUNT`, `ABS`, `ROUND`, `INT`, `SQRT`, `EXP`, `LN`, `LOG10`, `LOG`, `MOD`, `POWER`; ranges like `A1:B10` work inside them. A bad formula shows `#NAME?`, `#DIV/0!`, `#VALUE!`, `#SYNTAX` or `#CYCLE`. Prefix with `'` to keep the text as it is. |
| **Copy / paste** | Select one cell or a block, **Ctrl+C** (or **Ctrl+X**), put the cursor somewhere and **Ctrl+V**; **Delete** clears the selection. The same four are on the **right-click menu** over the cells. The clipboard format is tab-separated text, so you can paste into — and from — Excel, a text editor or the settings file. A paste that runs past the last row or column **extends the sheet**. |
| **Fill handle** | Select one or more cells and drag the **small square at the bottom-right corner** down, up, left or right. **A single cell fills its value into all the others.** From two or more cells a series is continued: numbers with a constant step (`1, 3` → `5, 7, …`), `Crop1, Crop2` → `Crop3, Crop4`, month/weekday/quarter names, and anything else repeats the block. |
| **Marking a whole line** | Click a column letter or a row number to mark the whole line — a full-line selection is shown in a **stronger gray** than an ordinary cell range. |
| **Whole columns and rows** | **Right-click a column header** for *Copy column*, *Insert empty column left / right*, *Paste N columns left / right* (it makes room for the block instead of overwriting) and *Delete column*. **Right-click a row number** for the same, with *above / below*. Marking several columns (or rows) first makes every action work on all of them. Deleting asks first when there is data in the line, and the question tells you whether **Ctrl+Z** can bring it back (only a very large deletion cannot be undone — then **Reload** is the way back). |
| **Where a copied column may go** | A full column or row can only be copied with **Copy column / Copy row in the header menu** (Ctrl+C over cells copies just those cells). Such a copy remembers what it is and where it came from, so a copied **row** is never offered as a column to paste, and a column can only be pasted back into **the sheet it was copied from** — the menu entry stays visible but greyed out, and its tooltip says why. A plain block of copied cells has no such restriction. |
| **Wide text columns** | No column is ever wider than about **120 characters**, and a column of text is shown at **half** that width and **wraps**, so the numeric columns stay visible. Drag the column border to make it wider or narrower — the text re-wraps and the rows re-height. |
| **Text that does not fit** | is **cut off at the column's edge** (with a `…`) — it is never drawn across the next column, where it would sit on top of that column's content. Widen the column to read the rest. Columns are sized to their content **and their header**, and a few known columns get a guaranteed minimum (the reservoir IDs in *Reservoir_transfers*, the description column of *Reservoirs*). |
| **Symbol bar** | Top left of the window: **⧉ copy · ✂ cut · 📋 paste · 🗑 delete │ B bold │ ↶ undo · ↷ redo**. Each button does exactly what its shortcut does, and is greyed out while it cannot be used (nothing selected, empty clipboard, nothing to undo). |
| **Bold** | Mark one or more cells and press **B** in the symbol bar (or **Ctrl+B**): the cells turn bold, and pressing it again on cells that are all bold takes the bold off. It is written into the workbook when you save, and **Ctrl+Z** undoes it like any other change. |
| **What is marked** | Marked cells are shown in **dark gray**; a whole marked column or row in an even darker shade, so the two are easy to tell apart. |
| **The header row** | The sheet's first row sits above the table and **never scrolls** — clicking it or spinning the mouse wheel over it scrolls the table underneath instead, so the header cannot get lost. It is **editable up there**: double-click a header cell (or press F2, or simply start typing) to rename a column; the change is undoable and is written when you save. Marking cells in the header row and pressing **B**, Delete, Ctrl+C/X/V or Ctrl+Z works on the header row, not on the table below — the buttons and shortcuts always act on the part you last worked in. |
| **Undo / redo** | **Ctrl+Z** undoes and **Ctrl+Y** (or Ctrl+Shift+Z) redoes — cell edits, pastes, fills, clears, **and** inserted or deleted whole columns and rows, up to 200 steps. Every sheet keeps its own history, and undo keeps working after a Save. |

> **Note** — a formula is saved as its **computed value**. CWatM reads these sheets with
> pandas/openpyxl, which cannot evaluate a stored formula, so writing the number is what
> keeps the workbook usable as model input. The formula stays live while the window is
> open.

---

## 13. Result Analysis

The **Analyse** menu visualises CWatM results. Each plot window can **Save HTML** — the
current plot as a self-contained page — and **Save PNG** — the plot as an image, at
the resolution set in **Preferences ▸ Editor & Dates ▸ PNG dpi** (default 150; 300
gives twice as many pixels in each direction). Save PNG is a button left of Save HTML,
or **File ▸ Save PNG** in Timeseries and NetCDF (a NetCDF map is saved as it is shown
on screen); Full Waterbalance has no PNG. Every file dialog opens in the output
folder (PathOut).

| Analyse ▸ … | Opens | Needs |
|-------------|-------|-------|
| Output Explorer | a browser of the output folder | – |
| Timeseries | a line chart of a result `.csv` | any CWatM `.csv` result |
| NetCDF | a map of a result `.nc`, animated over time | any CWatM `.nc` result |
| Watercycle ▸ Watercycle / Flow Diagram / Chord Analysis | the water balance as sunburst / Sankey / chord diagram | WaterCycle csv |
| Watercycle ▸ Mean Weekly Fluxes / Annual bars | the seasonal cycle / one column per year | **daily** WaterCycle or WaterBalance csv |
| Full Waterbalance | the balance of every part of the water cycle | WaterBalance csv |

The **WaterCycle csv** comes from `OUT_TSS_AreaSum_Daily = WaterCycle`, which **Tools ▸
Add output Watercycle** writes into your settings; the **WaterBalance csv** from **Tools ▸
Add output WaterBalance**. Wherever a window shows a station's lon/lat, the **nearest
city** and its distance follow it (e.g. *lon: 16.61, lat: 48.91 - 26 km from Břeclav
(CZ)*) — offline, from GeoNames' list of places with more than 15,000 people.

**Moving the timeline with the keyboard**: in every Analyse window with a timeline the
**Left / Right** arrow keys move it by one step - the handle used last (marked with a ring),
or the timestep in the NetCDF window.

### 13.1 Output Explorer

**Analyse ▸ Output Explorer** is a browser of the resolved **PathOut** folder:
**double-click** a result and it opens in the matching viewer — `.nc` → NetCDF map,
`WaterCycle*.csv` → sunburst, other `.csv` → Timeseries. It turns "run → analyse" into
one click instead of a file dialog.

![Output Explorer](figures/screenshot_outputexplorer.png)

### 13.2 Timeseries

**Analyse ▸ Timeseries** plots a result `.csv` (e.g. `discharge_daily.csv`) as a line
chart. Multiple columns are shown one at a time (Forward/Backward); **Action ▸ Compare**
overlays another result file; **File ▸ Save as csv** exports the shown series in the
CWatM result-CSV format. **Action ▸ Flow duration / Flow regime** open the column on
screen in its own window ([§13.4](#134-flow-duration-and-flow-regime)).

- A **range slider** below the plot shrinks the displayed period from either end.
- **Load observed** overlays an observed series (a CWatM `.csv` or a simple
  `date,value.csv`) and shows goodness-of-fit metrics — **KGE / NSE / PBIAS / RMSE** —
  computed over the period the slider selects. This is the model-evaluation step you no
  longer need Excel/Python for.

![Timeseries](figures/screenshot_timeseries.png)

### 13.3 NetCDF

**Analyse ▸ NetCDF** shows a result `.nc` (e.g. `discharge_daily.nc`) as a raster
overlay on an OSM map (EPSG:4326). A **timestep slider + Play** scrubs through time; a
**colour-scale** selector (menu **Display**), **Log scale** toggle and the **OSM
transparency** slider (directly below Play) tune the display. Click a cell to read its value. The gauges appear as small
numbered red pins: the ones stored in the file itself (global attribute `Gauges`,
written by the run with each gauge's name and upstream area), or - for an older file
without it - the Gauges of the settings file. Hovering a pin shows the gauge's
**name** and its **upstream area**. Clicking a shape loaded with **File ▸ Load JSON / Load shape** shows
its attributes; for a **point** the popup also offers **Make this point a gauge** and
**Make all points to gauges** (every point of that file). They become selected points
just like clicked cells: numbered pins that the Timeseries, Flow duration and Flow
regime actions use, and a left click on a pin removes it again.

- **Left-click** a cell (or a gauge pin) to select it as a numbered point; click more
  cells to add stations, and click a selected cell or its pin again to remove it.
- Plot the selected cells' series with **Fast Display Timeserie** (quick — the map's
  timesteps only, with gaps) or **Total Timeseries** (every timestep — can take a while,
  so a progress bar with a **Cancel** button shows while it reads). **Right-click the
  map** for the same Action menu; **Remove gauges** clears every selected point.
- **Compare A−B** loads a second `.nc` on the same grid and shows the **difference**
  (this − other) per timestep on a red/blue diverging scale — ideal for comparing two
  scenarios you just ran. **Log scale** on a difference map is symmetric around zero:
  no change stays white, the sign decides red or blue, and small differences become
  visible next to the large ones. **Clear compare** returns to the single-file view.
- **File ▸ Load netcdf** opens another `.nc` - starting in the current file's folder - in
  the same window.
- **Calculate mean** / **Calculate percentile** (Action menu) turn the whole time axis
  into one map - the mean, or a percentile you enter (e.g. 50 for the median) - saved as
  a new NetCDF in the original's folder (suggested `discharge_mean.nc` /
  `discharge_50_percentile.nc`). It keeps all metadata of the original and records its
  name, folder and creation time; the map then shows the new file.
- **Save as a .tif** writes the map of the shown timestep as a GeoTIFF
  (`<name>_<ddmmyyyy>.tif`).
- **File ▸ Load JSON / Load Shapefile** draw an outline (e.g. a basin border) on the map.
- A grid in projected x/y coordinates (e.g. UTM) is shown on its own x/y, without the
  OSM map.

![NetCDF with three selected points](figures/screenshot_netcdf.png)

![Compare A−B with Log scale: Morava minus a scenario with deeper soil, January 2011](figures/screenshot_netcdf_compare.png)

### 13.4 Flow duration and Flow regime

Both plot **one series** — the column on screen in Timeseries, or the **last point you
clicked** on the NetCDF map. **Flow duration** ranks each year's values into an
exceedance-probability curve; **Flow regime** shows the seasonal cycle (day-of-year or
month-of-year). Every year is a thin line plus a black cross-year **average**, with
buttons to hide the single years, show light-gray 0–100 % / 40–60 % **percentile
bands**, save the per-year table as csv, or save the plot as HTML. Opened from
Timeseries, the window follows the range slider's period.

![Flow duration](figures/screenshot_flowduration.png)

### 13.5 The Watercycle views

**Analyse ▸ Watercycle ▸ …** holds five views of the same water balance of the basin.
They share **Backward / Forward** buttons when the csv holds several stations (title =
the settings `Title`, subtitle = the station's lon/lat and nearest city), a **month range
slider** that sets the analysed period, **Save HTML** and **Save CSV** (the numbers
behind the plot). When the run did not limit abstraction (`limitAbstraction = False`),
the demand the model could not meet counts as an input *Fossil groundwater* (Sankey:
*Other source*) and what of it is lost as an output *Unmet demand lost*.

#### Watercycle

The overall water balance as a **sunburst** (Inputs / Outputs / Storage /
Evapotranspiration / Transpiration) in mm/year, river discharge in m³/s. **Save CSV**
saves every part's volume (km³), mm/year and percent for the shown station and period
(suggested `watercycle.csv`).

**Right-click a sector ▸ Timeseries** plots that sector month by month over the whole
file — fluxes in mm/month, storage in mm, discharge in m³/s. **Add to timeseries**
draws another sector into the last opened one (discharge is converted to mm/month once
it is not alone).

![Watercycle](figures/screenshot_watercycle.png)

#### Flow Diagram

The same water balance as a **Sankey** flow diagram (Precipitation → Rain/Snow →
Soil/Groundwater/Runoff → Waterbodies → Discharge, plus withdrawal, consumption,
glacier and channel evaporation). Click a node to highlight its branch; **right-click a
node or flow ▸ Timeseries / Add to timeseries** works as in Watercycle. **Save CSV**
saves one row per flow (from, to, mm/year) as `flowdiagram.csv`.

![Flow Diagram](figures/screenshot_flowdiagram.png)

#### Chord Analysis *(experimental)*

The flows of the Flow Diagram as a **chord diagram**: every part of the water cycle is an
arc, every flow a ribbon whose width is the amount. **Click an arc**: the 1st click keeps
only its flows, the 2nd only the inflows, the 3rd only the outflows, the 4th (or a click
on the background) shows everything again.

![Chord Analysis](figures/screenshot_chord.png)

#### Mean Weekly Fluxes *(experimental)*

The **mean seasonal cycle** of a **daily** WaterCycle or WaterBalance csv: for every week
of the year the mean over all years of the slider period, one filled panel per component
on a shared January–December axis (fluxes in mm/week, storages in mm). The **⚙ gear**
picks the panels from ~50 components; the choice is remembered.

![Mean Weekly Fluxes](figures/screenshot_weeklyfluxes.png)

#### Annual bars

The components of a **daily** WaterCycle or WaterBalance csv summed per **complete
year**: one **stacked column per year** in mm/year (a storage as its annual mean in mm).
The **⚙ gear** works as in Mean Weekly Fluxes, with its own remembered choice
(default: Surface Runoff, Interflow, Baseflow — how the runoff splits, year by year).
The colours can also be told apart by colour-blind readers; from the seventh component on
they are repeated with a hatch pattern.

![Annual bars](figures/screenshot_annualbars.png)

### 13.6 Full Waterbalance

**Analyse ▸ Full Waterbalance** checks the balance of **every part** of the water
cycle, not just the overall one. It reads `WaterBalance_areasum_daily.csv` (add the
output with **Tools ▸ Add output WaterBalance** and run CWatM) and shows in one
scrolling page:

- the **sunbursts** of the parts, in the thematic chapters below;
- at the bottom the **table** of all parts - In, Out, storage change and balance error in
  mm/year; an error above 1e-3 of the inputs is **red** - and the parts that are not a
  balance or are not drawn.

| Chapter | Sunbursts |
|---------|-----------|
| Overview | Total, summer and winter half-year, green and blue water |
| Storage | storage change, where the water is stored (the mean storage in mm, not a change) |
| Snow and glacier | snow, glacier |
| Interception and soil | interception, infiltration, soil, the three soil layers, soil per land cover |
| Evapotranspiration | evapotranspiration, potential and actual, by land cover |
| Groundwater | groundwater, the MODFLOW layers, recharge by land cover |
| Runoff, rivers and lakes | runoff concentration, origin of the river water, direct runoff by land cover, channels, lakes, reservoirs, routing |
| Water demand and use | demand and supply, use by source and sector, irrigation and other use, withdrawal by sector, wastewater |

![Full Waterbalance: the first sunbursts](figures/screenshot_full_waterbalance.png)

The **gear wheel** at the top right chooses the sunbursts. **Apply** puts the choice into
effect, **Done** does so and closes the window, and closing it with the X changes nothing. The
choice is remembered; **Reset** goes back to the default. Sunbursts this run cannot have (for
example glacier or MODFLOW) are listed but greyed. ET, recharge and direct runoff *by land
cover* are off by default.

![The gear window of Full Waterbalance](figures/screenshot_fullwb_gear.png)

**Green and blue water** follows the definition of
[IWMI](https://www.iwmi.org/topics/blue-water/). It splits the **precipitation on land** into

- **green water** - stored in the soil and going back to the air from soils, plants and other
  land surfaces;
- **blue water** - going to rivers, lakes and aquifers (direct runoff, interflow,
  groundwater recharge).

Worldwide the split is about 60 : 40. Irrigation is blue water used a second time, not
precipitation, so it is left out. How much of it evaporated is estimated from its share of the
water entering the soil of each land cover.

A **month slider** fixed above the page sets the period, **Backward / Forward** switch
the station, **Save HTML** keeps the whole page and **Save CSV** the table. A long run's
WaterBalance csv is large, so reading it may take a moment.

### 13.7 Restore settingsfile — what a result file remembers

Every CWatM discharge/ET output file carries the **complete settings file** and the
**list of input files** the run used. **Tools ▸ Restore settingsfile** opens such a
`dis*.nc` and shows what is inside — a **summary card** (Title, when it was created,
which CWatM version, which settings file) above the full attribute table:

- **Preview settingsfile** — read the stored settings in a read-only editor, with the
  usual colouring and folding, *before* deciding anything. From there: **Save as…**,
  **Load into editor (unsaved)** — the settings go into the main editor without writing
  any file, and one **Ctrl+Z** takes it back — or **Compare with current**.
- **Compare with current** — a side-by-side diff of the stored settings against the ones
  you have loaded: what did this run do differently?
- **Restore settingsfile** — write the stored settings to a new file and load it. The
  suggested name is `<title>_<run date>.ini`, and unsaved edits in your current file are
  pointed out first.
- **Show Inputfiles** — the recorded input files with the date the run saw, plus a
  **check**: is each file still there (**missing**, red), is it still the same version
  (**changed since the run**, orange), or is everything as it was? A line above counts
  them, **Re-check files** repeats it, and a **double-click opens the file** — a NetCDF
  in the map viewer, anything else in your desktop's program for it.
  For a NetCDF, CWatM records the date written in the file's own `history` text, so an
  unchanged file can also be listed as *changed since the run*.
- The commands sit in the **File** (Export as CSV), **Action** (Preview, Compare, Show
  Inputfiles) and **Restore** menus. **Ctrl+C**, a right-click menu and **Export as
  CSV** work on both tables. Items a file cannot serve (an output without stored
  settings) are greyed out with the reason.

![Restore settingsfile: the summary card and the stored metadata](figures/screenshot_restore.png)

![Show Inputfiles: each recorded input file checked against the disk](figures/screenshot_restore_inputfiles.png)

---

## 14. Configuration and Appearance

All GUI settings live in one **Preferences** window, opened with
**Configure ▸ Preferences…**, **Ctrl+,**, or the **⋮** button on the far right of the
menu bar. Pick a category in the list on the left — *Output · Startup & Model ·
Display · Editor & Dates · Run History · Account · CWatM Academy · Claude* — and set it on the
page that appears.

Your edits are **buffered**: **Apply** puts them into effect and leaves the window
open, **OK** applies them and closes, and **Cancel** discards anything not yet
applied. All settings are persisted across sessions (except *Write output box*, which
always starts off).

![Preferences, Display page](figures/screenshot_preferences.png)

**Output**

- **Output box file** — the file the output box is appended to, with a **Browse…**
  button. Leave it empty to use the default `<PathOut>/cwatm_out.txt` (shown greyed in
  the field).
- **Write output box** — actually write the run log to that file. This one is *not*
  remembered: it always starts off, because logging can slow a run down on a network
  share.

**Startup & Model**

- **Load previous settings at start** — re-open **all** the tabs of the last session
  automatically at the next startup (the file you were working in on top). A settings
  file passed on the command line wins and opens on its own.

*(MODFLOW needs no setting: a run with `modflow_coupling = True` loads `flopy` and
`xmipy` by itself. It also needs the MODFLOW 6 library `libmf6`, whose path you set in
the settings — the GUI does not ship the DLL.)*

**Display**

- **Language** — the language of menus, menu items, buttons, labels and tooltips:
  **English** (default), Deutsch, Français, Español, Italiano, Magyar, Română, Srpski,
  Hrvatski, Slovenčina, Български, Čeština, Українська, 简体中文. Switches live and is
  remembered; the settings file itself stays in English.
- **Mode** — colour theme of the whole GUI: **Normal** (light), **Dark**, **Mikhail**
  (black + amber). Switches live and is remembered.

  ![Dark](figures/screenshot_dark_mode.png)

  ![Mikhail](figures/screenshot_mikhail.png)
- **Show Header** — show or hide the top banner (CWatM icon + title + IIASA logo).
  Turning it off moves the menu, panels and editor up to reclaim the space.
- **Font of settingsfile** / **Font size of settingsfile** — the (monospaced) family and
  the size the settings editor renders with; the size is the same setting as the
  **Font+ / Font-** buttons next to the editor.
- **Show decimals** — how many decimals every numeric read-out shows (default 3).
- **Initial map transparency** — the transparency (0–100 %) that Show Basin and NetCDF
  open with.
- **Default openstreet map** — the default basemap for the map windows.
- **Tooltip reverse** — show tooltips light on dark instead of dark on light.
- **Map background of the small map** — draw that basemap behind the small map of the main
  window (off by default). It tells the map server roughly where your basin is.
- **Select animal** — the little animal that occasionally appears on the live discharge
  sparkline during a run. Only the animals you bought in the **Shop** are listed (Trout / Catfish /
  Clownfish / Salmon / Otter / Beaver / Octopus / Bottle / Mole); with none bought the box reads *None – buy one
  in the Shop* and the sparkline shows a plain dot.

**Editor & Dates**

- **Skill of user** — **Beginner / Advanced / Expert**: how much of the settings file is
  shown. Same setting as the coloured level button next to the editor. *Advanced* and
  *Expert* are items of the [Shop](#the-shop); the **Cheat** tick on the *Account* page opens
  them without buying, and it is on at every start.
  - **Beginner** shows `[FILE_PATHS]`, `[MASK_OUTLET]`, `[TIME-RELATED_CONSTANTS]` and
    `[OUTPUT]`; **Advanced** adds `[OPTIONS]`, `[INITITIAL CONDITIONS]`, `[METEO]` and
    `[EVAPORATION]`; **Expert** shows everything. Hidden sections are still saved and
    searched — just not displayed.

    ![The same settings file, all sections folded, at Beginner and at Expert level](figures/screenshot_levels.png)
  - **Beginner also simplifies the menus** — the entries marked *Adv.* in
    [§5](#5-menus-and-keyboard-shortcuts) are hidden (e.g. Change Options, the Excel
    editor, Check Data, Journal of Runs, Windowed and Batch Run, Flow Diagram, Full
    Waterbalance). *Analyse ▸ Watercycle ▸ Watercycle* stays, because the CWatM Academy
    uses it.
  - **Expert only**: the settings-file **tabs**, *Settings ▸ Compare Tab* (F8) and
    *RUN CWATM ▸ Create batch*.
- **Web-style date picker** — the Start/Spin/End fields use a 📅 button (on) or a
  drop-down arrow (off); both open the same calendar.
- **Date timeline** (off by default) — show the three-handle Start/Spin/End timeline below the date
  fields; drag a handle (or click the track) to set a date. The light band behind it is
  the meteo-forcing coverage.
- **Bookmark Change** — auto-bookmark a line when it is edited.
- **Use Tabs** — show the tab bar above the editor, so several settings files can be open
  at once (**Expert** level only; see [§6](#6-editing-settings)). Unticking hides only the
  bar — the open tabs keep their content and the active file stays in the editor.
- **PNG dpi** — the resolution of **Save PNG** in the Analyse windows (default 150).

**Run History**

- **Run history folder** — where the **Journal of Runs** is stored, with a **Browse…** button
  (default `%LOCALAPPDATA%\CWatM_GUI`).
- **Run history retention** — how many days of runs to keep; **0** shows as
  *keep forever*.

**Account**

- **Stay logged in on this computer**, **Count my full CWatM runs (earn points)**, **Show
  me on the leaderboard** and **Record the location of my runs anonymously** (0.5° cells,
  about 50 km, no name, no date) — see [§16](#16-cwatm-account-badges-and-the-shop).
- **Cheat - and get the Expert level without buying it** — opens every skill level, with or
  without a login. It is **on at every start**; an untick lasts until the GUI is closed.
- **Reset MODFLOW reward (the mole)** — lets you earn the mole again.

**CWatM Academy**

- **Enable CWatM Academy** — open the Academy at every start.
- **Link CWatM Academy to your login** — keep your progress in your account, so it continues
  on any computer.

**Claude**

- Let Claude read and control the GUI (off by default) — see [§18](#18-working-with-claude).

---

## 15. CWatM Academy

The **CWatM Academy** button in the menu bar opens a guided introduction in ten levels, from
*Welcome to CWatM* to *Going Expert*. It needs a CWatM account login ([§16](#16-cwatm-account-badges-and-the-shop)).

![The levels of the CWatM Academy](figures/screenshot_academy_levels.png)

- **Levels 1 and 2 are interactive**: you pick a catchment outlet on the map, then run CWatM and
  look at the water cycle in the real windows of the GUI.
- **Levels 3 to 10 are not available yet**: they are greyed out in the list. They will explain
  checking, output variables, results, options, forcing, batch runs and the Expert tools.
- The Academy and its game use the colour mode of the GUI: Normal, Dark or Mikhail.
- The Academy sets the skill level to **Beginner**; switch back with the level button whenever
  you like.
- Every finished level earns **5 points**, once. With *Link CWatM Academy to your login* your
  progress continues on any computer. **Start Over** clears the progress, not the points.

**The Field Test** of Level 1 is a small game: find the outlet of one of the world's 100
largest basins on the map.

- A found basin gives **1000 points**; before that, every wrong click costs its distance in km (at
  most 1000 for the first, then 500, then 250). *Another basin* costs 500 when the shown
  one is not found yet.
- From 5000 points the map starts with the whole world. From 10000 points you see only the
  **shape** of the basin, not its name.
- **End test** shows your statistics. The highscore is the record of all users, with the holder's
  initials.

![The Field Test](figures/screenshot_fieldtest.png)

---

## 16. CWatM Account, Badges and the Shop

The account is **optional**. You log in with your **IIASA Accelerator** account: press **Log
in** in the menu bar, open the Accelerator login page from the dialog, copy the short code it
shows and type it into the dialog. CWatM never sees your password. You agree to the privacy notice with a
tick; it is also under **Help ▸ Privacy policy**.

- **Points**: every successful full run of a new model set-up earns one point - in the main
  window, a Windowed Run, a batch or on Accelerator - and every finished Academy level five.
- **River badges** come with the points: Breg 5 · Thames 15 · Morava 30 · Inn 50 · Drava
  100 · Elbe 200 · Rhine 400 · Ganges 800 · Danube 1500 · Mekong 3000 · Nile 5000 · Amazonas
  10000.
- **More badges** (account window ▸ **Addition**): *MoleFlow*, *pySnowClim* and *Glacier OGGM* for
  runs with that part of the model switched on (bronze with the first, silver at 20, gold at
  50), and the *Field Test* badge of the Academy.
- **Leaderboard** (**Info ▸ Leaderboard**, while logged in): the users who chose to take part,
  under the name they typed, ranked by points.
- **World map** (**Info ▸ World Map**, for everyone): where CWatM has been run. If you agree, the
  first gauge of a run that earned a point is counted in a 0.5° cell (about 50 km), without
  name or date.

### The Shop

Every point you earn also brings a **droplet** 💧 to spend in the Shop. Once you hold the **Breg** badge, a **Shop** button appears in the menu
bar, left of your name.

| Item | Price | Note |
|------|-------|------|
| Advanced skill level | 10 droplets | |
| Expert skill level | 20 droplets | needs Advanced first - greyed out until then |
| Bottle · Trout · Salmon · Otter · Octopus · Catfish · Clownfish · Beaver | 2 · 10 · 20 · 20 · 20 · 30 · 30 · 30 droplets | animals for the live discharge plot; only the ones you can afford are offered |
| Mole | - | not for sale: the reward for your first successful run with coupled MODFLOW |

- **Two numbers.** *Points* are earned for good: they decide your badges and your place on
  the leaderboard. *Droplets* are what you spend (shown on the account button and in the
  Shop).
- **Buying** asks for confirmation, takes the price from your droplets and is final. Your
  points and badges stay - e.g. 20 points with Breg and Thames, buy something for 18: 2
  droplets left, 20 points, both badges.
- A bought **animal** appears on the discharge plot at once; after buying a **level** you are
  asked whether to switch to it now.
- If you cannot afford anything yet, the Shop says how many droplets the cheapest item still
  needs.
- **Droplets shrink when you do not use CWatM GUI.** If you do not log in for a week, your
  droplets drop by 3 %; every further week by another 5 % of what is left - never below 5. With
  100 droplets: 97 after one week, 92 after two, 88 after three. Logging in (also the automatic
  login at start) stops it; you are told in the output box when droplets were lost. Points and
  badges never shrink.
- What you bought is stored in your account (see Help ▸ Privacy policy) and works on
  any computer; a copy kept on your computer covers a missing connection.
- **Your data.** The account window has **Export my data…** (everything stored about you) and
  **Reset my CWatM history…** (you stay logged in, starting from zero). To delete the
  Accelerator account itself, contact Accelerator support (accelerator.iiasa.ac.at).

---

## 17. Plugins

Plugins add their own entries to the GUI. Eight come with it, and you can install others.
They start a few seconds after the GUI. At the *Beginner* level they are not shown.

![The Plugins menu](figures/screenshot_plugins_menu.png)

| Plugin | What it does | Needs |
|--------|--------------|-------|
| **Low flow analysis** | Low flows of every station as a table, or as a Word report with figures | a daily `discharge*.csv` |
| **Report export** | A Word report of the run: settings, discharge at the stations, water balance, mean map | the results in PathOut |
| **Map animator** | The rivers of a discharge NetCDF as an animated 3D map in your browser | `discharge*.nc` in PathOut |
| **Map animator2** | The same with precipitation on the ground, a chart and mp4 export | a discharge and a precipitation NetCDF |
| **Discharge at a station** | A table of all stations: period, mean, lowest and highest discharge | `discharge*.csv` |
| **Explain that line** | Right-click a line in the editor: Claude explains it | Claude Code |
| **Explain the result** | Claude describes the results in plain language | Claude Code |
| **Mascot tips** | An animal gives a short tip about your settings or your run | – |

![A tip from Mascot tips](figures/screenshot_tip.png)

Only the two *Explain* plugins send anything away, and only when you click: the line with the
lines around it, or a small summary of the results in numbers. They use **Claude Code** on
your PC with your own Claude login. *Report export* puts Claude's explanation at the top of the
report while *Explain the result* is turned on; turn that plugin off to keep the report local.

### Low flow analysis

**Plugins ▸ Low flow analysis ▸ Low flow table** lists the low flows of every station:
percentiles, the 7-day low flow of several return periods, baseflow, trend and drought events.
**Write a Word report of the low flows** saves them with figures as `low_flow_report.docx` in
PathOut. It reads the table that `OUT_TSS_Daily = discharge` writes; use a run of ten years or
more for return periods.

![Low flow table](figures/screenshot_lowflow.png)

### Map animator2

**Plugins ▸ Map animator2 ▸ Animate a discharge NetCDF…** asks for a discharge file (daily or
monthly) and then for a precipitation file in metres per day; press Cancel there to show the
rivers only. The page opens in your browser and is saved next to the discharge file
(`…_animation2.html`).

- Every river stands as a **wall as high as the discharge** of that day; its colour shows whether
  the day is dry (red) or wet (teal) for that river.
- **Precipitation** lies on the ground from light grey to blue. Cells with less than 0.5 mm for
  more than 5 days turn yellow.
- Drag to turn and tilt, use the wheel to zoom and drag with the right button to move the map.
- The **chart** shows the basin's mean precipitation (bars) and the discharge (line), one year
  at a time.
- **Create mp4** saves the animation as a video (Chrome or Edge).

![Map animator2: discharge as walls, precipitation on the ground](figures/screenshot_map_animator2.png)

### Turning on, installing and uninstalling

**Configure ▸ Plugins…** lists the plugins on the left and shows the selected one on the right.

![The Plugins window](figures/screenshot_plugins.png)

- **Turned on** starts or stops a plugin at once. A plugin that fails three times in a row is
  stopped and marked **⚠**.
- **ⓘ** or **Info…** shows the version, author, dates, where it was installed from and its
  folder.

  ![Plugin information](figures/screenshot_plugin_info.png)
- **Install from file…** takes **one file** ending in `.cwatm-plugin.zip`: choose it or drop it
  into the window, without unpacking it. The GUI checks the file and names the author and
  what the plugin may do. A new plugin starts turned off.

  ![Installing a plugin](figures/screenshot_plugin_install.png)
- **Uninstall** works for every plugin. One that comes with the GUI moves to *Available*, where
  **Install** brings it back without a file. The files of any other plugin are deleted.
- **Save as plugin file…** makes that one file from a plugin, to pass it on.

> **Install only plugins from people you trust**: a plugin has full access to your PC and
> your Accelerator login.

**Help ▸ Writing plugins** explains how to write your own.

---

## 18. Working with Claude

Claude Desktop or Claude Code can work with the running GUI: read and change the settings,
check and save them, run CWatM, read the results and open the Analyse windows.

1. Open **Preferences ▸ Claude** and tick **Allow Claude to control the CWatM GUI** (off by
   default).
2. Press **Add to Claude Desktop** (then restart Claude Desktop) or **Add to Claude Code**.
3. Ask Claude, for example *"Set the run to 2001-2005, check the settings and run CWatM"*.

![Preferences, Claude page](figures/screenshot_preferences_claude.png)

- Every change is one **Ctrl+Z**, and is listed in the output box. **● Claude** shows in the menu
  bar while Claude works.
- **Start the CWatM GUI when Claude needs it** lets Claude start the GUI.
- The connection stays on your PC and works for your user account only. What Claude reads
  becomes part of your Claude conversation.

---

## 19. Building the Executable and Installer

A release is built with the script **`build_release.ps1`**, which copies the source to a
local build folder (never build on a network drive), runs PyInstaller with
`cwatm_gui_dir.spec`, compiles the installer and copies the results back:

```powershell
pwsh -NoProfile -Command "& '.\build_release.ps1'"                    # full release
pwsh -NoProfile -Command "& '.\build_release.ps1' -Steps sync,build"  # exe only
```

The result is `dist/CWatM_GUI/CWatM_GUI.exe` (plus an `_internal/` folder that also
contains the lightweight `CWatM_model.exe` child process used for model runs). The
spec collects rasterio + GDAL data, xarray backends, folium/plotly, **openpyxl**,
requests, QtWebEngine, the **MODFLOW** stack (flopy + matplotlib + xmipy), the `cwatm`/`src`
code and the documentation.

The **per-user installer** (no administrator rights) is compiled from the Inno Setup
script `installer/CWatM_GUI.iss` (the script's `installer` step). It copies `dist\CWatM_GUI\` verbatim (keeping `_internal\` intact), offers a
desktop shortcut and an optional `.ini` "Open with" association, and installs into the
current user's locations. Packaging details are in `documentation/CWatM_GUI_Build.md`.

---

## 20. Troubleshooting

- **The Plugins menu is missing** — it appears a few seconds after the start and not at the
  *Beginner* level; check **Configure ▸ Plugins…** that a plugin is turned on.
- **The GUI looks frozen** — if it does not answer for a few seconds, the place is written to
  the diagnostic log (`gui.log`, see below); send that file along with a problem report.
- **A map or plot is blank** — the map/plot windows need QtWebEngine; behind a
  corporate proxy the tiles are fetched with Python (proxy-proof). If the OSM basemap
  is missing, only the tiles failed — the data overlay and controls still work.
- **"Gauge is not inside the basin!"** — move the gauge (Tools ▸ Set max Gauge or the
  basin viewer's Create/Copy Gauge), or fix the MaskMap.
- **"PathOut does not exist!"** — Tools ▸ Create PathOut Folder.
- **Check settingsfile flags a line** — red = the resolved file/folder was not found
  (the output box lists the resolved path; `Path…` keys are checked as directories);
  **light orange** = the file exists under another extension, or is not read with the
  current options (a soft note, not an error); a **strong-red** line means a *duplicate
  key*, not a missing file.
- **The run stops early with a date/time error** — the run window is likely past your
  forcing data; run **Check settingsfile** (F4), which warns when `StepEnd` is after the
  meteo forcing ends.
- **A MODFLOW run fails** — it needs `xmipy` + `flopy` installed and the `libmf6`
  library path set in the settings.
- **A run fails and the message is not clear** — run it again with **RUN CWATM ▸ Run
  CWatM + error message**, which names the code line where it failed.
- **A menu entry described here is missing** — it is hidden at your skill level; switch
  to Advanced or Expert with the level button next to the editor.
- **Linux: the window or a map does not appear** — run `./gui.sh --check`; see
  `cwatm_gui_linux.md`.
- **Diagnostic log** — swallowed errors are written to
  `%LOCALAPPDATA%/CWatM_GUI/gui.log`.

**More answers:** a fuller FAQ is in-app under **Help ▸ FAQ**
(`documentation/CWatM_GUI_FAQ.md`).

---

## 21. Versioning

The **CWatM GUI** carries its own version number, independent of the CWatM model
version it drives. The current release is **Version 1.20**. A build made with
`/creategui` adds a build letter (`1.20.a`, `1.20.b`, …).

You can see it in-app under **Info ▸ About CWatM**, where the **CWatM GUI version** is
shown above the **CWatM Version** block — the GitHub repository, branch and commit of
the CWatM model bundled with the GUI.

**Bumping the version** is a single edit: `__version__` in **`src/gui/__init__.py`**
is the only place the number is written down in the code. The About dialog reads it,
and `installer/CWatM_GUI.iss` scrapes that same line with its preprocessor at compile
time (aborting the build if it cannot find it), so the app and the installer can never
disagree. Only this manual — the header above and the table below — needs its own edit.

| Version | Date | Notes |
|---------|------|-------|
| 1.20.a | 26/12/2026 | New plugins **Low flow analysis** and **Map animator2**; plugins are installed from one file and can all be uninstalled; **Full Waterbalance** with a gear wheel, thematic chapters and new sunbursts (green and blue water, summer / winter half-year); calendar with OK / Cancel; arrow keys move the timelines; updated CWatM model — see [CHANGELOG.md](CHANGELOG.md). |
| 1.20 | 21/12/2026 | **Plugins**; **Claude** can work with the GUI; **new design** in Normal, Dark and Mikhail with the small map; runs on **Accelerator** count for points; updated CWatM model — see [CHANGELOG.md](CHANGELOG.md). |
| 1.14 | 02/11/2026 | **Everything open without a login**: Advanced and Expert are free for everyone (the Cheat tick is gone), and the whole **CWatM Academy** runs logged out. **Trout** and **Bottle** are free animals; the Shop sells animals only. **Nearest city** shown next to a station's lon/lat in the Analyse windows — see [CHANGELOG.md](CHANGELOG.md). |
| 1.13 | 20/10/2026 | **Analyse ▸ Full Waterbalance** (balance table + sunbursts of every part of the water cycle) with **Tools ▸ Add output WaterBalance**; **Chord Analysis** and **Mean Weekly Fluxes** (experimental); Flow Diagram shows channel evaporation; *Add output Watercycle* writes the daily output and appends to an existing line; **Salmon** in the Shop; corrected monthly/yearly WaterCycle output in the bundled CWatM — see [CHANGELOG.md](CHANGELOG.md). |
| 1.12 | 16/10/2026 | Updated **CWatM model** (new `WaterBalance` output, a more complete WaterCycle, reworked MODFLOW coupling, many bug fixes); Watercycle / Flow Diagram **right-click ▸ Timeseries**; an easier CWatM AI login — see [CHANGELOG.md](CHANGELOG.md). |
| 1.11 | 07/10/2026 | **Shop**: spend points on the **Advanced** / **Expert** levels and on picture **animals** for the live discharge plot; earned points (badges) never go down, the shown **actual** points are earned minus spent and fade after a week without login (never below 5); the **mole** reward for the first coupled-MODFLOW run; session-only **Cheat** ticks. Less data stored per run, unticked sign-up choices, a **run guard** for output entries CWatM would refuse. **Compare settings** keeps both sides aligned while editing and keeps undo/view after Save. **NetCDF**: *Save as a .tif*, JSON/shapefile points as selected gauges. **Flow Diagram**: click to highlight a branch. **Run CWatM + error message** (`-e`). MODFLOW needs no GUI setting any more (*Use Modflow* removed). Updated CWatM model — see [CHANGELOG.md](CHANGELOG.md). |
| 1.10 | 30/09/2026 | **CWatM Academy**: a guided ten-level introduction to CWatM (menu-bar button left of CWatM AI, or *Preferences ▸ CWatM Academy ▸ Enable CWatM Academy*); Level 1 is a small game — find the outlet of one of the world's 100 largest basins on the map — progress follows your login to any computer, every finished level earns 5 points, and from Level 4 on a login is needed. **CWatM account** (optional): log in / register from the menu bar, 1 point per successful full run of a distinct setup, river **badges**, a **Leaderboard**, *Export my data* / *Delete account*, and a privacy notice under *Help ▸ CWatM account privacy*. **Advanced / Expert** skill levels now need a login. **Info ▸ World Map**: where CWatM was run (anonymous counts) and where users are (opt-in). **Analyse ▸ NetCDF**: *Load netcdf* in the same window, *Calculate mean* and *Calculate percentile* saved as a new `.nc`. Two more GUI languages — **Français** and **Español** (13 in all). A Gemini notebook choice for CWatM AI, dark/Mikhail-mode colour corrections (incl. Watercycle), a fixed taskbar icon and a refined logo. **SciPy is no longer needed** (CWatM replaced it with its own methods) — see [CHANGELOG.md](CHANGELOG.md). |
| 1.07 | 18/09/2026 | **GUI language**: *Preferences ▸ Display ▸ Language* switches menus, menu items, buttons, labels and tooltips live between English, Deutsch, Italiano, Magyar, Română, Srpski, Hrvatski, Slovenčina, Български, Čeština and Українська (remembered for the next start; messages, window titles and the settings file stay English). New **RUN CWATM ▸ Create batch** (Expert) writes a Windows `.bat` that runs the current settings file without the GUI. "Run Ledger" is now called **Journal of Runs** throughout. The build bundles CWatM's new **t6** routing libraries (replacing t5), and a Watercycle sunburst calculation was corrected — see [CHANGELOG.md](CHANGELOG.md). |
| 1.06 | 22/08/2026 | Frozen-build startup dropped from ~6.2 s to ~0.5 s (lazy `xarray`/`rasterio`/CWatM-model imports, the first settings-file load's checks deferred until after the window is shown, a trimmed `dask`) — plus a startup window-flash fix that came with it. **Show Basin**, **Analyse ▸ NetCDF**, **Restore settingsfile**, **Analyse ▸ Timeseries**, **Journal of Runs**, **Excel Crops/Reservoirs** and **Batch Run** lost their button rows for File/Action/… menus (Mask/Gauge, Backward/Forward and Run all/Stop all stayed **also** as buttons, each window's most-used action), and the NetCDF map gained a right-click Action menu. New: **Flow duration** and **Flow regime** plots (Analyse ▸ NetCDF/Timeseries, one point at a time, per-year lines + average + percentile bands), **Load JSON/Load shape** map overlays (Show Basin and NetCDF), faster NetCDF reads on large files (parallel chunked reads, caching, Cancel), subwindows now sized to the screen they open on, and a fixed month-slider minimum gap at the very start of the Watercycle/Flow Diagram range — see [CHANGELOG.md](CHANGELOG.md). |
| 1.05 | 11/08/2026 | **Tabs**: several settings files open at once, one per tab — the active tab is what every window works on, each keeps its own undo/bookmarks/folds/marks, one file can only be open once, with *Copy Tab*, *Run CWatM* (in a Windowed Run window), *Link scrolling* and *Compare Tab* (F8). **Hidden Run CWatM** renamed **Windowed Run CWatM**. Plus the four settings/validation windows reworked — see [CHANGELOG.md](CHANGELOG.md). **Change Options**: grouped by topic, ⓘ explanation per switch, filter, *Changed only*, change marks, *Revert all*, *Add option…*, and a trailing comment is no longer lost (nor the whole option hidden). **Add output variables**: grouped, searches unit/description, ✓ on what the file already writes, and an array variable's index picked **by name**. **Restore settingsfile**: summary card, preview, compare with the current file, load unsaved, and an input-file check (still there? still the same version?), plus *Show in Journal* and CSV export. **Check Data**: runs in the background with its output in the window, warns about unsaved edits, sortable/filterable table with problem rows tinted and counted, and a double-click jumps to that key in the settings file. |
| 1.04 | 10/08/2026 | Moved the Excel workbook editor into **Tools ▸ Excel Crops/Reservoirs** (the Excel menu is gone) and extended it: bold, an editable header row that never scrolls away, undo/redo, a symbol toolbar, better column widths and no text spilling between columns. **Batch Run** rewritten around safety and analysis: a pre-flight check, a log per scenario, a row menu, duration/ETA, CSV import & export, result comparison and resume. |
| 1.03 | 07/08/2026 | Added selection of map/tss to Tools ▸ Add output variables. Put the options of the Configure menu into a Preferences window. |
| 1.02 | 02/08/2026 | Added User skill Beginner, Advanced, Expert. |
| 1.01 | 26/07/2026 | Changed CWatM AI function and login, changed the layout of the menu. |
| 1.00 | 22/07/2026 | First version. |

---

*This manual is also available in-app under **Help ▸ CWatM GUI Documentation**; the
shorter feature tour is under **Help ▸ CWatM GUI Features**, and common questions under
**Help ▸ FAQ**.*
