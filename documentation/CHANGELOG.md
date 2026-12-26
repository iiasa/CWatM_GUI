# CWatM GUI - changelog

Release notes, newest first. The version itself lives in `src/gui/__init__.py`
(`__version__`), which the About dialog reads and the installer scrapes at compile time.


## v1.20.a (2026-12-26) - changes since 1.20

- New plugin Low flow analysis: low flows of every station as a table or a Word report
- New plugin Map animator2: discharge and precipitation in one animated map, with a chart and mp4 export
- Plugins: install from one `.cwatm-plugin.zip` file, uninstall and bring back every plugin, ⓘ shows version, author and dates
- Full Waterbalance: gear wheel to choose the sunbursts, sorted by theme; new ones such as green and blue water (IWMI) and summer / winter half-year
- Manual brought up to date: new pictures, and chapters on plugins, Claude, the Academy, the account and runs on Accelerator
- Account: *Show me on the leaderboard* and *Record the location* stay ticked after a new login
- CWatM Academy: follows the GUI's Mode (Normal, Dark, Mikhail); Levels 3 to 10 are greyed out for now
- Academy Field Test: your best score and highscore no longer get lost (service restart, or a game closed before the service answered); it opens faster and no longer waits for old runs being sent
- Login window: new look, with buttons and links that are easy to tell from text; the account windows and the Shop have the same buttons, and the account window opens high enough to show every badge
- Account: points, badges and bought levels show together with your name after the start
- Account: a finished run no longer hangs at "+1", and run locations above the daily limit follow at a later login
- Check Data asks before it overwrites the results of an earlier run in PathOut
- Annual bars: colours that are easy to tell apart, also for colour-blind users
- Date popup with OK, Cancel, Today and year buttons; Left / Right arrow keys move the timeline in the Analyse windows
- CWatM updated from develop 009b9d5: percolation below flooded paddy fields is limited to 5 mm/day by default (`irrPaddy_maxPercolation`), so results with paddy irrigation can change


## v1.20 (2026-12-21) - changes since 1.15.a

- Plugins (Configure ▸ Plugins): Explain that line, Explain the result, Map animator 3D, Mascot tips, Discharge at a station, Word report export
- Claude can read, edit, save and run the GUI through the CWatM MCP server (Preferences ▸ Claude, off by default)
- New design in Normal, Dark and Mikhail: dates, fields and a sliding small map in one card; icon buttons in the editor row
- Accelerator: runs count for points, W: mount from the GUI with clearer errors; account: no countdown, leaderboard tick in Preferences
- Show Basin: Clear Gauge button, reuses the built mask; Help documents laid out more readably
- CWatM updated from develop 975c8fd (Gauges = all: the whole mask as one station); NotebookLM "CWatM AI" removed


## Next release - what is new (in development)

The CWatM account now runs on your **IIASA Accelerator** login. Everything earned in the
earlier test accounts is gone: this is a clean start.

- **Full Waterbalance**: a gear wheel (top right) chooses which sunbursts are shown; those the run
  cannot have are greyed, *Reset* goes back to the default, *Apply* / *Done* put the choice into effect.
  The sunbursts come first, in thematic chapters (Overview, Storage, Snow and glacier, ...); new
  are the summer and winter half-year, the origin of the river water, the withdrawal by sector,
  the wastewater, green and blue water (the precipitation on land, as IWMI defines it), where the water is stored, and (off by default) ET,
  recharge and direct runoff by land cover; the balance table is at the bottom.
- **Timelines**: the Left / Right arrow keys move the timeline of the Analyse windows by one step.
- **Claude can control the GUI** (Preferences ▸ Claude, off by default): a built-in **CWatM MCP
  server** lets Claude Desktop and Claude Code read and edit the settings, check them, save, run
  CWatM, follow the run, read results and open the Analyse windows. *Add to Claude Desktop* /
  *Add to Claude Code* set it up; every change is one undo step and is listed in the output box.
  Optionally Claude may start the GUI itself. Works with the installed program and from source.
- **Explain that line** (a built-in plugin): right-click a line of the settings file ▸ *Explain
  that line* - the line and the lines around it go to Claude through **Claude Code** on your PC,
  with your own Claude login (a Pro subscription is enough), and the explanation appears in a
  window. Needs Claude Code installed and logged in; nothing is sent until you click.
- **Plugins are easier to install and uninstall** (Configure ▸ Plugins…): a plugin is one file
  ending in `.cwatm-plugin.zip`, chosen or dropped into the install window; *Save as plugin
  file…* makes that file. Every plugin can be uninstalled, also those that come with the GUI -
  they move to *Available* and are back with one click. The ⓘ shows version, author, date and
  last update of a plugin.
- **Low flow analysis** (a built-in plugin, Plugins ▸ Low flow analysis): the low flows of every
  station in a daily `discharge*.csv` of PathOut, as a table or as a Word report
  (`low_flow_report.docx`) with tables and figures - percentiles (Q70 - Q99), annual minima (MAM7),
  return periods (7Q2, 7Q10, ... with their uncertainty), baseflow index, trend, season and the
  drought events. Computed on your PC, nothing is sent anywhere.
- **Report export** (a built-in plugin, Plugins ▸ Report export ▸ *Write a Word report of the
  run*): writes `cwatm_report.docx` into PathOut and opens it in Word - a summary of the settings
  (run period, mask, gauges, the options switched on and off, the main input maps), per station
  the discharge time series, seasonal cycle and flow duration curve with a statistics table, the
  mean discharge per year, the basin water balance per year and per month (mm and share of
  precipitation), the map of the mean discharge and the list of result files. Everything is
  computed on your PC. With the plugin *Explain the result* turned on, the report starts with
  Claude's plain-language explanation of the results (sent to Claude as that plugin does - only a
  numeric summary); with it off, nothing is sent anywhere. Plugins can now draw Plotly figures as pictures
  (`render_figure`) and open a document they wrote (`open_viewer("document")`).
- **Mascot tips** (a built-in plugin, Plugins ▸ Mascot tips): one of the GUI's animals (a different one each time) pops up in a
  speech bubble with a short tip when you load or save a settings file or a run finishes - e.g.
  *"This run has no lakes and reservoirs switched on"*, a cold start without spin-up, no discharge
  or WaterCycle output, a missing PathOut. One new tip at a time; *Give me a tip* shows the next,
  *Show all tips for this file* lists them. The tips come from fixed rules - nothing is sent
  anywhere. Plugins can use the bubble too (`show_tip`).
