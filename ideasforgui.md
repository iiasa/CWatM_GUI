# Ideas for the CWatM GUI

Collected 18 Dec 2026. Three ideas, from simple to more work, plus a list of plugin ideas:

1. **Ask Claude**: replace the Gemini NotebookLM connection with Claude, answering only from the background PDFs
2. **CWatM MCP server**: connect the GUI with Claude (Claude Code / Claude desktop app)
3. **Plugins**: a plugin system like Zotero's add-ons
4. **Plugin ideas**: what plugins could do, grouped by task

What the current build (`CWatM_GUI.zip`, version 1.15) contains, as far as visible from the bundled libraries:

- the GUI is built with **PySide6 (Qt)** and packed with **PyInstaller** (`CWatM_GUI.exe` + `_internal/`)
- maps and plots: folium, plotly, matplotlib
- the "CWatM AI" uses **`notebooklm` + `playwright`**, i.e. it drives a browser and needs a Google login; this is why the login is not easy
- users log in and register through **supabase**; credentials are kept with **keyring**
- the model runs as `_internal/CWatM_model.exe` (the `cwatm` package is bundled)

The source code is not in this folder (only the built app), so the ideas below are not yet matched to the actual code.

---

## 1. "Ask Claude": explain a settings line from the background PDFs

**Goal:** put the cursor on a line in the settings editor (e.g. `irrigation_efficiency = 0.75`), click *Ask Claude* (or right-click → *Explain this line*), and get an answer that uses **only the background PDFs** (CWatM documentation, model papers), with the page it comes from.

**How:** the GUI calls the **Claude API** directly with the Python package `anthropic`. No MCP is needed here, because the GUI calls Claude (MCP is the other direction: Claude calls an app).

**Flow:**
1. The GUI collects:
   - the line under the cursor
   - its `[SECTION]`
   - a few lines around it
   - optionally the user's own question
2. It sends to Claude:
   - the background PDFs as document blocks
   - the instruction *"Answer only from these documents. If they do not say, answer that the documents do not cover it."*
3. The answer is shown in a side panel in the GUI.

**Features of the Claude API that fit:**
- **Citations:** each sentence of the answer comes with the exact passage and page number of the PDF it is taken from, e.g. *"CWatM GMD paper, p. 12"*. Answers can be checked, and text without a source is easy to spot.
- **Files API:** each PDF is uploaded once; after that every question just refers to it by its file id.
- **Prompt caching:** the PDFs stay cached between questions. Only the first question pays the full price for reading them; the following ones cost a small fraction.
- **Limits:** up to 600 PDF pages and 32 MB per request. If the background library is bigger, the GUI selects the relevant PDFs per section (e.g. irrigation papers for `[WATERDEMAND]`).

**Login and billing (the main difference to NotebookLM):**
- No Google login and no browser automation (playwright is no longer needed for the AI part).
- The API needs one credential:
  - on your own PC: sign in once with `ant auth login`, or use an API key (`ANTHROPIC_API_KEY`)
  - in the GUI: a key field in the settings, stored with keyring (already bundled)
- The API is **paid per use**; claude.ai subscriptions do not cover it (Max, Ultra and Team plans include some monthly API credits).
- If the GUI is shared, there are two options:
  - each user enters their own key
  - the questions go through one key that you pay for (e.g. a small server function; supabase is already used for login and has "functions" for this)
- **Rough cost:** with about 300 pages of PDFs, the first question costs well under $1 and the following questions a few cents each, using the default model. A smaller model (Haiku) costs a fraction of that.

**Sketch:**
```python
import anthropic
client = anthropic.Anthropic()          # uses ant auth login or ANTHROPIC_API_KEY

def explain_line(line, section, context, file_ids, question=None):
    docs = [{"type": "document", "source": {"type": "file", "file_id": fid},
             "citations": {"enabled": True}} for fid in file_ids]
    docs[-1]["cache_control"] = {"type": "ephemeral"}      # cache the PDFs
    ask = (f"Settings file section [{section}], line:\n{line}\n\nLines around it:\n{context}\n\n"
           f"{question or 'What does this setting do, and what values are sensible?'}")
    msg = client.messages.create(
        model="claude-opus-5-5", max_tokens=4000,
        system="You explain CWatM settings. Answer only from the attached documents. "
               "If the documents do not cover it, say so.",
        messages=[{"role": "user", "content": docs + [{"type": "text", "text": ask}]}])
    return msg   # text blocks with .citations (document title, page numbers)
```

