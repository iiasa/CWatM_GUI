# Writing a plugin for the CWatM GUI

A plugin adds its own entries to the CWatM GUI: items in the **Plugins** menu, items in the
settings editor's right-click menu, a table or a message, a viewer opened on a result. It is
a small folder of Python files. It talks to the GUI only through **messages** (the `api`
object below), so the same plugin works in the source GUI and in the installed
`CWatM_GUI.exe` on a PC without Python.

Six plugins come with the GUI and are good starting points:

| Folder | What it shows |
|--------|---------------|
| `src/gui/plugins/discharge_stations/` | a real one - reads the station csv files in PathOut, shows a table, opens the Timeseries window, reacts to `run_finished` |
| `src/gui/plugins/explain_line/` | a right-click item (`add_context_item`): sends the clicked line + the lines around it to Claude Code (`claude -p`, the prompt on stdin, the user's own Claude login) and shows the answer as Markdown with `show_text`; permission `read_settings` |
| `src/gui/plugins/mascot_tips/` | listens to `settings_loaded` / `settings_saved` / `run_finished`, works out tips from the settings with fixed rules (pure Python, nothing sent anywhere) and shows one at a time with `show_tip`; two menu items; permission `read_settings` |
| `src/gui/plugins/explain_result/` | reads big result tables page by page with `read_output`, boils them down to a small numeric summary in pure Python, sends only that to Claude Code and shows the answer with `show_text`; writes `result_explanation.md` into PathOut; permissions `read_settings`, `read_outputs` |
| `src/gui/plugins/map_animator/` | a menu that follows PathOut (items re-made on `settings_loaded` / `settings_saved` / `run_finished`): reads a discharge NetCDF, writes a self-contained HTML animation into PathOut and opens it with `open_viewer("browser")`; the page template is a second file of the plugin (`animator.html`); permissions `read_settings`, `read_outputs` |
| `src/gui/plugins/report_export/` | writes a Word report (`cwatm_report.docx`) into PathOut: the settings summary, the statistics of the results and Plotly figures drawn to PNG with `render_figure` (the figures are plain dicts - the plugin needs neither plotly nor kaleido); the `.docx` is written with the standard library (a zip of XML parts) and opened with `open_viewer("document")`; when `plugin_running("explain_result")` says *Explain the result* is on, it first gets Claude's explanation from that plugin's code (loaded from its folder by path) and puts it at the top; permissions `read_settings`, `read_outputs` |

## 1. The folder

```
station_tools/            the folder name = the plugin id
    plugin.json           the manifest (required)
    main.py               the entry file (the name is set in plugin.json)
    vendor/               optional: your other modules and pure-Python packages
```

`vendor/` is put on the import path, so `vendor/helpers.py` is imported as
`import helpers`. The entry file itself is loaded **by its path**, not as a package. Do not
rely on being able to import a second file next to it any other way.

## 2. `plugin.json`

```json
{
  "id": "station_tools",
  "name": "Station tools",
  "version": "1.0",
  "author": "Your name, your institute",
  "description": "One or two sentences: what it does.",
  "plugin_api": 1,
  "min_gui": "1.15",
  "entry": "main.py",
  "permissions": ["read_outputs"]
}
```

| Key | |
|-----|-|
| `id` | required; 2-40 characters, lower-case letters, digits and `_`, starting with a letter; **the folder must have the same name** |
| `name`, `version` | required; shown in the menus and the Plugins window |
| `plugin_api` | required; `1` for this GUI. A plugin that asks for another API is shown as *Does not fit this GUI* and does not start |
| `entry` | required; a `.py` file in the plugin folder |
| `author`, `description` | shown before an install and in *Details* - please fill them in |
| `min_gui` | optional; the oldest GUI version the plugin works with |
| `permissions` | optional; what the plugin may do (below). Ask only for what you use |

Any other key is an error: the plugin is shown as *Broken plugin.json*.

### Permissions

| Permission | Lets the plugin |
|------------|-----------------|
| `read_settings` | read the settings open in the GUI (`get_state`, `get_value`, `get_settings`) |
| `write_settings` | change a value in the editor (`set_value`) - one undo step, **never saved** by itself |
| `read_outputs` | list and read the results in PathOut, open a result in a viewer |
| `run` | start a CWatM run of the settings **as saved** (`run_cwatm`, `run_status`) |

Menus, `log`, `show_message` and `show_table` need no permission. The GUI checks every
call against `plugin.json` again on its side; a call without its permission is refused with
`permission_denied`.

## 3. `main.py`

```python
from cwatm_plugin import PluginError


def start(api):
    """Called once, when the plugin starts. Add your menu items here."""
    api.add_menu_item("table", "Discharge table", on_click=show_table,
                      tooltip="Every station in PathOut")
    api.on("run_finished", lambda data: api.log("A run finished") if data["success"] else None)


def show_table(api):
    try:
        files = api.list_pathout(pattern="discharge*.csv")["files"]
    except PluginError as exc:
        api.show_message(f"Cannot read the results: {exc.message}", level="warning")
        return
    api.show_table("Discharge files", ["File", "Size"],
                   [[f["name"], f["size"]] for f in files])


def stop():
    """Optional: called when the plugin is turned off or the GUI closes (5 s at most)."""
```

## 4. The `api`

Every method sends one message and waits for the answer (30 s at most). It either returns
the result or raises `PluginError`, which has `code` and `message`.

| Call | Permission | Returns |
|------|-----------|---------|
| `add_menu_item(item_id, text, on_click=None, tooltip=None)` | - | an item in your sub-menu of **Plugins**; `on_click(api)` |
| `add_context_item(item_id, text, on_click=None)` | - | an item in the editor's right-click menu; `on_click(api, line, section)` |
| `remove_item(item_id)` | - | |
| `get_state()` | read_settings | `settings_file`, `title`, `unsaved_changes`, `working_dir`, `tabs`, `StepStart`/`SpinUp`/`StepEnd`, `PathOut` + `PathOut_resolved`, `MaskMap`, `Gauges`, `warnings`, `run`, `gui_version`, … |
| `get_value(key, section=None)` | read_settings | `{"key", "value", "line"}` (+ `resolved` when it holds `$(…)`); a list if the key is there more than once |
| `get_settings(section=None)` | read_settings | the text of the settings, or of one section |
| `list_pathout(pattern=None, subfolder=None)` | read_outputs | `{"folder", "files": [{"name", "folder", "size", "modified"}]}` |
| `read_output(path, max_rows=None, start=None)` | read_outputs | a text file: `{"lines", "lines_total", "start"}`, up to 2000 lines from line `start` (page with `start += len(lines)`); a NetCDF file: its variables, dimensions, units and time range |
| `open_viewer(viewer, path=None)` | read_outputs | `timeseries`, `netcdf`, `watercycle`, `flowdiagram` (need a result in PathOut), `basin`, `output_explorer`, and `browser`: an `.html` file in PathOut (for example a page the plugin wrote there) in the desktop's web browser - never inside the GUI, and `document`: a `.docx`, `.pdf`, `.odt`, `.rtf`, `.xlsx` or `.csv` in PathOut in its desktop program (Word, …) |
| `set_value(key, value, section=None)` | write_settings | changes the editor - one undo step, not saved |
| `show_message(text, title=None, level=None)` | - | a non-modal message, `level` `info` or `warning`; text is shown as **plain text** |
| `show_table(title, columns, rows)` | - | a table window; `rows` = list of lists of strings, numbers, `True/False` or `None` |
| `show_text(title, text, markdown=False)` | - | a non-modal, scrollable text window with **Copy** / **Close**; with `markdown=True` the text is rendered as Markdown (headings, bold, lists, `code`, links) - **raw HTML is not rendered**, it shows as text, and links open only safe targets |
| `show_tip(text)` | - | a short tip in the **mascot's speech bubble**: a random animal of the GUI's animals floating above the live discharge trace, plain text, closes by itself after 15 s (later while the mouse is on it); a new tip replaces the one shown. For a sentence or two - longer text belongs in `show_text` |
| `log(text)` | - | a line in the output box, prefixed with your plugin's name |
| `plugin_running(plugin_id)` | - | `{"running": bool}` - whether another plugin is turned on and running |
| `render_figure(figure, width=800, height=400, dpi=192, timeout=90)` | - | the **PNG bytes** of a Plotly figure, drawn by the GUI's own plotly.js (no kaleido needed): `figure` is a `plotly.graph_objects.Figure`, its dict or its JSON text (a plain `{"data": [...], "layout": {...}}` dict is enough - you need not import plotly); `width`/`height` in CSS pixels (96 per inch, 50-4000), `dpi` 48-600. The first figure waits for the drawing page to load (a few seconds); waits up to `timeout` s |
| `run_cwatm()` / `run_status()` | run | start a run of the **saved** file (refused with unsaved changes) / its state |
| `api.on(event, handler)` | - | `handler(data)` for an event (below) |

Paths given to `read_output` and `open_viewer` are relative to PathOut. A path outside
PathOut is refused.

### Events

| Event | `data` |
|-------|--------|
| `settings_loaded` | `path` |
| `settings_saved` | `path` |
| `run_started` | `settings` |
| `run_finished` | `success`, `pathout` - after every run the Journal of Runs records (main, Windowed, Batch) |
| `gui_closing` | - |

`menu_clicked` / `context_clicked` arrive as the `on_click` of your items.

### Errors

`PluginError.code` is one of the following:
- `permission_denied`: the permission is not in `plugin.json`;
- `bad_args`: a wrong or missing argument (raised in your own line, before anything is sent);
- `failed`: the GUI could not do it, e.g. no settings are loaded or the file was not found; `message` says why;
- `timeout`, `too_large` (over 4 MB in one message), `unknown_op`.

An exception your callback does not catch is written to the output box as
`[Name] error in …`. **After 3 errors in a row the GUI turns the plugin off** (⚠ in
Configure ▸ Plugins…).

## 5. Rules

- **Your code runs in its own thread, not the GUI's.** A slow callback does not freeze the
  window, but your next event waits for it. Callbacks are never run nested.
- **No Qt, no GUI toolkit.** Everything visible goes through the `api`. A later version runs
  plugins in a separate process, where there is no Qt; a plugin that keeps to the `api`
  will keep working.
- **Import nothing heavy at the top of `main.py`.** Plugins start after the GUI has opened,
  but `start()` should return quickly. Import numpy & co. inside the callback that needs
  them. The installed GUI ships numpy, pandas, xarray and netCDF4; anything else goes in
  `vendor/` (pure Python only).
- **Read results through `read_output`.** That way the plugin keeps working when it later
  runs in a separate process.
- **Texts are shown as you write them.** The GUI's language setting does not translate a
  plugin's texts.
- **A plugin can do anything Python can do on the user's PC.** The permissions limit what
  the GUI does for you; they are not a sandbox. The install dialog tells the user this.
  Never write to files outside PathOut, never send the user's data anywhere without
  saying so in `description`, and never touch the Accelerator login.

## 6. Trying it, and installing it

- **While you write it:** put the folder in the plugin folder (**Configure ▸ Plugins… ▸ Open
  plugin folder**, i.e. `%LOCALAPPDATA%\CWatM_GUI\plugins`), then **Reload plugins**, and
  tick it on. Errors and your `log` lines appear in the output box. More detail is in
  `%LOCALAPPDATA%\CWatM_GUI\gui.log`.
- **To hand it on:** zip the folder, so `station_tools/plugin.json` sits in the zip, or
  `plugin.json` sits at the top of the zip. Others install it with **Configure ▸ Plugins… ▸
  Install from file…**. The zip is checked before anything is unpacked: no paths
  outside the folder, no links, at most 5000 files and 200 MB. A new plugin is installed
  **turned off**. A zip with the id of an installed plugin replaces it (an update).
- The id of a plugin that comes with the GUI (`discharge_stations`, `explain_line`,
  `explain_result`, `map_animator`, `mascot_tips`) cannot be
  installed over.