- **Explain the result** (a built-in plugin, Plugins ▸ Explain the result): Claude describes the
  last run's output in plain language - the seasonal pattern, wet and dry years, the extremes,
  where the water goes and the water use, with the reasons the numbers show (*"discharge is
  lowest in July, when evapotranspiration peaks"*) and what is worth checking (e.g. a cold start).
  It reads the discharge station tables and the basin water balance (`OUT_TSS_AreaSum_Daily =
  WaterBalance` or `WaterCycle`) in PathOut and sends Claude only a small numeric summary, through
  Claude Code with your own Claude login. The answer is shown in a window and
  saved as `result_explanation.md` in PathOut.
- **Map animator** (a built-in plugin, Plugins ▸ Map animator): animates a discharge NetCDF
  from PathOut (`discharge_daily.nc`, `discharge_monthavg.nc`, …) as a pulsing river map in your
  web browser, after mapped.earth's *River Pulse*, in a **tilted 3D view**: every river stands as
  a wall whose height is the day's discharge, its ribbon width is the long-term mean, and its
  colour shows how wet or dry that day is for the river (the percentile of the day in the river's
  own series - brick red = dry, deep teal = wet). Drag to turn and tilt, wheel to zoom; sliders for
  tilt, height and turn; play / pause, time slider, speed, river density, a hover read-out and the
  discharge of the largest river below the map. The page is one file next to the NetCDF
  (`…_animation.html`) and can be passed on; `#date=2013-06-05&tilt=60&turn=20` at the end of its
  address opens a given day and view.
- **Map animator2** (a built-in plugin, Plugins ▸ Map animator2): the Map animator with a second
  layer. *Animate a discharge NetCDF…* asks for the discharge file (daily or monthly, from any folder)
  and then for a precipitation file in metres per day (e.g. `precipitation_sn_daily.nc`; Cancel =
  without precipitation), and shows the rain flat on the ground under the 3D rivers, from light
  grey (0) to blue (100 mm a day and more) in nine classes, in step with the discharge; a slider fades it out. Cells
  below 0.5 mm for more than 5 days turn yellow, stronger after 10, 20, 50 and 100 days.
  Monthly average files work too (finer classes, dry months in a row instead of days). The
  chart below the map shows the basin's mean precipitation as bars, the discharge as a line over them;
  of a longer period it shows one year at a time and scrolls along with the animation, always
  with every day, also when the map itself skips days of a long period.
  *Create mp4* on the page saves the animation as a video (Chrome or Edge); the save window opens in the folder of the
  discharge NetCDF while the GUI is running.
  The page is `…_animation2.html` next to the discharge NetCDF. Plugins can now ask for a file
  (`choose_file`).
- **Run CWatM on Accelerator** (RUN CWATM menu): runs CWatM on IIASA's Accelerator, on the settings
  open in the GUI (or a settings file in an Accelerator project) - nothing is uploaded or copied. Log in with the
  account button, enter the project and the settings file's path in it, press *Run on
  Accelerator*; the window shows the job's log and, at the end, the project folder with the
  results. *Stop watching* does not stop the job itself. *Download and open the results* saves the run's files
  to a folder of your choice and opens them in the Output Explorer.
- **Log in with Accelerator**: the account button opens a dialog - open the Accelerator login
  page, copy the short code, type it in, tick the privacy notice. CWatM never sees your
  password; registration and password reset are Accelerator's.
- **Points and droplets** 💧: every full run with a new model setup (and every finished
  Academy level) earns a point and a droplet. **Points** decide your badges and your place on
  the **leaderboard** (ranked by points earned - spending never costs rank); **droplets** are
  spent in the **Shop** and fade while the GUI is not used (-3 % after a week, then -5 % a
  week, never below 5).
- **Leaderboard**: shows the display name and optional country you type in the account
  window - only if you opt in.
- **Where runs happen** (optional, off): anonymous counts per 0.5° cell (about 50 km), no name,
  no date - **Info ▸ World Map**, open to everyone. The "where users are" layer is gone.
- **Your data**: *Export my data…* and *Reset my CWatM history…* in the account window; to
  delete the Accelerator account itself, contact Accelerator support.
- **CWatM AI removed**: the CWatM AI button, its chat window (Google NotebookLM / Gemini),
  its Google login and *Preferences ▸ Editor & Dates ▸ NotebookLM* are gone, and so are its
  libraries (`notebooklm-py`, `playwright`, `httpx`, …) - the installed program is about
  100 MB smaller. A Google session stored by an older version stays in
  `%USERPROFILE%\.notebooklm`; delete that folder to remove it.
- **Normal mode**: the banner shows the small IIASA emblem and the title *CWatM*; the basin in
  the small map is drawn blue (Normal), light blue (Dark) or orange (Mikhail).
- *Cheat - and get the Expert level without buying it* is ticked at every start.
- **Privacy policy** (Help ▸ Privacy policy, replaces *CWatM account privacy*): now covers the
  whole application - what it stores on your computer and every connection it makes - as well as
  the account; nothing is stored by third parties any more, and the policy is checked against the
  code by the tests (every stored field, every outside host, no plain http).
- **Skill levels and animals** (changed from 1.14): **Advanced** and **Expert** are bought in the
  Shop with droplets again (or ticked free for the session with *Cheat* in Preferences ▸
  Account), CWatM Academy needs a login from Level 4, and no animal is free - the Shop sells
  levels and animals.
- **Translations**: the login, account, leaderboard, Shop and Preferences ▸ Account texts are
  translated into all 14 GUI languages, and window titles and input hints now follow the
  language too. A test now stops a new English text from being added without its translations.
  Every text of the GUI is now translated, including combo boxes, table headers and tab titles.
- **Uninstalling**: the uninstaller asks whether to also remove your settings, run journal and
  stored logins (CWatM account, CWatM AI); the default keeps them. Your settings files and
  results are never touched.

---

## CWatM GUI 1.15 — what is new

*Released 19 November 2026. Previous release: 1.14 (2 November 2026).*

This release brings a much newer bundled CWatM model, a reorganised Analyse menu with a
new water-balance view, PNG export of every plot, and a way to run your own CWatM.

---

### 1. CWatM model (bundled)

- Updated to CWatM **develop eb32b3a** (19 November 2026). **Info ▸ About CWatM** now
  shows the GitHub branch and commit of the CWatM inside the GUI.
- Lakes, reservoirs, wetlands and reservoir transfers are now in one routing/reservoir
  module. Water demand is split into sector demand, surface-water and groundwater
  abstraction, and irrigation agents. Soil, snow, evaporation, routing, output and data
  handling were updated as well.
- **Scenario names in output files**: the new key `OUT_suffix` is appended to every
  output file name. The GUI's pre-run check and Check settingsfile accept it.
- **Station names**: CWatM writes the gauges with their names (`GaugesNames`) and
  upstream area into the output NetCDF. The NetCDF and Show Basin gauge pins show them.
- Frozen (installed) MODFLOW runs work again. Before, they stopped because
  `modflow6.py` could not be found.

### 2. Running CWatM

- **RUN CWATM ▸ Run CWatM + error message**: the same run with CWatM's `-e` flag. An
  error also names the code lines where it happened.
- **Use your own CWatM** (Windowed Run ▸ ⚙ gear): *User defined* runs another CWatM, such
  as a `CWatM_model.exe`, a CWatM folder or a command like `python …\run_cwatm.py`. Experts
  can also use it for the main RUN CWATM after ticking a red warning box. The main window
  then shows **⚠ User-defined CWatM** next to the RUN button.

### 3. Analyse

- **Analyse ▸ Watercycle ▸** is now a submenu. It holds Watercycle, Flow Diagram, Chord
  Analysis, Mean Weekly Fluxes and the new **Annual bars**.
- **Annual bars**: one stacked column per complete year, for example how runoff splits
  into surface runoff, interflow and baseflow. The ⚙ gear picks the components.
- **Mean Weekly Fluxes**: new Surface Runoff and Interflow panels. Runoff is now the
  total runoff.
- **Fossil groundwater**: with `limitAbstraction = False`, Watercycle and Flow Diagram
  count the demand the model could not meet as an input (*Fossil groundwater* / *Other
  source*) and the part of it that is lost as an output. The Flow Diagram no longer
  subtracts that loss twice from return flow.
- **Save PNG** in Watercycle, Flow Diagram, Chord, Mean Weekly Fluxes, Annual bars, Flow
  duration, Flow regime, Timeseries and NetCDF. Preferences ▸ Editor & Dates ▸ **PNG dpi**
  sets the resolution (default 150).
- **NetCDF**:
  - Units and long names come from the file itself, so derived files such as
    `discharge_mean.nc` show their unit too.
  - Time axes in "Months since …" and "Years since …" (older CWatM and ISIMIP output)
    show real dates.
  - The title comes from the NetCDF file, not from the settings loaded in the main
    window.
  - **Log scale on a Compare A−B map** no longer paints the whole basin red.

### 4. Fixes and more

- **Basin from a MaskMap point** (a coordinate MaskMap) works again in the gauge check
  and Show Basin. Before, it failed with "tuple index out of range".
- **CWatM AI**: the login works with notebooklm-py 0.8.
- **Language**: the GUI is now also available in **简体中文 (Simplified Chinese)**.
- Updated user documentation, with new screenshots and a guide to the Analyse menu.

---


## CWatM GUI 1.14 — what is new

*Released 2 November 2026. Previous release: 1.13 (20 October 2026).*

This release opens the GUI up: every skill level and the whole CWatM Academy are
free and work without a CWatM account.

---

### 1. Everything open without a login

- **Advanced and Expert are free** for everyone, logged in or not. The level button
  and Preferences ▸ Editor & Dates ▸ Skill of user switch freely between Beginner,
  Advanced and Expert.
- The **Cheat** tick (*Cheat - and get the Expert level without buying it*) in
  Preferences ▸ Account is gone; it is no longer needed.
- **CWatM Academy** starts and runs **all ten levels** without a login. Logged in, your
  progress is still kept in your account and every finished level still earns points.

### 2. Animals and the Shop

- The **Trout** and the **Bottle** are **free** for everyone and can be chosen in
  Preferences ▸ Display ▸ Select animal without logging in.
- The other animals are still bought in the **Shop** with the points of your CWatM
  account (a login is needed to buy). The Shop now sells animals only.

### 3. Analysis

- **Nearest city next to a station**: the Analyse windows (Timeseries, NetCDF,
  Watercycle, Flow Diagram, Chord, Mean fluxes, Full Waterbalance) show the nearest city
  and its distance right of a station's lon/lat, e.g. *lon: 16.61, lat: 48.91 - 26 km
  from Břeclav (CZ)*. Offline, from GeoNames' list of cities over 15,000 people (credited
  in Info ▸ About CWatM). Not shown for a projected (x/y) station.