---

## 2. CWatM MCP server: connect the GUI with Claude

**Goal:** from the Claude window (Claude Code or Claude desktop app), ask things like *"set the run to 2000–2010, switch on irrigation and start it"* or *"what does the line under my cursor do?"*, and Claude does it in the GUI.

**How:** the same pattern as Zotero (Zotero runs a local API on port 23119; an MCP server translates it into tools for Claude):

```
Claude  ⇄  CWatM MCP server (Python, started by Claude)  ⇄  local API in the GUI (e.g. http://localhost:8765)  ⇄  GUI / CWatM
```

Two variants:

- **Live link to the GUI:**
  - The GUI gets a small local HTTP server (with PySide6: a background thread, or `QTcpServer`; GUI changes must go through the Qt main thread via signals).
  - Claude sees and changes what is loaded in the GUI, starts runs and watches progress.
  - You see every change in the GUI.
- **Without the GUI:**
  - The MCP server works directly on the settings `.ini` files, starts the model and reads logs and NetCDF outputs.
  - It works when the GUI is closed, but the GUI only sees the changes after a reload.

**Possible tools:**
- `get_cursor_line`: the line and section under the cursor in the settings editor
- `get_settings`, `set_option(section, key, value)`
- `start_run`, `run_status`, `read_log`: runs go in the background, and Claude checks the status
- `list_outputs`, `get_output(variable, point or area, period)`: these return time series or summaries, not whole grids
- `plot_output`, which saves a PNG Claude can show
- the CWatM documentation as a resource, so Claude knows what each setting means

