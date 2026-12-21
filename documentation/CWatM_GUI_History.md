# CWatM GUI — developer history

The **why it is like this** record for developers: renames, removed features, and the
story behind fixes and regressions. `CLAUDE.md` states only what is true *now*; when a
rule there exists because of something that went wrong, the story lives here.
User-facing release notes are in [`CHANGELOG.md`](CHANGELOG.md).

> **Editing:** add an entry here (newest first inside each section) when you rename,
> remove or fix something whose history explains a current rule. Keep the rule itself
> in `CLAUDE.md` (or `CWatM_GUI_Internals.md`) and link back if useful.

## Renames (old name → current name)

Where an internal name kept the old spelling, it is noted — do **not** "fix" those, they
are persisted keys or file names.

| Old | Current | Kept under the old name |
|-----|---------|-------------------------|
| "Load Text" button | File ▸ Load .ini | — |
| Settings ▸ Compress All | Settings ▸ Fold All | — |
| Settings ▸ Expand All | Settings ▸ Unfold All | — |
| Top-level **Excel** menu | Tools ▸ Excel Crops/Reservoirs (Setup & Data, below Change Options) | — |
| Tools ▸ Run Ledger | RUN CWATM ▸ Journal of Runs | the window, `utils/run_ledger.py`, `run_ledger.json` |
| RUN CWATM ▸ Hidden Run CWatM | RUN CWATM ▸ Windowed Run CWatM | module `hidden_run_window.py`, geometry key `hidden_run`, journal `kind="hidden"` |
| Tools ▸ Show Basin2 | Tools ▸ Show Basin (`basin_viewer2.py`) | the module name |
| Analyse ▸ NetCDF2 (`analysis_netcdf2.py`) | Analyse ▸ NetCDF (`analysis_netcdf.py`) | — |
| `analysis_netcdf.py` (data layer + Plotly viewer) | `analysis_netcdf_base.py` (`NetcdfDataBase`, data layer only) | — |
| Check settingsfile + separate *Clear checking* (Shift+F4) | one F4 toggle item (`toggle_check_settings`) | — |
| Shop animals `fish` / `sailboat` | `trout` / `bottle` (migration `20261007120000_shop_animals_v2.sql`; purchases cascade, nobody lost an animal) | old emoji names map to the same codes in `account_shop.ANIMAL_CODES` |
| CWatM account on **Supabase** (`account_client.py`, `supabase/`, Register / Forgot password / username login) | the **Accelerator login + points service** (`accelerator_auth.py`, `accelerator_account_client.py`, `accelerator_backend/`) | the worker ops keep their names (`award_run`, `get_status`, …), so the mixin and dialogs did not change; `account_errors.py` holds `AccountError` |
| Spendable *points* / *earned in total* | **droplets** (`balance`) / **points** (`earned_points`) | the service and status keys keep `balance` / `earned_points`; the Shop's `not_enough_points` refusal code is unchanged |
| Leaderboard ranked by the *actual* points | ranked by **earned points** | a purchase or decay no longer costs rank |
| Account window ▸ *Delete account…* | ▸ **Reset my CWatM history…** (`reset_history`, route `/delete`) | the Accelerator account itself is Accelerator's; the dialog says *contact Accelerator support* |
| `t5*` routing libraries | `t6*` (`t6.dll`, `t6_linux.so`, `t6_mac_arm64.so`, `t6_mac_x86_64.so`) — since CWatM 1.07 | — |

## Removed features

- **Former side buttons** (Load Text, Actualize, Options, Show Basin, Check Data) and the
  **"Write output" checkbox** — removed from the code, not just hidden; their actions
  are in the menus. **Actualize** had also saved to disk; it was replaced by the
  debounced auto-apply of field changes (which never saves).
- **Classic native-canvas / Mercator basin viewer** (`BasinWindow`/`BasinCanvas` in
  `basin_viewer.py`) — replaced by the folium EPSG:4326 Show Basin.
- **Plotly heatmap NetCDF viewer** — replaced by the folium/Leaflet NetCDF viewer.
- **Restore settingsfile ▸ Show in Journal** and its Close button — removed outright.
- **🎤 Voice dictation** (CWatM AI) and its `speech_recognition`/`pyaudio` libraries.
- **Use Modflow pre-warm** setting — runs are child processes, so a GUI-side flopy
  import never helped them.
- **Run model in separate process** — no longer shown in the UI; the action is still
  created standalone (`_init_configure_state`, default ON, persisted `run/subprocess`).