---


## CWatM GUI 1.13 — what is new

*Released 20 October 2026. Previous release: 1.12 (16 October 2026).*

This release is about the water balance: a new way to check every part of it, two
new analysis tools, and corrected WaterCycle output.

---

### 1. New analysis tools

- **Analyse ▸ Full Waterbalance**: reads a `WaterBalance_areasum_daily.csv` and shows,
  in one page, a table of In / Out / storage change / balance error (mm/year, an error
  above 1e-3 of the input in red) for every part of the water cycle, plus a sunburst for
  each part (soil and its layers, land covers, groundwater with its MODFLOW layers,
  runoff concentration, evapotranspiration, snow and glacier, lakes and routing, water
  demand). A **month slider** stays fixed at the top and sets the period analysed.
  **Tools ▸ Add output WaterBalance** adds the output it needs.
- **Analyse ▸ Chord Analysis** *(test)*: the flows between the parts of the water
  cycle as a chord diagram. Click a part to show only its flows; click it again for
  inflows only, then outflows only.
- **Analyse ▸ Mean Weekly Fluxes** *(test)*: the mean seasonal cycle in mm/week of
  precipitation, rain, snow, snowmelt, glacier melt, actual ET, irrigation demand and
  discharge, one panel each. Click a legend entry to hide that panel.

### 2. Watercycle and Flow Diagram

- **Flow Diagram** shows evaporation from channels, and storage no longer overlaps
  the discharge node.
- **Tools ▸ Add output Watercycle** writes the **daily** `OUT_TSS_AreaSum_Daily =
  WaterCycle`. If that line already exists, the table is added to it, not written as a
  second line that would replace the first.
- File dialogs show only the matching files (`Water*` or `WaterBalance*`).

### 3. CWatM model (bundled)

- In the monthly and yearly WaterCycle output, the cell area is now the last value of
  each period and discharge the mean over it, instead of their sum over the days.

### 4. Shop

- A new animal for the live discharge sparkline: **Salmon (Jessi)**, 20 points.

---


## CWatM GUI 1.12 — what is new

*Released 16 October 2026. Previous release: 1.11 (7 October 2026).*

This release ships an updated **CWatM model** — mainly bug fixes and a much more
complete water balance — together with new ways to look into the water balance in
the GUI and an easier CWatM AI login.

---

### 1. CWatM model (bundled)

- **New `WaterBalance` output** (`OUT_TSS_AreaSum_MonthTot = WaterBalance`): the
  WaterCycle columns plus interception/throughfall, the three soil layers and their
  fluxes, the soil of each land cover, potential vs. actual evapotranspiration, the
  runoff-concentration inputs, the snow pack (pySnowClim), precipitation on glaciers,
  and lakes and reservoirs separately. Like WaterCycle it is always written as csv.
- **WaterCycle is more complete**: inflow from outside the basin, canal leakage of
  reservoir command areas, capillary rise from MODFLOW, and the CWatM↔MODFLOW
  exchange terms (coupling buffer, rejected recharge, exported recharge, seepage).
- **MODFLOW coupling**: the groundwater storage of **all** layers is now used for the
  water balance and the init file (`groundwater_storage_total`); a reworked transient
  coupling with new outputs such as depth to water, actual/rejected recharge and the
  groundwater balance.