**Sketch** (official Python package `mcp`, FastMCP):
```python
from mcp.server.fastmcp import FastMCP
import requests
mcp = FastMCP("cwatm")
GUI = "http://localhost:8765"

@mcp.tool()
def get_cursor_line() -> str:
    """Line and section under the cursor in the CWatM GUI settings editor."""
    return requests.get(f"{GUI}/cursor").text

@mcp.tool()
def set_option(section: str, key: str, value: str) -> str:
    """Change a CWatM setting in the settings file loaded in the GUI."""
    return requests.post(f"{GUI}/settings", json={"section": section, "key": key, "value": value}).text

@mcp.tool()
def start_run() -> str:
    """Start the CWatM run that is loaded in the GUI."""
    return requests.post(f"{GUI}/run").text

mcp.run()
```
Register once: `claude mcp add cwatm -- python path\cwatm_mcp.py` (or in the Claude desktop app's connector settings).

**Compared to idea 1:**
- Costs nothing extra: it runs on the Claude subscription, with no API billing.
- But the answers appear in the Claude window, not in the GUI.
- Only users who have Claude Code or the Claude desktop app can use it.
- So: idea 1 for everyone using the GUI, idea 2 mainly for yourself.

**Simpler alternative:** if the goal is only to have Claude edit settings, run CWatM and look at results, a Claude skill plus a script (like `/calib`) is enough, without MCP.

---

## 3. Plugins (like Zotero add-ons)

**Goal:** let the GUI be extended without changing (and rebuilding) the GUI itself. Which plugins exist does not need to be decided now; only where plugins can plug in.

**How:**
1. **A plugin folder**, e.g. `%APPDATA%\CWatM\plugins\`, outside the installed program, so plugins survive updates. Each plugin is a `.py` file (or a folder) with a name, a version and the minimum GUI version it needs.
2. **At startup the GUI finds and loads them** (`importlib`). A plugin that fails is disabled with a message and cannot break the GUI.
3. **A small, stable plugin API** that the GUI gives to every plugin, for example:
   - add a menu entry, a toolbar button or a tab (Qt widget)
   - add an item to the right-click menu of the settings editor; the plugin receives the line and section under the cursor
   - read and change the loaded settings
   - events: `settings_loaded`, `run_started`, `run_finished`, `output_written`
   - start a run, read outputs, show a plot
4. **A Plugins dialog** to list, enable and disable plugins (like Zotero's add-ons window).

**Sketch:**
```python
# %APPDATA%\CWatM\plugins\ask_claude.py
NAME, VERSION, MIN_GUI = "Ask Claude", "0.1", "1.16"

def register(api):
    api.add_context_action("Explain this line", lambda line, section: explain(api, line, section))
    api.on("run_finished", lambda result: api.status(f"Run done: {result.outdir}"))
```
```python
# in the GUI
for f in sorted(plugin_dir.glob("*.py")):
    try:
        mod = load_module(f)                 # importlib.util.spec_from_file_location
        mod.register(plugin_api)             # the small interface, not the whole GUI
    except Exception as e:
        log(f"Plugin {f.name} disabled: {e}")
```

**Points for the design:**
- **Keep the plugin API small and versioned.** Plugins should use only the API and not the GUI's internals; then the GUI can be reworked without breaking them. This is the most important rule.
- **Prefer events over changing GUI code:** the GUI announces "run finished", and any plugin can react.
- **PyInstaller build:** plugins loaded from an outside folder can only `import` the libraries bundled in the build (numpy, pandas, xarray, matplotlib, plotly, requests, …). A plugin that needs something else, e.g. `anthropic`, needs that package added to the build, or must bring it along in its own folder.
- **Plugins are ordinary Python code with full access to the PC**, so install only plugins from people you trust (the same as with Zotero add-ons). A later option is to load only signed plugins.
- **Later, if wanted:** plugins as pip packages that register themselves through Python "entry points" (`pip install cwatm-plugin-x`). This only works for a pip-installed GUI, not for the `.exe` build.

**Possible plugins:**
- *Ask Claude* (idea 1) as the first plugin; it also tests whether the plugin API is right
- the MCP bridge (idea 2): starts the local API inside the GUI
- quick plots: discharge at a station, water balance, comparison with observed discharge
- a settings checker: missing input files, wrong dates or paths, before a run starts
- calibration status (like `/calib`) inside the GUI
- downloaders for input data (meteo forcing, parameter maps)
- run summary exported as a report (Word or PDF)

**Effort:** the work is mostly in the GUI. The loader, the plugin API, the hook points (menus, right-click menu, events) and the Plugins dialog are typically a few hundred lines. After that, each plugin is small.

### Plugins from other people: building, sharing and installing

Other people can write plugins without touching the GUI's code, and users add them without rebuilding or reinstalling the GUI.

**How others build plugins:**
- **Plugin template:** one example plugin plus a short guide ("Writing a CWatM plugin") that describes the plugin API: menus, right-click menu, events, reading settings and outputs.
- **No GUI source code needed:** a developer only needs the installed GUI and the template. They put their file into the plugin folder and restart the GUI to test it.
- **Clear error messages:** if a plugin fails, the GUI shows the error with the plugin's name, so the developer can fix it.

**How users install them, from simple to easy:**
1. **Copy:** put the plugin file or folder into `%APPDATA%\CWatM\plugins\` and restart the GUI.
2. **Install button:** *Install plugin…* in the Plugins dialog. You pick a `.zip`, or paste a link (e.g. a GitHub release); the GUI unpacks it into the plugin folder and loads it.
3. **Plugin catalog** (like Zotero or VS Code):
   - a list inside the GUI of available plugins with description, author and version, and an *Install* button for each
   - the GUI checks for updates and offers them
   - hosting is simple: one list (JSON) on a web page or in the existing supabase database, with the plugin zip files next to it

**Things to watch:**
- **Compatibility:** each plugin states the plugin API version it needs. After a GUI update, the GUI loads only plugins that fit and tells you about the others, so an outdated plugin cannot crash it.
- **Safety:** a plugin is Python code with full access to the PC. Options:
  - only plugins in your own catalog can be installed with one click, and you check them before adding them
  - plugins from anywhere else get a clear warning before they install
  - later: signed plugins, checked by the GUI before loading
- **Libraries (PyInstaller build):** a plugin can only use the libraries bundled in the GUI (numpy, pandas, xarray, matplotlib, plotly, requests, …).
  - A plugin that needs a small pure-Python package can bring it along in its own folder.
  - A plugin that needs a large compiled library (e.g. a new GIS package) only works once that library is in the GUI build.
  - So it is worth bundling a generous set of common libraries in the build.

### Security: what a plugin can and cannot do

*Added 21 Dec 2026.* A plugin as planned above is Python code loaded **into the GUI's own
process**. Python has no reliable way to lock code inside the same process, so such a plugin
can do everything the user can do on this PC, including with the user's Accelerator account.

**What a malicious or buggy in-process plugin could reach:**

| Target | Possible? | Why |
|---|---|---|
| The Accelerator login | Yes | The refresh token is in the Windows keyring (`accelerator_store.py`); a plugin can `import keyring`, read it and act *as the user* on Accelerator until logout or expiry. |
| The user's Accelerator data (projects, files, jobs) | Yes, through that token | Whatever the user can read, change or dispatch, the plugin can too - including `cwatm-points-ledger` for someone with access to it. |
| Other users' points / ledgers | No | The points service identifies the caller only by the token and lets each user touch only their own `ledger/<uid>/`. |
| Cheating one's own points | Within the rules | It could send made-up settings fingerprints; the service still enforces 20 points/day, one per setup, at least 30 timesteps - but cannot tell a real run from a fake one. |
| The GUI's code | Yes, at runtime | It can replace functions of the running GUI (monkey-patching), e.g. what Save writes or what RUN CWATM runs. |
| Files, settings, model outputs, other programs | Yes | Same rights as the Windows user: read, delete, upload, start programs. |
| The Claude control server | Yes | It can read the token in `control.json` and send commands like Claude does. |
| SQL injection | Not applicable | Neither the GUI nor the points service has an SQL database (one small file per event). A plugin does not need injection - it already runs real code, which is more. |

So the **server side is safe** from a plugin; the **user's own account and PC are not**.

**What helps, from weakest to strongest:**
1. **Rules and review (the Zotero / VS Code model):** one-click install only from our own
   reviewed catalog, a clear warning for anything else, later only **signed** plugins (checked
   against a key we hold). Prevents accidental installs, not a deliberately bad plugin.
2. **Permission manifest:** the plugin declares e.g. "network, read outputs" and the GUI shows
   it before installing. Informational only - not enforceable in-process.
3. **No secrets through the plugin API:** the API offers no token and no account object.
   Prevents accidental misuse; `import keyring` still works for deliberate theft.
4. **Out-of-process plugins (the real protection):** each plugin runs in its **own process**
   (with the bundled Python, like `CWatM_model.exe`) and talks to the GUI only through a narrow
   message channel - the same pattern as the Claude MCP bridge (`control_server.py`: a local
   pipe + a fixed list of allowed commands). It then cannot patch GUI code and can only do what
   the command list allows. It still runs as the Windows user (could read keyring/files
   directly); shutting that off needs Windows restricted processes (low integrity /
   AppContainer) - possible, much more work, and must be tested for what it really blocks.
5. **Limit a stolen token's damage (Accelerator side):** short-lived access tokens already
   exist; *Log out* drops the keyring entry; ask the Accelerator team whether a token can be
   limited to certain projects.

**Recommendation:**
- **Version 1:** in-process plugins **only from our own reviewed catalog**, a warning for
  anything else, the permission list for transparency, and the plain sentence *"A plugin has
  full access to your PC and your Accelerator login"* in the guide and the install dialog.
- **If outside authors are expected:** design the plugin API from the start as **messages**
  (as in the MCP bridge), so moving plugins into separate processes later changes no plugin.
- **Signed plugins** before the catalog is opened to the public.

### Plugins in the frozen exe (no Python on the user's PC)

*Added 21 Dec 2026.* The frozen GUI carries its own Python (`_internal\python312.dll`,
CPython 3.12, 64-bit) plus the bundled libraries, so plugins work without a Python of the
user's own. **Plugins are never `.exe` files.**

**Formats:**

| Format | Frozen exe | Use |
|---|---|---|
| `.py` file, or a folder with `__init__.py` | Yes - loaded by the bundled Python (`importlib` / `runpy`) | The default; same from source and frozen |
| `.zip` of such a folder | Yes - Python imports from a zip | Distribution, *Install plugin…* |
| Small pure-Python packages inside the plugin folder (`vendor/`) | Yes | A plugin's own extra library |
| Compiled extensions (`.pyd`) | Only if built for exactly CPython 3.12, 64-bit | Avoid - breaks with the next Python version |
| `.exe` | Only as a separate program | Not a plugin (no menus, no events); at most a later *Tools ▸ External tools* entry that starts a program with a settings file / output folder |

**Points for the build and the loader:**
- **Only bundled modules can be imported.** PyInstaller packs only what it found in the GUI's
  own code - this holds for third-party libraries *and* for Python's standard library (a plugin
  importing e.g. `sqlite3` or `smtplib` can work from source and fail in the exe). Fix: bundle
  a defined **standard-library set** in the spec (whole stdlib minus `tkinter`/`test`/`idlelib`,
  a few MB) and publish the "always available" list as part of the plugin API.
  `httpx` is **not** bundled; `requests` is.
- **Plugin folder outside the installation** (e.g. `%LOCALAPPDATA%\CWatM_GUI\plugins\`, next to
  the existing user data), so an update keeps the plugins; the uninstaller's `[Code]` section and
  the privacy notice must name it (existing rule for new user-data places).
- **Load after the window shows** (fast-startup rule); a plugin's heavy imports belong inside its
  functions.
- **A failing plugin** is disabled with its name and error - in the frozen exe also to `gui.log`
  (no console).
- **`optimize=1`** in the build: the embedded Python runs with `assert` switched off - the
  plugin guide must say `assert` is not usable for checks.
- **Version check** against `PLUGIN_API` and the minimum GUI version, not the Python version.

**The message API works frozen - it already exists there.** Claude Desktop starts
`CWatM_model.exe --mcp`: a separate process with the bundled Python, talking to the running GUI
only through a local pipe (`QLocalServer`, token, fixed command list - `control_server.py`,
`mcp_bridge.py`). A plugin host is the same mechanism:
1. **Start:** the GUI launches `CWatM_model.exe --plugin <plugin folder>` (a new mode next to
   `--mcp` and `--run-cwatm`), which runs the plugin's `.py` with the bundled Python (`runpy`).
2. **Channel:** a pipe like `control_server.py`; the plugin side needs only the standard library
   (like `mcp_bridge.py`).
3. **API:** `api.add_menu_item(...)`, `api.get_value(...)`, `api.on("run_finished", ...)` - each
   call one JSON message, checked by the GUI against its command list before anything happens.

Frozen-specific points:
- **The model exe has no Qt** (`CWatM_model.exe` excludes PySide6), so a plugin process cannot
  open its own windows: it *asks* the GUI to show things (add a menu item, show a table, open a
  csv in Timeseries). A plugin with its own window would need a third, Qt-enabled host exe - not
  in version 1.
- **The plugin process has the libraries of `CWatM_model.exe`** (numpy, pandas, netCDF4,
  rasterio, openpyxl, matplotlib, …) - a slightly different set from the GUI exe, so the
  published list must be that exe's set (plus the standard-library set above, added there too).
- **Start time:** each process starts its own Python (~1-2 s with numpy) - start plugins once
  after the window shows and keep them running, not one process per call.

**Why messages from the start:** the same plugin code can run **in-process** in version 1 (the
API object calls the GUI directly) and **out-of-process** later (the API object sends JSON). The
security upgrade then changes only the API object, never a plugin.

---

## 4. Plugin ideas

All of these fit the plugin hooks from idea 3: the right-click menu in the settings editor, menu and tab entries, and run events.

### Setting up a run
- **Settings checker:** before a run starts, check that every input file and folder exists, dates are within the meteo data, the map resolution matches the mask, and modules that depend on each other are switched on together. Shows a red/green list.
- **Settings diff:** compare two settings files, or the current one with a basin's default, and show only the lines that differ (e.g. why "Morava 1" and "Morava 2" behave differently).
- **Scenario builder:** make variants from one base file (e.g. irrigation efficiency 0.6/0.7/0.8, with/without reservoirs) and queue them as a batch.
- **Basin wizard:** pick an outlet on the map, cut the mask and inputs from the global 30min/5min data, and write a ready settings file.
- **Explain this line:** the Ask Claude idea (idea 1), answering from the PDFs.

### Running
- **Run queue:** run several settings files one after another, or in parallel up to the number of CPU cores, with progress and estimated finish time per run.
- **Run on the cluster:** send a run to the IIASA Slurm cluster and watch its status (like `/calib`, but for single runs).
- **Run notifications:** a desktop or phone message when a long run finishes or crashes, with the last lines of the log.
- **Restart helper:** continue a crashed run from the last saved initial conditions.

### Results
- **Hydrograph viewer:** simulated against observed discharge at any station, with KGE, NSE and bias shown directly.
- **Water balance check:** precipitation minus evaporation minus runoff minus change in storage per year. It flags a run whose balance doesn't close, which is often the first sign of a bug.
- **Map animator:** animate a NetCDF output (soil moisture, snow, water stress) over time and export it as GIF or MP4 for presentations.
- **Run comparison:** two runs side by side as maps and time series, plus a difference map (e.g. irrigation on/off).
- **Water demand dashboard:** irrigation, domestic and industrial demand and abstraction per year, with the share from groundwater.
- **Report export:** one click writes a Word or PDF run report with the settings summary, main figures and statistics.

### Calibration
- **Calibration monitor:** generations, best KGE per station, and parameter spread as the run goes.
- **Parameter sensitivity:** vary one parameter at a time and show how much the discharge changes.
- **Use calibrated parameters:** write the best calibration parameters into the settings file.

### Data
- **Input data downloader:** meteo forcing (ERA5, W5E5, CHELSA), GRDC discharge stations and land cover, already cut to the basin.
- **Climate scenario switcher:** swap historical forcing for a CMIP6 scenario and model with one choice.
- **Station finder:** GRDC stations inside the basin on the map, with upstream area matched to the model grid.

### Teaching and outreach
- **Guided tutorials:** step-by-step lessons inside the GUI ("your first run", "what irrigation does", "why reservoirs matter"), checked as the student goes.
- **What-if sliders:** move a slider (rain −20 %, irrigation efficiency +10 %) and see the result in simple charts, for students and stakeholders.
- **Explain the result:** Claude describes the output in plain language, e.g. "discharge drops in August because irrigation abstraction peaks".
- **Mascot tips:** the GUI's animals give context tips, e.g. "this run has no reservoirs switched on".

### Connecting to other tools
- **MCP bridge:** Claude Code or the Claude desktop app can drive the GUI (idea 2).
- **Export to Excel or CSV:** chosen outputs per station or region, for colleagues who don't use NetCDF.
- **Zotero link:** list the papers in the `citing_CWatM` collection that used the same module or region as the current run, as examples and for citing.
- **Version and reproducibility:** save the settings, the CWatM version and a hash of the inputs with each run, so any result can be rerun exactly.

### Suggested first set
1. **Settings checker:** saves the most failed runs.
2. **Hydrograph viewer with KGE:** used after almost every run.
3. **Run comparison:** the core of most studies.
4. **Explain this line:** the Claude idea.

These four also test all the plugin hooks: right-click menu, tabs, run events and reading outputs.

---

## Suggested order

1. **Plugin system** (idea 3), with a small API: a context menu in the settings editor, menus and events.
2. **Ask Claude** (idea 1) as the first plugin. It replaces the NotebookLM login, and playwright is no longer needed for the AI part.
3. **MCP bridge** (idea 2) as a second plugin, for use with Claude Code or the Claude desktop app.
