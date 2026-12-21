# Plan: a message-based plugin system for the CWatM GUI

*Written 21 Dec 2026. A plan only - nothing is implemented yet.* Background, security analysis
and the frozen-exe notes: [`ideasforgui.md`](ideasforgui.md), idea 3 (Plugins).

**The core rule:** a plugin talks to the GUI **only through messages**. In version 1 the
messages stay inside the GUI process (one thread + queue per plugin); later they can go over a
pipe to a separate process (`CWatM_model.exe --plugin`) without changing any plugin.

## Decisions (21 Dec 2026)

| Question | Decision |
|---|---|
| Where the items a plugin adds go | A **top-level `Plugins` menu** (plus the settings editor's right-click menu) |
| Experience level | **Beginner sees neither** Configure ▸ Plugins nor the `Plugins` menu; Advanced and Expert see both |
| Scope of version 1 | Steps 1-9 below (in-process, install from file). Separate processes, catalog and signing come later |
| Where plugins are stored | **`src/gui/plugins/`** (one sub-folder per plugin) |
| Where the plugin framework lives | **`src/gui/plugin_api/`** (protocol, plugin-side API, host, manager) - kept apart from the plugins themselves |
| Position of the Plugins menu | **Right of Analyse** |
| Layout of the Plugins menu | **One sub-menu per plugin** (named after the plugin) |
| Built-in plugins | **Start enabled**, but are **loaded last** - after the window shows and after the background warm-up, so the GUI still opens fast |

### Storage: `src/gui/plugins/` and the frozen exe
`src/gui/plugins/` works as is for a **source run**. For the **frozen exe** two things have to be
planned, because there the code lives only in the PYZ and `src/` does not exist on disk:
1. **The build copies `src/gui/plugins/` as data files** (not into the PYZ - plugins are loaded
   from files) to `_internal/plugins/`. The loader looks there when frozen.
2. **An installer update replaces the installation folder.** Plugins *shipped with the GUI*
   (the example plugin, IIASA's own) can live there. **Plugins a user installs later** would be
   lost at the next update (and the folder may be read-only), so those go to a per-user folder,
   `%LOCALAPPDATA%\CWatM_GUI\plugins\`. The loader reads both; the Plugins window shows where
   each plugin comes from ("built-in" / "installed"); a built-in plugin can be disabled but not
   uninstalled.

So: **`src/gui/plugins/` = the plugins that come with the GUI** (source and frozen), and the
per-user folder = plugins installed by the user. If every plugin should come with the GUI (no
user installs), the per-user folder is not needed.

## 1. Architecture

| Part | Where | What it does |
|---|---|---|
| **Protocol** (no Qt) | `src/gui/plugin_api/protocol.py` | `PLUGIN_API = 1`; message format: request `{id, op, args}`, answer `{id, ok, result \| error}`, event `{event, data}`; the **one list of allowed ops** with argument types (like `control_tools.TOOLS`) |
| **Plugin-side API** (no Qt, stdlib only) | `src/gui/plugin_api/api.py`, importable by plugins as `cwatm_plugin` | The `api` object: `api.add_menu_item(...)`, `api.get_value(...)`, `api.on("run_finished", fn)` - every call becomes a message. Two transports behind it: **thread + queue** (v1) and **pipe** (later) |
| **Host** (GUI side, Qt) | `src/gui/plugin_api/host.py` | Receives messages on the GUI thread, checks op + the plugin's permissions, calls the handler, sends events; tracks each plugin's menu items so a disabled plugin is removed cleanly |
| **Command layer** | shared with `src/gui/components/control_commands.py` | The Claude-control handlers (`get_state`, `get_value`, `set_value`, `list_pathout`, `open_viewer`, ...) are **reused** - one implementation for Claude and plugins ("a second face on existing behaviour") |
| **Manager** | `src/gui/plugin_api/manager.py` | Finds plugins (both folders), checks manifests, keeps enable/disable state, installs/uninstalls, records errors |
| **Window** | `src/gui/widgets/plugins_window.py` | *Manage plugins* |
| **Plugins** | `src/gui/plugins/<id>/` (+ `%LOCALAPPDATA%\CWatM_GUI\plugins\<id>\`) | The plugins themselves |

**Even in-process, each plugin runs in its own thread with a message queue.** A plugin is
therefore always asynchronous: a slow plugin cannot freeze the GUI, and it behaves exactly as it
will later in its own process. Moving it out of process only swaps the queue for a pipe.

## 2. Plugin format

A plugin is a folder (or a `.zip` of one, for installing):
- `plugin.json` - `id`, `name`, `version`, `author`, `description`, `plugin_api` (e.g. `1`),
  `min_gui` (e.g. `1.16`), `entry` (e.g. `main.py`), `permissions` (list)
- `main.py` with `def start(api): ...` and optionally `def stop(): ...`
- optional `vendor/` for small pure-Python libraries

Plugin folders contain no `__init__.py` requirement for the GUI's own package: they are loaded
by path, never imported as `src.gui.plugins.<id>` (so the build does not pack them into the PYZ).

## 3. Plugin API version 1 (small on purpose)

| Group | Ops | Permission needed |
|---|---|---|
| Menus | `add_menu_item` (into the plugin's own sub-menu of the top-level **Plugins** menu), `add_context_item` (editor right-click; gets line + section), `remove_item` | - |
| Read | `get_state`, `get_value`, `get_settings`, `list_pathout`, `read_output` (csv / nc summary) | `read_settings`, `read_outputs` |
| Write | `set_value` (one undo step, through `set_content_preserving`) | `write_settings` |
| Show | `show_message`, `show_table`, `open_viewer` (Timeseries / NetCDF / ...), `log` (output box, prefixed `[plugin name]`) | - |
| Run | `run_cwatm`, `run_status` (after `run_guard.output_problems`, like Claude) | `run` |
| Events (GUI → plugin) | `settings_loaded`, `settings_saved`, `run_started`, `run_finished`, `menu_clicked`, `gui_closing` | - |

**Not offered:** tokens, the account, deleting files, direct widget access.
**Permissions are checked by the host** for every op - only partial protection in-process (a
plugin can still `import keyring`), real protection once plugins run in their own process.

## 4. Menus

### Configure ▸ Plugins ▸ (managing) - hidden for Beginner
- **Manage plugins…** - opens the Plugins window
- **Install plugin from file…** - pick a `.zip`, confirm
- **Open plugin folder** - the per-user folder
- **Reload plugins** - stop all, scan again, start the enabled ones
- *(separator)*
- **one tickable item per plugin** - tick = enabled; a plugin with an error shows ⚠, tooltip =
  the reason

### Top-level **Plugins** menu (using) - hidden for Beginner
- Holds the items plugins add (`add_menu_item`): **one sub-menu per plugin**, titled with the
  plugin's `name`, holding only that plugin's items. Disabling a plugin removes its sub-menu.
- **Hidden while no enabled plugin has added an item**, so the menu bar does not show an empty
  menu.
- Position: **right of Analyse** (in the "analyse results" group, before the `│` separator).
- The level rule goes through the existing mechanism (`menu_builder._beginner_hidden_actions` /
  `_apply_menu_level`); both the Configure sub-menu and the top-level menu are hidden **and**
  their actions disabled for Beginner (so no shortcut of a plugin item fires).

### Plugins window
List: name, version, author, source (built-in / installed), status (enabled / disabled / error /
incompatible), permissions. Buttons: *Enable/Disable*, *Install…*, *Uninstall* (installed
plugins only), *Details* (description + full error text), *Open folder*. Changes apply **at
once**: enable starts the plugin, disable calls `stop()`, removes its menu items and ends its
thread.

## 5. Install, enable, safety
1. **Install from zip:** read `plugin.json`, check `plugin_api` and `min_gui`; **refuse path
   traversal in the zip** ("zip slip": entries like `..\..\x`); show a confirmation with the
   permissions and the sentence *"A plugin has full access to your PC and your Accelerator
   login"*; unpack to the per-user folder `<id>\`; an update replaces the old version only after
   confirmation.
2. **Enable state** in QSettings `plugins/enabled/<id>`. A newly *installed* plugin starts
   **disabled** until the user ticks it. **Built-in plugins start enabled** (no QSettings entry =
   enabled); a user's untick is remembered.
3. **Faults:** every message has a timeout; exceptions in a plugin's callbacks are caught and
   logged to `gui.log` with the plugin's name; **3 errors in a row disable the plugin** with a
   notice; one broken plugin never stops the others or the GUI.
4. **Startup - plugins load last:** the main window's construction imports nothing from
   `src/gui/plugin_api/` except what the menu needs (Configure ▸ Plugins is built from the
   manager's folder scan of `plugin.json` files only - no plugin code runs). The enabled plugins
   are started **after the window shows and after `cwatm_gui.py`'s background warm-up** (the
   pandas/xarray/rasterio import and the QtWebEngine pre-warm), one after another, each in its
   own thread; the Plugins menu appears when the first one adds an item. So even a slow or
   heavy plugin cannot delay the window. `CWATM_GUI_STARTUP_PROFILE=1` gets a milestone per
   plugin start, to check this.

## 6. Steps (version 1 = steps 1-9)

| # | Step | Result |
|---|---|---|
| 1 | Protocol + op list + `PLUGIN_API` (`src/gui/plugin_api/protocol.py`) - **done 21 Dec 2026**, `tests/test_plugin_protocol.py` | The contract, tested without Qt |
| 2 | Move the Claude-control handlers into a shared command layer - **done 21 Dec 2026**: `components/gui_commands.py` (`GuiCommands(mw, caller)`, `cmd_*`), `utils/settings_text.py`, `ControlCommands` now a subclass; tests `test_gui_commands.py`, `test_settings_text.py` | One implementation for Claude and plugins |
| 3 | Plugin-side `api` with the thread + queue transport - **done 21 Dec 2026**: `plugin_api/transport.py` (`InProcessTransport`, JSON on every message), `api.py` (`PluginAPI`, `PluginError`, importable as `cwatm_plugin`), `runner.py` (`PluginRunner`: load by path, one daemon thread, `_hello`/`_error`/`_stop`/`_stopped`, no nested callbacks, call timeout, `stop()` time limit); `tests/test_plugin_runner.py` against a fake host | Plugin code runs and talks only in messages |
| 4 | Host: dispatch, permission check, events, per-plugin item tracking - **done 21 Dec 2026**: `plugin_api/host.py` (`PluginHost`, `PluginSession`): messages read on the GUI thread (a queued signal from the plugin thread), every request checked again + the manifest's permissions, run through `GuiCommands` (a plugin run never saves), menu/right-click items only recorded (`items`, `items_changed`; the menus are step 6), `click`/`context_click`/`broadcast`, `run_finished` from the run journal, plugin messages plain text + non-modal, 3 errors in a row disable a plugin; `tests/test_plugin_host.py`. Still to wire (step 5/6, where the host is created): `settings_loaded`, `settings_saved`, `run_started`, `gui_closing` → `shutdown()` | The GUI side of the messages |
| 5 | Manager: both folders, manifest check, state, errors - **done 21 Dec 2026**: `plugin_api/manager.py` (`scan`, `PluginInfo`, `PluginManager`: built-in on / installed off, `plugins/enabled/<id>`, `set_enabled` acts at once, `status`, `reload`, conflicts / bad / incompatible manifests listed with the reason); started by `cwatm_gui._start_plugins_when_warm` → `CWatMMainWindow.start_plugins` after the warm-up; events `settings_loaded` / `settings_saved` / `run_started` + shutdown on close wired; example plugin `src/gui/plugins/hello/`; the spec ships `src/gui/plugins` as data to `_internal/plugins`; `tests/test_plugin_manager.py` | Plugins found and started |
| 6 | Menus: Configure ▸ Plugins ▸, the top-level **Plugins** menu, right-click entries; Beginner hiding - **done 21 Dec 2026**: `components/plugin_menus.py` (`PluginMenusMixin`, also holds `start_plugins` / `_plugin_event`); Configure ▸ Plugins = a tick per plugin + Reload + Open plugin folder (filled on open; a plugin that cannot run greyed with the reason); **Plugins** right of Analyse, one sub-menu per plugin, hidden until an item is added; the editor's right-click via `SettingsEditor.context_menu_hook`; none of it for a Beginner (`_update_plugin_menus_visibility` from `_apply_menu_level`); 19 translation rows; `tests/test_plugin_menus.py` | Visible in the GUI |
| 7 | Plugins window + *Install from file* with confirmation + zip-slip check - **done 21 Dec 2026**: `plugin_api/installer.py` (`inspect_zip`: plugin.json at the top or in the one top folder, manifest check, zip slip / links / reserved names / zip bomb / file-count limits, a built-in id refused; `install` via `<id>.installing` + `<id>.old`, never half a plugin; `uninstall` only inside the user folder); `PluginManager.install` / `uninstall` / `stop_and_wait` (a running plugin is stopped before its files change; an update keeps on/off, a new install starts off); `widgets/plugins_window.py` (`PluginsWindow`); Configure ▸ Plugins ▸ *Manage plugins…* / *Install plugin from file…* first, as planned; the confirmation names author, permissions and the full-access warning, default *Cancel*; 52 translation rows; `tests/test_plugin_install.py` | Manage without touching folders |
| 8 | **Example plugin** in `src/gui/plugins/` (e.g. *Discharge at a station*: a Plugins menu item that reads the output and opens Timeseries) + author guide `documentation/CWatM_GUI_Plugins.md` - **done 21 Dec 2026**: `src/gui/plugins/discharge_stations/` (permission `read_outputs` only; *Discharge table* = period / mean / lowest / highest of every station in every `discharge*.csv` of PathOut, *Open newest discharge file* = Timeseries, after a successful run into that PathOut one line per station in the output box); `read_output` got `start` (paging, 2000 lines a call); a plugin's `open_viewer` path must lie inside PathOut (checked in the host); the guide, also under Help ▸ *Writing plugins* (hidden for a Beginner, bundled by the spec); `tests/test_plugin_discharge.py` | Proves the API; the template for others |
| 9 | Frozen build: `src/gui/plugin_api/api.py` importable as `cwatm_plugin`, `src/gui/plugins/` copied to `_internal/plugins/`, the standard-library set in the spec; test on a PC without Python | Works in the exe |
| 10 | *Later:* `CWatM_model.exe --plugin <folder>` with the pipe transport | Real isolation, no plugin changes |
| 11 | *Later:* catalog (JSON list + zips), update check, signed plugins | Easy, safe distribution |

## 7. Project rules that come with it
- **Translations:** every new label, menu item and message gets a row in
  `translations/ui_strings_languages.csv` (`tests/test_i18n_backlog.py` enforces it).
- **Uninstaller + privacy notice:** name `%LOCALAPPDATA%\CWatM_GUI\plugins\` (rule for new places
  where user data is stored); the uninstaller asks whether to keep installed plugins.
- **Docs:** `CLAUDE.md` menu table (Configure is no longer "the only item" + the new top-level
  Plugins menu + the level rule), `documentation/CWatM_GUI_Internals.md` (plugin system),
  `CWatM_GUI_Features.md` and `CHANGELOG.md` (user-facing), `CWatM_GUI_Build.md` (the spec
  changes), the author guide.
- **Invariants:** `tools/check_invariants.py` keeps its rules for `src/gui/plugin_api/`; plugins
  in `src/gui/plugins/` are checked by the same rules (they ship with the GUI).
- **Tests** (pure logic, no window): protocol validation; manifest checks (wrong API version,
  `min_gui`, zip slip); enable/disable state; permission refusal; a fake plugin through the
  thread transport, including removal of its menu items on disable; the 3-errors counter;
  Beginner hiding of both menus.

## Open points
None - all decided (see Decisions).