- Bug fixes across soil, capillary rise, land cover, routing, lakes/reservoirs,
  water demand, runoff concentration, inflow, initial conditions and pySnowClim
  (e.g. the variable `depostition` is now spelled `deposition`).

### 2. Water balance in the GUI

- **Watercycle and Flow Diagram**: right-click a sector, node or flow ▸ **Timeseries**
  shows its monthly series; **Add to timeseries** overlays further sectors.
- **Check settingsfile (F4)** accepts the new `WaterBalance` output.

### 3. CWatM AI

- **Login with Edge or Chrome**: Google's sign-in page opens in the installed browser;
  no browser cookies are read any more.
- An expired or missing login is detected and you are guided to log in instead of a
  failing question; a closing "Would you like …?" offer can be asked with one click.

### 4. Account and CWatM Academy

- **Feature badges** for runs with MODFLOW (MoleFlow), pySnowClim and Glacier OGGM.
- **Academy Field Test**: a score, a Level 2 shape mode, an all-users highscore with
  initials and a Field Test badge. CWatM Academy now needs a login.
- Check Data resets CWatM's flags before an in-process run.

---

## CWatM GUI 1.11 — what is new

*Released 7 October 2026. Previous release: 1.10 (30 September 2026).*

The headline of this release is the **Shop**: points earned with CWatM runs can now be
spent on the skill levels and on animals for the live discharge plot. Alongside come a
round of security hardening, a much better Compare settings window, new NetCDF
actions, and a simpler MODFLOW setup.

---

### 1. The Shop and actual points

- A **Shop** button in the menu bar (logged in, from the Breg badge on) sells the
  **Advanced** (20 points) and **Expert** (40) skill levels and **animals** for the
  live discharge sparkline — Trout, Catfish, Clownfish, Otter, Beaver, Octopus and a
  Bottle, now drawn as pictures. Every purchase is confirmed first.
- **Earned** points (they decide your badges) never go down. What you see on the
  account button and the leaderboard are your **actual** points: earned minus spent.
  Spending never removes a badge.
- **Points fade when the GUI is not used**: −3 % after the first week without a login,
  then −5 % a week, never below 5. Earned points and badges never fade.
- **The mole** is a reward, not for sale: your first successful run with coupled
  MODFLOW earns it, with a popup. *Preferences ▸ Account ▸ Reset MODFLOW reward* lets
  you earn it again.
- **Preferences ▸ Display ▸ Select animal** lists the animals you own, with a preview.
- **Cheat ticks** (*Preferences ▸ Account*, session only, work logged out): one opens
  every skill level, one every animal — the game must never stop a serious user.
  Accounts that existed before the Shop got Advanced and Expert for free.

### 2. Privacy and security

- **Less data per run**: a counted run is stored as a settings fingerprint and the day
  only; the data export masks your e-mail address. The public world map rounds run
  places to 0.1° (~10 km), your own location is kept to 0.5° (~50 km).
- **Sign-up choices** (record run locations, leaderboard, world map) are optional and
  **unticked**; registering with an address that already has an account gets the same
  neutral answer as a new one.
- **CWatM AI** asks once before reading browser cookies and says where the Google
  session is stored and how to delete it.
- **Run guard**: a run (main, Windowed, Batch, Create batch) stops early, naming the
  lines, when an output entry is something CWatM would refuse (Error 135); *Check
  settingsfile* (F4) marks the same lines.
- The map windows load only the Leaflet files shipped with the GUI (hash-checked),
  never code from the network; programs and scripts in a PathOut are never started,
  only shown in their folder.
- The installer clears the old `_internal` folder on upgrade, so files a new build no
  longer ships cannot linger. Updated `urllib3` and `anyio`.

### 3. Compare settings

- **Editing keeps both sides aligned**: added lines get gray placeholder lines
  opposite, deleted lines leave one behind (display only, never saved). Adding empty
  lines and deleting them again leaves no colour.
- A line edited so it now **equals** the other side turns a lighter orange.
- **Save no longer resets the view**: undo/redo still work after a save, and folds,
  cursor and scroll position stay.
- **Next / Previous Diff** work from the side you last clicked, and unfold a section
  holding a difference.

### 4. Analyse ▸ NetCDF and Show Basin

- **Action ▸ Save as a .tif**: the shown timestep as a GeoTIFF (`<name>_<ddmmyyyy>.tif`).
- **Points from a loaded JSON/shapefile**: the popup of a point offers *Make this point a
  gauge* and *Make all points to gauges* — they become selected points for the
  Timeseries, Flow duration and Flow regime actions.
- The **OSM transparency** slider has its own row below Play; colour scale and basemap
  are in the **Display** window.
- **Show Basin ▸ Copy Mask** also removes gauges that lie outside the new mask; if none
  is left, the mask outlet becomes the gauge.

### 5. Analyse ▸ Flow Diagram

- **Click a node or flow** to highlight it and everything downstream of it; click again
  or on the background to show everything.
- Tall nodes (Precipitation, Evapotranspiration) are no longer cut off at the plot edge
  at some window sizes.

### 6. Running CWatM

- **RUN CWATM ▸ Run CWatM + error message**: the same run with CWatM's `-e` flag —
  error messages show the code lines where the error occurred.
- **MODFLOW needs no GUI setting any more**: a run with `modflow_coupling = True` loads
  `flopy` and `xmipy` by itself. *Preferences ▸ Startup & Model ▸ Use Modflow* is gone.
- **Fixed**: a coupled-MODFLOW run started from source no longer starts the model a
  second time inside MODFLOW's helper process.
- The bundled **CWatM model** is updated (snow and frost split into their own modules,
  MODFLOW 6 in its own process, and more).

### 7. CWatM Academy

- **Completed levels stay available**: Level 1 (outlet map) and Level 2 (walkthrough)
  can be done again; points are still paid only once per level.

### 8. Tests and CI

New tests for the Shop, the run guard, safe links and process launch, the pinned map
files, the server functions, GeoTIFF export, shapefile/GeoJSON points and Copy Mask.
CI now also runs **gitleaks** (secrets), **Bandit** and **CodeQL**, plus a weekly
`pip-audit` of the pinned requirements.


## CWatM GUI 1.10 — what is new

*Released 30 September 2026. Previous release: 1.07 (18 September 2026).*

The headline of this release is **CWatM Academy**, a guided introduction to CWatM built
into the GUI. It comes with an optional **CWatM account** — points for runs, river
badges, a leaderboard and a world map of where CWatM is used — plus new NetCDF
statistics and two more languages.

---

### 1. CWatM Academy

A guided, **ten-level** introduction to CWatM. Open it with the **CWatM Academy** button
in the menu bar (left of CWatM AI) or tick **Preferences ▸ CWatM Academy ▸ Enable CWatM
Academy**, which also opens it at every start until it is turned off.