- **Skill-level menu radios** — `_sync_level_menu` / `_level_menu_actions` are the
  leftover, now a guarded no-op kept for a future menu.
- **CWatM AI browser-cookie login** (2026-10-13) — the one-click auto-detect
  (Firefox → Chrome → Edge → Opera via `notebooklm login --browser-cookies` +
  `rookiepy`), its *Choose browser…* button and the Playwright-Chromium download
  fallback. Reading a browser's Google cookies was invasive, and on Windows
  Chrome/Edge/Opera needed "Run as administrator" (app-bound encryption). Replaced by
  **Login → choose Edge / Chrome → Google's sign-in page in that browser**;
  both through our own `notebooklm_browser_login.py` (notebooklm's login knows
  only Chromium, and with Chrome it waited forever for a NotebookLM URL Google did not
  always land on — ours detects the sign-in cookies). playwright moved from "source only" into the exe (~105 MB).
- **CWatM AI Firefox login + old window look** (2026-10-13) — the Firefox choice
  (Playwright `moz-firefox` over WebDriver BiDi) was dropped from the browser picker;
  the window was redesigned flat (header card, chat blocks, composer) and its **Exit**
  button removed (the window's close button does the same).
- **CWatM AI** (2026-12-20) — removed completely at the user's request: the menu-bar
  button, `notebooklm_window.py` / `notebooklm_worker.py` / `notebooklm_client.py` /
  `notebooklm_browser_login.py`, the `--notebooklm-browser-login` child mode, the
  *Preferences ▸ Editor & Dates ▸ NotebookLM* row (`notebooklm/*` QSettings keys are simply
  no longer read), the uninstaller's Google-session step, `tests/test_notebooklm_login.py`,
  `documentation/CWatM_AI_NotebookLM.md`, `notebooklm_help.md`, `ai.md`, 32 translation rows,
  and its libraries (`notebooklm-py`, `playwright`, `greenlet`, `pyee`, `httpx`, `httpcore`,
  `h11`, `anyio`, `sniffio`, `rich`, `markdown-it-py`, `mdurl`, `Pygments`, `filelock` -
  none used by anything else; `click` stays for rasterio/dask). The spec now **excludes**
  `notebooklm`/`playwright`/`pyee`. The gitleaks Google-session-cookie rule stays (an old
  session file must never be committed). Privacy notice → DRAFT 10 / `PRIVACY_VERSION`
  `2026-12-20-draft10`.
- **Single-file `cwatm_gui.spec`** — only the one-folder `cwatm_gui_dir.spec` remains.
- **`build_env/`** — a copied venv, deprecated; the project venv is `venv/`.
- **`cwatm`/`src` trees as PyInstaller datas** — code ships only in the PYZ (report §4.2).

- **The Supabase account** (2026-11): `supabase/` (migrations, the `login-with-username` and
  `delete-account` Edge Functions), `account_client.py`, `account_store.py`,
  `account_validation.py`, the **LoginDialog** (Log in / Register / Forgot password with the
  emailed-code steps), the old **AccountWindow**, the `supabase*` / `postgrest` / `storage3` /
  `realtime` requirements and spec bundles, the gitleaks Supabase rules and the CodeQL
  JavaScript/TypeScript scan. Replaced entirely — **no migration** of old accounts, points or
  badges (a clean cutover, decided explicitly). Also gone with it: the username, institute and
  the user's **own location** (and the *User location* layer of the World Map, `USER_LAYER =
  False`), the grandfathering of Advanced/Expert for pre-Shop accounts, and the stored
  email/password.

## Fixes and regressions behind current rules

### Crash in hdf5.dll at load; grey small map until Save; basin cut off (2026-12-21)
Rules: `netcdf_lock.NETCDF_LOCK` around every background NetCDF read, `try_netcdf()` in the
GUI thread; mask builds stale per tab; `mask_preview.picture_rect` never cuts the basin.
Loading `CWatM-Earth-30min/settings_earth_30min.ini` (coordinate MaskMap) crashed the
installed exe - Windows logged access violations in `hdf5.dll` and heap corruption in
`ntdll.dll`. While the background mask build was inside HDF5 (`ups.nc` + CWatM's basin
routine, which uses netCDF4 directly, outside xarray's own lock), the small map read the
bundled 30 arcmin grid in the GUI thread for its approximate picture; every Gauges edit
redraws the map, so it looked like the gauge caused it. The source run happened to miss
the timing. Second: with *Load previous settings* every tab starts a build, and one
window-wide counter dropped all but the last - the tab shown kept "built, no mask" (the
grey approximate picture, no gauge check) until Save forced a rebuild. Third: the picture
was zoomed up to 1.35x past "fit" to fill its frame, which cut off the west and east of
the Danube and the north and south of the Rhine.

### Configure ▸ Plugins became a window; the Hello plugin was removed (2026-12-21)
Configure ▸ Plugins was a sub-menu (Manage plugins…, Install plugin from file…, Open plugin
folder, Reload plugins, then a tick per plugin) and a separate table window with a Details
message box. Both became one item, **Plugins…**, opening a window laid out like Preferences
(`preferences_window.category_style` is shared): the plugins on the left, the selected one's
page - including what Details showed - on the right. `show_plugin_details` and the menu
builders `_fill_configure_plugins_menu` / `_add_configure_plugin_item` were removed. The
example plugin **Hello** (`src/gui/plugins/hello`, *Say hello*) was deleted. A built-in plugin **Explain this line** (`explain_line`: right-click a line, the Claude API explains it from the user's PDFs with citations - idea 1 of `ideasforgui.md`) was written the same day and removed again: the Claude API is a separate, pay-per-question Console account that a claude.ai subscription does not cover. Instead Claude control got the tool `get_cursor_line`, so Claude Desktop / Claude Code explain the line under the cursor on the user's own subscription.

### A plugin's viewer path must lie inside PathOut (2026-12-21)
Rule: `PluginHost._op_open_viewer` passes a plugin's `path` through `_in_pathout` first. The
shared `cmd_open_viewer` accepted any absolute path (Claude may open any result it names),
so a plugin with `read_outputs` could have shown any file on the PC in a viewer - more
than the permission promises ("read the results in PathOut"). Found while writing the
first real plugin (step 8 of `plan_plugins.md`), which also added `start` (paging) to
`read_output`: one call returns at most 2000 lines, and a daily station csv over decades
is longer. The plugin's `run_finished` comes from the Journal of Runs listener the host
already had (so Windowed / Batch runs announce it too) - not from `run_controller`.

### Claude's handlers became the shared command layer (2026-12-21)
Rule: the handlers Claude and plugins share live in `gui_commands.GuiCommands`; Claude's
`ControlCommands` is a subclass, and Claude-specific wording (naming its tools) comes from
`CommandError.claude`. Before, they existed only inside the Claude control server (created
only with Preferences ▸ Claude ticked) and their texts named Claude, so plugins (step 2 of
`plan_plugins.md`) could not use them. The pure text helpers moved to `settings_text.py`;
`OptionsWindow._rewrite_value` delegates there. Test note: a window test that loads a file
must wait for the background mask build before closing the window - closing it mid-build
crashed the next test module (0xC0000005); `tests/test_gui_commands.py` waits for it.

### The points service now reports `counted_runs` (2026-12-21)
Rule: `_heal_lost_points` compares against the status field `counted_runs`; only for an
older service without it does it estimate `earned_points - 5 × len(academy_completed)`
(safe: a completed level is always a paid one, so the estimate can only show too many
runs). Seen: *"the service shows 0 counted runs, this computer remembers 41 - sending them
again"* at three starts in one morning - most likely true, the service losing its ledger on
each stop (README, "Open problem"). A first fix that skipped the check for an older service
was reverted the same day: it would have switched the recovery off until the deploy.

### Claude's `set_option` appended a dead `load_initial` to [OPTIONS] (2026-12-21)
Rule: `ControlCommands.tool_set_option` switches only a key that **is** in `[OPTIONS]`;
a key found in another section is refused with its line + section (use `set_value`), an
unknown key only with `add=true`. Asked to "load the init file", Claude called
`set_option("load_initial", True)`; the key lives in `[INITITIAL CONDITIONS]` (CWatM
reads it with `returnBool`, `initcondition.py`), so `set_key_in_text` silently appended
a second `load_initial = True` at the end of `[OPTIONS]` — the real switch stayed False
and the file got a duplicate key.

### `OUT_suffix` was refused as "Error 135" before CWatM started
Rule: `run_guard.is_output_list_key` - only `OUT_` keys that hold a variable list are
checked (not `*_Dir`, not `OUT_suffix`); Check settingsfile treats `OUT_suffix` as a
file-name suffix (Error 184 characters only). CWatM develop added `OUT_suffix`
(configuration.py: appended to every output file name). The GUI's pre-run check
treated it like `OUT_TSS_…` and refused values such as `scenario-1` with an Error 135
message, so a Windowed Run with the develop model never reached the model - which
looked like the old CWatM still running. When CWatM gains another non-list `OUT_` key,
add it to `run_guard.NOT_OUTPUT_LISTS` and to `settings_check`.

### NetCDF: the unit came only from metaNetcdf.xml
Rule: `NetcdfDataBase._var_meta` - the variable's own `units` / `long_name` attributes
first, `cwatm/metaNetcdf.xml` only for what the file does not say; the point Timeseries
gets them passed in (`TimeseriesWindow.from_point(unit=, long_name=)`). The lookup was
by variable name in metaNetcdf alone, so every variable it does not list under that
exact name (`discharge_monthavg`, `discharge_mean` from Calculate mean, …) showed no
unit on the colour bar or the Timeseries y-axis, although CWatM writes `units` into
every output file. `tests/test_netcdf_var_meta.py`.

### NetCDF Compare A−B: Log scale painted the whole basin red
Rule: `analysis_netcdf.color_norm` uses a **symmetric** log on a difference map.
The ordinary log mapping shifts by zmin (`log1p(z − zmin) / log1p(zmax − zmin)`) so it
works with a zero or negative minimum. On an A−B map (zmin = −zmax) that puts a zero
difference at `log1p(v)/log1p(2v)` ≈ 0.8 of the scale, so nearly every cell came out
dark red. Difference maps now use `sign(z)·log1p(|z|/c) / log1p(vmax/c)` around the
middle, with `c` three decades below the largest difference (`_SYMLOG_DECADES`).
`tests/test_netcdf_log_scale.py`.

### Startup: `basin_viewer` pulled in the whole model during `__init__`
Rule in `CLAUDE.md`: *lazy-importing the module is not enough on its own.*
`basin_viewer.py` used to import `xarray`/`rasterio`/`cwatm.run_cwatm` at its own
**module top level**, and the module gets imported the instant *any* settings file is
loaded into a tab (the gauge-in-mask check, `main_window._rebuild_mask_cache` →
`basin_viewer.build_mask_context`) — which fires **during `CWatMMainWindow.__init__`**
for the construction-time empty first tab, not only when a user opens Show Basin. A
cProfile trace of `CWatMMainWindow()` construction caught this directly: it was the
single largest cost, pulling in xarray/rasterio **and the entire CWatM model tree**
(`cwatm.run_cwatm` → `cwatm_model`/`cwatm_initial`/`readmeteo`/…) even for a raster
MaskMap that never calls `mainwarm`. Fixed two ways, both in `basin_viewer.py`:
(1) `xarray`/`rasterio` are imported **inside** the three functions that call them
(`_load_netcdf_data`, `_load_mask_data`'s and `build_mask_context`'s raster branches);
(2) `import cwatm.run_cwatm` moved into the one branch that calls `mainwarm` (a
coordinate-based MaskMap). On top of that, `tab_manager.build_settings_tabs`'s
construction-time tab passes `defer_warnings=True` through
`add_settings_tab`/`switch_to_tab`/`_activate_tab`, scheduling that one check via
`QTimer.singleShot(0, …)` (`_deferred_warnings`). Verified: right after
`CWatMMainWindow()` returns, neither `basin_viewer` nor `xarray`/`rasterio`/
`cwatm.run_cwatm` are in `sys.modules`.

### Startup: window flash after the speedup
`_prewarm_webengine` (`cwatm_gui.py`) used to create its throw-away `QWebEngineView` as
a **child of the already-shown main window**. Embedding the first-ever
`QWebEngineView` into an already-native, visible top-level window is a known
Qt-on-Windows trigger for that ancestor's HWND to be destroyed and recreated —
invisible when construction took ~6 s, a visible flash (confirmed with
`IsWindowVisible`/`IsZoomed` polling at 20 ms) once construction dropped under 1 s.
Fixed by anchoring the pre-warm view to its **own never-shown top-level `QWidget`**
(`WA_DontShowOnScreen`). Re-polled after the fix: the main window's HWND appears once,
already maximized, and never changes again.

### Frozen NetCDF viewer: `dask.widgets` trimmed
*"Error loading NetCDF data: cannot import name 'get_template' from 'dask.widgets'"* —
an over-eager spec trim excluded `dask.widgets`, but `dask/array/core.py` imports
`get_template` from it at **module level**, so `dask.array` (needed for
`xr.open_dataset(..., chunks={})`) broke. `dask.widgets` is tiny (~10 files, ~10 KB) and
is now deliberately kept.

### Gauge-in-mask check wrong after Copy Mask / Copy Gauge (2026-07-03)
For a coordinate-based MaskMap, running `mainwarm -vgm` on the **on-disk** file gave
wrong "gauge not inside" results right after Copy Mask / Copy Gauge. The basin is now
generated from a temporary .ini holding the **live** content (`_live_content()`).

### MODFLOW child started a second model run
CWatM runs MODFLOW in a `multiprocessing` **spawn** child, which re-imports the main
script as `__mp_main__` with the parent's `sys.argv`. With `cwatm_gui.py`'s
`--run-cwatm` dispatch unguarded, it started a second model run inside the MODFLOW
child (*"start a new process before … bootstrapping phase"*). Now guarded by
`if __name__ == "__main__"`, plus `multiprocessing.freeze_support()`, and the source
child is `cwatm_model.py` (a few lines to re-import, not Qt + the GUI).

### Stray U+2029 in `main_window.py`
A literal paragraph separator put every line-based tool one line out of step
(`str.splitlines()` breaks on it, the tokenizer does not). It is written as an escape
now and `tools/check_invariants.py` rejects exotic line separators.

### Defects the test suite found (all fixed)
- Cell values like `1-2`, `10-2020`, `2026-08-13` were auto-detected as formulas, and
  the **computed number** was written into the workbook CWatM reads.
- `=$B$2` failed standalone — `$` is now stripped before `ast.parse`.
- Journal rows were keyed on (ts, settings, pathout), so deleting one of two parallel
  runs of the same file deleted both — now keyed on `uid` (old key kept as fallback).

### The CWatM account moved from Supabase to Accelerator (2026-11)
**Why:** IIASA wanted the login, the points and the badges on its own platform, with nothing on
a third-party service. **What did not work first:** a GitHub-Actions *validator* that logged into
Accelerator on the user's behalf — Accelerator's **refresh token is single-use and rotating**
(reuse → 401), so one stored token cannot serve many runs; and ordinary users cannot read or
write the ledger *project* (non-members get 403). **What does:** a small HTTP **points service**
running as an Accelerator *interactive routine* (reachable by anyone with its address, woken by an
API call, a read-write folder saved when it stops); the GUI sends the user's **own access token**,
the service verifies it with `/user/me` and keeps one small immutable file per event.
- **Accelerator's firewall refuses Python's default `urllib` User-Agent** (403). The first
  deployment therefore answered every login with 401, and the GUI — correctly — cleared the login,
  so the button stayed "Log in" after a valid code. The service now sends an explicit User-Agent
  and **returns a `reason`** (`accelerator_403 …`, never a token) with every 401/503; keep both.
- **Partial profile updates**: `/profile` changes only the keys sent. When it replaced the whole
  profile, Preferences' *run locations* tick (`share_locations` alone) wiped the leaderboard name.
- **Public routes** (`/run_locations`, `/field_test/record`) exist because the World Map and the
  Field Test record were readable without a login before; they hold anonymous totals only.
- **Points vs droplets**: the old single number was both the rank and the money, so buying a
  badge-neutral animal lowered the leaderboard place. Points (rank, badges) and droplets (spent,
  decaying) were split; the service field stays `balance`.
- The dev account on `main` was not touched: the work lived on the `accelerator-account` branch
  until the user said so.

### Smaller ones
- **Mean Weekly Fluxes, legend click**: a hidden panel kept its old y domain, and plotly
  draws the opaque plot background of a subplot that overlaps another one above it, so
  it cut off the enlarged panel above. The hidden axis now gets a sub-pixel domain
  (`_PANEL_JS`). The lasting choice of panels is the gear window.
- **Batch Run temp files** were keyed by sanitised scenario name; `run 1` and `run_1`
  sanitised alike and clobbered each other — now keyed by row number.
- **Drop on the settings editor** used to insert the path as text instead of loading
  the file — `SettingsEditor.fileDropped` now loads it.
- **Bandit `exclude_dirs: cwatm`** excluded the whole `cwatmpublic` repo (path-substring
  match) — explicit targets only now.
- **Shop migration** (`20261001130000_shop.sql`): accounts that existed when it was
  pushed were **granted** Advanced + Expert (price 0, `granted = true`).

## Report § cross-references
Older notes cite sections of the GUI review report: §3.1 subprocess run · §3.2
plain-text editor · §3.3 metaNetcdf hover tooltips · §4.1 fast startup / lazy imports ·
§4.2 code only in the PYZ · §4.4 openpyxl for xlsx settings sheets · §4.5 splash closes
after `window.show()`.