- The Academy switches the skill level to **Beginner**, so only the essential sections
  and menu entries are shown; you can switch back at any time.
- **Level 1 is a small game**: the *Field Test* shows one of the world's 50 largest
  river basins and asks for its outlet. A click on any of the basin's four biggest
  upstream cells counts; *Another basin* draws a new one.
- **Level 2 (Running CWatM)** leads straight to **Analyse ▸ Watercycle** to read the
  water balance of your own run — that entry is therefore visible at every skill level.
- **From Level 4 on a login is needed.** Selecting such a level offers the login.
- **Progress follows your login** (*Link CWatM Academy to your login*, default on): it
  is stored in your account, so it continues on any computer, and every finished level
  earns **5 points** — once per level. *Start Over* clears the progress, not the points.
  Logged out or unlinked, progress is kept locally and never merged into an account.

### 2. CWatM account (optional)

An **account button** in the menu bar (left of ⋮) opens **Log in · Register · Forgot
password**. Nothing changes for a user who never logs in.

- **Points for runs**: every successful full run — main run, Windowed Run or Batch
  scenario — earns **1 point**, once per distinct setup (changing only `Title`,
  `PathOut` or the outputs is the same setup). Runs made while offline are queued and
  sent at your next login.
- **River badges** as the points add up, shown with your points in the account window.
- **Info ▸ Leaderboard** (while logged in): rank, user, country, highest badge and
  points of the users who opted in.
- **Advanced and Expert skill levels now need a login**; logged out, the GUI runs in
  Beginner.
- **Preferences ▸ Account**: *Stay logged in on this computer* and *Count my full CWatM
  runs*. The login is kept in the operating system's credential store.
- **Privacy**: no paths and no settings content are sent. The notice is under
  **Help ▸ CWatM account privacy**; the account window offers *Export my data* and
  *Delete account*.

### 3. Info ▸ World Map

A zoomable world map, visible to everyone without a login, with two layers:
**CWatM runs** — where CWatM was applied, as anonymous counts per location that cannot
be linked to an account — and **User location**, showing only users who ticked *Show my
location on the world map*, without names.

### 4. Analyse ▸ NetCDF

- **File ▸ Load netcdf** opens another `.nc` from the same folder in the same window.
- **Action ▸ Calculate mean** and **Calculate percentile** reduce the viewed variable
  over time and save the result as `<var>_mean.nc` / `<var>_<p>_percentile.nc` next to
  the original, with all its metadata plus the source file and time range, then show it.

### 5. Languages

**Français** and **Español** join the list — thirteen GUI languages in all.

### 6. Smaller changes and fixes

- **CWatM AI**: a Gemini notebook can be chosen (*Preferences ▸ Editor & Dates ▸
  NotebookLM*).
- **Dark Mode / Mikhail**: colour corrections, including the Watercycle window.
- The Windows **taskbar icon** is fixed and the logo refined.
- **SciPy is no longer required**: CWatM replaced it with its own methods, so it is
  gone from `requirements.txt`, `requirements_linux.txt` and the build.

### 7. Tests

New tests for the account (login, runs, privacy notice), the Academy and its Field
Test, and the NetCDF statistics.


## CWatM GUI 1.07 — what is new

*Released 18 September 2026. Previous release: 1.06 (22 August 2026).*

The headline of this release is that the GUI now speaks eleven languages. Alongside it
come a way to run a settings file without the GUI, a consistent name for the run
journal, and the switch to CWatM's new routing library.

---

### 1. GUI language

**Preferences ▸ Display ▸ Language** offers **English** (default), **Deutsch**,
**Italiano**, **Magyar**, **Română**, **Srpski** (Latin script), **Hrvatski**,
**Slovenčina**, **Български**, **Čeština** and **Українська**. Menus, menu items,
buttons, labels and tooltips switch **at once**, with no restart, in both directions,
and the choice is remembered for the next start. Messages, window titles and the
settings file itself stay in English.

All translations live in one table, `translations/ui_strings_languages.csv`: a new
text is one row, a new language one column. The English texts stay in the code, and
an English install runs no translation layer at all.

### 2. RUN CWATM ▸ Create batch (Expert)

Writes a standalone Windows **`.bat`** file that runs the current settings file
**without the GUI**, using exactly the same model launcher as *Run CWATM* (the bundled
`CWatM_model.exe` in the installed app, the project's Python from source). It changes
into the working directory first so relative paths resolve the same way, and ends with
`pause` so the console stays open. Like *Check Data*, it warns when the editor has
unsaved changes (the batch runs the file on disk), asks for the file name and opens the
containing folder afterwards.

### 3. "Journal of Runs" everywhere

The remaining places that still said **Run Ledger** — error messages, the Preferences
*Run History* page and the Batch Run duplicate-name warning — now say **Journal of
Runs**, matching the menu.

### 4. CWatM t6 routing library

CWatM now uses the **t6** routing libraries (`t6.dll`, `t6_linux.so`,
`t6_mac_arm64.so`, `t6_mac_x86_64.so`) instead of t5. The build bundles the new
files at the path CWatM loads them from.

### 5. Fixes

- **Analyse ▸ Watercycle**: corrected a calculation in the sunburst water balance.

### 6. Tests

New tests for the language table and switching, Create batch, Flow duration / Flow
regime, the Check settingsfile pass, the Batch Run window, the config parser, date and
file managers, window geometry, Restore settingsfile, the basin viewer's shape/JSON
readers, and startup speed.


## CWatM GUI 1.06 — what is new

*Released 22 August 2026. Previous release: 1.05 (11 August 2026).*

This release is mostly about speed and reach: the GUI itself now opens in a fraction of
a second instead of several, four more windows lost their button rows for menus, and two
windows can now put a shapefile or a GeoJSON overlay straight on the map. Two new plots
round out result analysis, and a long-standing inconsistency in the water-balance
windows' month slider is fixed.

---

### 1. Startup — six seconds down to half a second

The frozen app's main window used to take around **6.2 seconds** to appear; it now
appears in about **0.5 seconds** — over ten times faster, measured with the same
built exe before and after. The delay was never about the GUI's own code: **loading any
settings file** — including the empty one the window opens with — runs a gauge-in-mask
check, and that check used to import `xarray`, `rasterio` and, for a coordinate-based
MaskMap, the **entire CWatM model** as an unavoidable side effect, synchronously, before
the window could even be shown.

Three changes fixed it:

- Those three imports moved from the top of the file that does the check into the exact
  places that actually need them, so merely loading a settings file no longer drags in
  anything it does not use.
- The very first check — for the empty tab the window opens with, which has nothing to
  check yet — now runs a moment *after* the window is already on screen, instead of
  before.
- The frozen build's bundled `dask` (used for reading large NetCDF files, see below) was
  trimmed down to just the pieces this app uses, cutting dead weight from the startup
  import.

Speeding startup up this much also exposed — and this release also fixes — a startup
**window flash**: on some machines the main window would appear, briefly disappear, and
reappear a moment later. That turned out to be an unrelated one-off cost (priming the
map/plot engine in the background) that used to settle unnoticed over six seconds and
became visible once startup dropped under one.

### 2. Four more windows lost their buttons for menus

Continuing the move started in 1.05 (Change Options, Add output variables), button rows
became **File / Action / …** menus in more windows, tooltips moving from the buttons to
the matching menu items:

| Window | Menus |
|---|---|
| **Show Basin** | **File** (Load JSON, Load shape), **Mask** (Hide Mask, Create new Mask, Copy Mask, Zoom to Mask), **Gauge** (Create gauge, Copy gauge) — Mask and Gauge stay **also** as buttons, since editing the mask/gauges is this window's most-used action |
| **Analyse ▸ NetCDF** | **File** (Save HTML, Load JSON, Load shape), **Action** (Fast Display Timeserie, Total Timeseries, Compare A−B, Flow duration, Flow regime), plus a **Display** button opening colour scale / OSM transparency / basemap in their own small window |
| **Analyse ▸ Timeseries** | **File** (Save as csv, Save HTML), **Action** (Compare, Load observed, Flow duration, Flow regime) — Backward/Forward stayed as buttons |
| **Restore settingsfile** | **File** (Export as CSV), **Action** (Preview settingsfile, Compare with current, Show Inputfiles), **Restore** (Restore settingsfile) |
| **Journal of Runs** | **File** (Open results, Load settings, Refresh, Export CSV), **Action** (Show log, Re-run, Compare settings, Compare results), **Clean** (Delete entry, Clear Journal) |
| **Excel Crops/Reservoirs** | **File** (Load, Reload, Save, Save As); the symbol toolbar (copy/cut/paste/undo/redo/bold) stayed, since that is a constantly-used editing toolbar, not a button row |
| **Batch Run** | **File** (Import/Export CSV), **Action** (Add/Duplicate/Remove/Clear scenario, Compare results, Sweep…, Add key column), **Run** (Run all, Stop all), and a top-level **Preferences** action for Parallel runs / Stop on first failure / Skip finished — Run all/Stop all stayed **also** as buttons, this window's core action |

Restore settingsfile's **Show in Journal** was removed outright rather than turned into a
menu item — the Journal of Runs' own row menu already offers the same jump. Show Basin
and NetCDF's **Exit**/**Close** buttons were removed too; both windows still close from
their title bar.

The **NetCDF map** also gained a **right-click menu**: right-click anywhere on the map
for the same Action-menu items — Fast/Total Timeserie, Compare A−B, Flow duration, Flow
regime — applied to the last point you clicked, without opening the menu bar first.

### 3. Two new plots: Flow duration and Flow regime

Reached from **Analyse ▸ NetCDF** (a clicked point, or right-click) and **Analyse ▸
Timeseries** (the column on screen) — Action ▸ **Flow duration** / **Flow regime**:

- **Flow duration** ranks a series into an exceedance-probability curve — the classic
  "how often is flow at least this high" plot.
- **Flow regime** shows the seasonal cycle — the typical value for each calendar day (or
  month, for monthly data), 29 February skipped so a leap year never shifts the axis.

Both work on **one point at a time** — the last one clicked, never several at once — and
show every year as its own thin line plus the multi-year average in black, with buttons
to hide the single years, overlay 0–100 %/40–60 % percentile bands in light gray, and
save the underlying table as a csv (rows = probability or calendar day, one column per
year).

### 4. Load a shapefile or GeoJSON overlay on the map

**Show Basin** and **Analyse ▸ NetCDF** ▸ File ▸ **Load JSON** / **Load shape** draw a
`.geojson` file or an ESRI `.shp` shapefile on the map as an orange overlay — lines,
polygons and points, with any attached properties in a popup. Both windows share the
same reader, so the two behave identically wherever you use them.

### 5. NetCDF: faster on large files

Reading a point's full time series from a several-gigabyte NetCDF (**Total Timeseries**,
and the new Flow duration/regime) now goes through `dask`, which parallelises the
chunk-by-chunk read instead of one Python read per timestep; a file's dataset handle and
already-read points are cached and reused instead of reopened; and the read runs with a
**progress bar, elapsed time and a Cancel button**, off the GUI thread, so a large file
no longer freezes the window while it loads.

### 6. Subwindows now fit the screen they open on

Every secondary window's first-ever size is now scaled to the screen it opens on
(clamped between about half and one-and-a-third of a size tuned for a 1920×1080 screen),
instead of a single fixed pixel size that swamped a small laptop and looked tiny on a
large monitor. A window that already remembers its own size/position (Timeseries,
NetCDF, Show Basin) is unaffected — this only changes the very first time one opens.

### 7. Watercycle / Flow Diagram: the month slider at the very start

The month-range slider above the sunburst/Sankey plot normally keeps its two handles at
least one month apart. When the **start** handle sits at the very beginning of the
data, that floor is now **two months**, not one: the sunburst's storage-*change*
calculation needs one month *before* the window as a baseline, and when the window
starts at month 0 there is no month before it — month 0 itself has to serve as the
baseline instead, so a 1-month gap there described a *zero*-month result rather than one
month, unlike everywhere else on the slider.

---

### Also in this release

- **Settings-file tabs**: deleting a tab whose file is being run now **asks first**
  before stopping that run, and releases the folder it was working in so it can be
  deleted or moved in Explorer afterward. Dropping a settings file onto the **editor**
  side now loads it, the same as dropping it on the left panel — it used to just insert
  the file path as text. The RUN CWATM button no longer shows "ready" on a tab that has
  nothing to do with the run actually in progress on another tab.
- A floating **Preferences** widget bug in Batch Run — the hidden Parallel
  runs/Stop-on-first-failure/Skip-finished controls behind the Preferences dialog could
  briefly show at the window's top-left corner — is fixed.
- Automated test coverage was extended to cover this release's changes directly:
  the startup-speed fix, the flow duration/regime math, the shapefile/GeoJSON readers,
  screen-relative window sizing, and the menu conversions' enabled/disabled state.

### Upgrading

Nothing to do: settings files, run history and preferences are unchanged.


---


## CWatM GUI 1.05 — what is new

*Released 11 August 2026. Previous release: 1.04 (10 August 2026).*

This release opens the editor to **several settings files at once**, and works on the
four windows you use **before and after** a run — the ones that tell you what your
settings say, what CWatM will write, whether the data is sound, and what a finished run
actually used. Each of them could show you something; none of them could tell you enough.

---

### 1. Tabs — several settings files open at once

Comparing two settings files, or preparing a variant beside the original, meant loading
one, reading it, loading the other back. The editor now holds **one tab per settings
file**, in a bar between the button row and the editor.

| | |
|---|---|
| **The active tab is the application** | RUN CWATM, the Start/Spin/End dates, PathOut, MaskMap and Gauges boxes, Check settingsfile, Show Basin, Check Data, the Excel editor and the Analyse windows all work on the file of the tab you are looking at — switching tabs swaps the whole left panel with it. |
| **Every tab keeps its own editing state** | Undo history, bookmarks, folded sections, changed-line highlights and the red Check-settingsfile marks belong to the tab, not to the window. |
| **Add, close, reorder** | The small **+** right of the last tab opens an empty one; an **✕** appears on the tab under the mouse to close it; tabs can be dragged into another order. A tab with unsaved edits carries a **`*`**, and on exit you are asked once per unsaved file. |
| **One file, one tab** | Loading a file another tab already has brings you to that tab instead of opening a second copy — two tabs on one file would mean two independent versions of the text, and the second Save quietly discarding the first tab's work. *Save As* onto another tab's file is refused for the same reason. |
| **They come back** | With **Load previous settings at start** (Preferences ▸ Startup & Model) ticked, *all* the tabs are reopened on the next start, the one you were working in on top. |

**Right-click a tab** for **Delete Tab**; **Copy Tab**, which writes what the tab
currently shows — unsaved edits included — to `settings_2.ini` next to it and opens that
in a new tab, so a scenario variant is two clicks; **Run CWatM**, which runs *that tab's*
file in its own Windowed Run window, beside whatever else is running; and **Link
scrolling**, which ties a tab to the one before it — scroll either and the other follows,
fold `[OPTIONS]` in one and it folds in the other, so switching between the two lands you
on the same lines.

Comparing two open files got shorter with them:

- **Settings ▸ Compare Tab (F8)** colours every line that differs from the neighbouring
  tab light green **in both tabs**, right in the editor. F8 again clears it; nothing is
  written to either file.
- **Settings ▸ Compare settings** opens with the active tab in the left pane and the
  neighbouring tab in the right one — with two files open, a side-by-side diff is one
  menu click.

Tabs are part of the **Expert** skill level and can be switched off in
**Preferences ▸ Editor & Dates ▸ Use Tabs** (on by default). Unticking hides only the
bar: the open tabs keep their content and the file you were working in stays in the
editor.

### 2. Change Options — what does this switch do?

The `[OPTIONS]` tick boxes were a flat, unexplained list. Now:

| | |
|---|---|
| **ⓘ per option** | A small circled **i** next to each switch. Hover it to read what the option controls and what True/False mean — 34 switches are described so far, from `TemperatureInKelvin` to `static_irrigation_map`. |
| **Grouped by topic** | Meteo & evaporation · Grid & soil · Snow & glaciers · Water demand · Crops · Groundwater & MODFLOW · Water bodies & routing · Initial conditions · Output & reporting · Water balance (debug) · Other. |
| **Filter + Changed only** | Find a switch by name; or see just what you altered since opening the window. |
| **Change marks + Revert all** | A dot on every option you changed, and one button to put them all back. |
| **Add option…** | Offers the switches CWatM understands that your file does not define yet, and writes the chosen one into `[OPTIONS]`. |
| **Not modal** | The settings editor stays readable beside the window, and it remembers its size and position. |

Two long-standing bugs went with it: an option written with a comment after it
(`includeGlaciers = False   # no OGGM data yet`) **never appeared in the window at
all**, and ticking a box **deleted the comment**. Ticking is now also a single
**Ctrl+Z** in the editor.

### 3. Add output variables — pick the right one, with the right index

CWatM offers 580 output variables in one alphabetical list. Now:

- **Grouped by topic** (snow, meteo, evaporation, soil, groundwater, lakes, routing,
  water demand, crops, balance totals, static maps) and the **filter box searches the
  unit, long name and description** as well as the name — typing *evapo* finds
  `actualET`.
- **A ✓ marks every variable your settings file already writes**, in green and bold,
  with the `OUT_…` keys and line numbers in its tooltip. Tick **Only variables already
  in the settings file** and the picker becomes an overview of your outputs. Clicking a
  ✓ variable takes it out again.
- **Array variables are handled.** `actualET` is calculated per land cover and is
  invalid as an output without an index. Such variables are marked **`[index]`**, and
  both click styles now ask which one **by name** — *1 - grassland*, *0,2 - top soil
  layer, irrPaddy* — instead of leaving you to guess a number. Check settingsfile flags
  a wrong index from the very same table, so the checker and the picker cannot disagree.
- **No Refresh button**: the window re-reads the settings file when you come back to it,
  and rebuilds the list only if you changed an option that filters it.

### 4. Restore settingsfile — a result file explains itself

Every CWatM discharge/ET output carries the complete settings file and the input-file
list of the run that made it. Until now you could only *write it out and load it* —
replacing the file you were working on, unseen.

- **A summary card** on top: title, when it was created, which CWatM version, which
  settings file.
- **Preview settingsfile** — the stored settings in a read-only editor, with colouring
  and folding. From there **Save as…**, **Compare with current** (a side-by-side diff
  against your loaded file: *what did this run do differently?*), or **Load into editor
  (unsaved)** — nothing is written to disk and one **Ctrl+Z** takes it back.
- **Show Inputfiles now checks them.** For each recorded file: is it still there
  (**missing**, red), is it still the version the run used (**changed since the run**,
  orange, with the file's current time stamp), or is everything as it was? A line above
  counts them, and a **double-click opens the file** — a NetCDF in the map viewer.
- **Show in Journal** jumps to the run that wrote the file.
- **Ctrl+C, a right-click menu and Export as CSV** on both tables — before this, nothing
  could leave the window at all.
- Buttons a file cannot serve are **greyed out with the reason**, instead of explaining
  it after you click; the restored file is suggested as `<title>_<run date>.ini` so
  restoring several runs into one folder no longer collides.

Fixed here: *Check Data ▸ Restore settings from discharge map* wrote the settings file
**one character per line** — it looped over the stored text as if it were a list of
lines. It now opens the same Restore settingsfile window, so there is one implementation
instead of two.

### 5. Check Data — no longer a frozen window

The data check opens every input map your settings reference. It used to do that in the
GUI thread, so the whole application stopped responding — with no progress, and with
every message printed into the main output box *behind* the dialog, where it could not
be seen.

- **It runs in the background**, with the elapsed time shown; the window and the rest of
  the GUI stay usable. (There is still no Stop: CWatM's check has no break point.)
- **CWatM's output appears in the window**, in a log pane under the table — including
  the full traceback when something fails.
- **Unsaved changes are caught first.** CWatM reads the settings from disk, so an
  unsaved editor would have checked a different file than the one you see.
- **Reading the results**: problem rows are tinted across their full width and counted
  above the table (*"312 rows · 7 not valid · 3 date mismatches"*), columns are
  **sortable**, a **filter box** narrows them, and a **double-click on a row jumps to
  that key** in the settings editor.
- **Run Check is disabled for a coordinate MaskMap** — the window always said it needed
  a MaskMap map, but let you press the button and fail deep inside CWatM.
- The result CSV defaults to **`<PathOut>/check_cwatm1.csv`** (it used to be written to
  whatever the working directory happened to be), and **Copy Table** / **Export CSV**
  take exactly the rows shown.

---

### Also in this release

- **Five windows were never themed**: a stylesheet ended in `}}` — an escape only inside
  an f-string — so Qt rejected the whole sheet. The **Journal of Runs** table and its log
  viewer, the **Batch Run** log viewer, the **Windowed Run** progress bar, the **CWatM AI**
  input box and the **Output Explorer** header now follow the colour mode like everything
  else.
- **`src/gui/utils/var_dims.py`** is the new single source for which model variables are
  arrays and what index they need (mirrored from CWatM's allocation lists). Check
  settingsfile validates against it; Add output variables offers the choices from it.
- **Hidden Run CWatM is now Windowed Run CWatM** — the same window (its own OS process,
  several at once), under a name that says what it does: *run CWatM in a separate
  window*. It is what a tab's right-click **Run CWatM** opens, and what the Journal of
  Runs' **Re-run** starts.
- **The FAQ gained three sections** (options & output variables, Check Data, reading a
  result file's settings) and lost three stale answers — including a *Clear checking
  (Shift+F4)* shortcut that no longer exists, and a dozen Linux questions filed under the
  heading *Excel sheets*.

### Upgrading

Nothing to do: settings files, run history and preferences are unchanged. Check Data now
opens as a normal window rather than a modal dialog, so you can leave it open while you
work in the editor.


---


## CWatM GUI 1.04 — what is new

*Released 10 August 2026. Previous release: 1.03 (7 August 2026).*

Two areas changed in this release: the **Excel workbook editor** moved and grew up, and
the **Batch Run** was rebuilt around not losing work.

---

### 1. Excel workbook editor — now in Tools, and much closer to Excel

**The separate *Excel* menu is gone.** Its single item now lives in
**Tools ▸ Excel Crops/Reservoirs**, directly below *Change Options*. It behaves exactly
as before — it opens the workbook named in the settings `Excel_settings_file`, with all
its sheets on tabs — and it is still greyed out when the settings file has no such key.

What the editor gained:

| | |
|---|---|
| **Bold** | Mark cells and press **B** in the symbol bar or **Ctrl+B**. Pressing it again on cells that are all bold removes it. It is written into the workbook when you save, and **Ctrl+Z** undoes it. |
| **Symbol bar, top left** | ⧉ copy · ✂ cut · 📋 paste · 🗑 delete │ **B** │ ↶ undo · ↷ redo. Each button does what its shortcut does and is greyed out when it cannot be used. The sheet name is no longer repeated above the table — it is on the tab. |
| **The header row is editable** | Row 1 is shown on the frozen strip above the table; you can now edit it there (double-click, F2, or just type) to rename a column. Marking cells in the header row and pressing **B**, Delete, Ctrl+C/X/V or Ctrl+Z acts on the header row, not on the table below. |
| **The header row stays put** | Clicking it or spinning the mouse wheel over it scrolls the table underneath instead of scrolling the header out of sight. |
| **Clearer selection** | Marked cells are dark gray, a whole marked column or row a darker shade still. |
| **Column widths** | Columns are sized to their content **and their header** — a long header no longer runs into the next column. Text that still does not fit is cut off at the column edge instead of being painted over the neighbouring cell. Widen a column to read the rest. A few known columns keep a guaranteed minimum: the reservoir IDs in *Reservoir_transfers*, and the description column of *Reservoirs*. On a very wide sheet the B and C columns are 70 % wider than the rest, since those name the rows. |
| **Big workbooks stay responsive** | The file is read in the background — the window shows *Loading …* instead of freezing, which matters on a network drive. A sheet with a thousand columns now opens and scrolls immediately: it used to block the whole application for minutes, and a Select All left it unusable. |
| **Nothing is lost silently** | Reload, Load and closing the window ask first when a sheet still holds unsaved edits. |

### 2. Batch Run — safer, and useful for comparing scenarios

**Before anything starts, the scenarios are checked.** A batch is expensive and its worst
failures are silent, so these are caught up front:

- *refused*: a row without a **PathOut** (it would write into the base PathOut together
  with every other scenario), two rows sharing a PathOut (they would overwrite each
  other's results), a PathOut that cannot be created;
- *asked*: an override key that is **not in the base settings file** (it would be added
  silently as a new key — a typo otherwise runs the base value to completion), a
  duplicate scenario name, an output folder that already holds files, or a parallel count
  well beyond half the machine's cores.

**Every scenario writes its own log** to `<PathOut>/cwatm_out.txt` instead of mixing into
the main output box, where parallel scenarios used to interleave into one unreadable
stream. Hover a failed row to see the real error; right-click for **Show log**.

**Right-click a scenario** to run just that one, re-run everything that failed, open its
output folder, show its log, or see **what it changes in the settings file** side by side
with the base.

**Following a long batch**: each row shows its **duration**, and the line under the title
reads `3/20 finished · 2 running · 15 queued · ~1:12:30 left`. When it is done the
taskbar entry flashes and the line becomes a summary. Progress is drawn as a bar.

**Comparing the results** — the reason a sweep is run at all: **Compare results**
overlays the same result file from every scenario in a single Timeseries plot, each line
labelled with its scenario.

**Scenario tables**: **Import CSV / Export CSV** (build them in Excel; the export
includes each row's duration, status and last discharge, so it doubles as the result
table). The table is now remembered **per settings file** — opening another project no
longer greets you with the previous project's scenarios and its PathOuts.

**Interruptions**: tick **Skip finished** to resume a batch without re-running the
scenarios that already have results, and **Stop on first failure** to hold the queue back
when something fails (runs already going are left to finish).

Fixed along the way: two scenarios whose names differ only in punctuation (`run 1` /
`run_1`) wrote and deleted the *same* temporary settings file while both were running;
stopped scenarios left temporary files behind and disappeared from the Journal of Runs.

---

### Also in this release

- **Opening a file or folder** (Analyse ▸ Open PathOut Folder, the Journal of Runs, Output
  Explorer) now works on Linux and macOS as well, not only Windows.
- **Running on Linux** is documented end to end in `cwatm_gui_linux.md`, together with a
  `gui.sh` launcher that sets up remote-display (Xming/VcXsrv/X2Go) rendering and
  diagnoses a broken environment with `./gui.sh --check`.

### Upgrading

Nothing to do: settings files, run history and preferences are unchanged. The Excel item
has simply moved from the *Excel* menu into **Tools**.
