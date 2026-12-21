"""Explain the result - Claude describes a run's output in plain language.

**Plugins ▸ Explain the result ▸ Explain the results in PathOut**

1. reads the results in PathOut through ``read_output`` (page by page):
   - every ``discharge*.csv`` station table (OUT_TSS_* of ``discharge``) - per station the
     mean, P10/P50/P90, the lowest and highest day, the mean of every calendar month, the
     mean of every year, and a warning when the first steps look like a cold start;
   - one basin table, preferably ``WaterBalance_areasum_daily.csv``, else a
     ``WaterCycle_areasum_*`` (OUT_TSS_AreaSum_* = WaterBalance / WaterCycle) - the key
     water-balance terms per calendar month in mm (fluxes summed, storages averaged) and per
     year, and the water use when there is any;
   - the run's dates and ``[OPTIONS]`` switches from the settings;
2. sends **only that numeric summary** to Claude through Claude Code (``claude -p``, the
   user's own Claude login, the prompt on stdin, no tools, no MCP servers, an empty temp
   folder - as the *Explain that line* plugin does);
3. shows the answer rendered (``api.show_text(markdown=True)``) and saves it as
   ``result_explanation.md`` in PathOut.

Claude is told to name a cause only when the numbers show it (e.g. low flow in August
*and* the irrigation withdrawal peaking then), and to say so when a cause is a guess.

The helpers ``find_claude`` / ``ask_claude`` are copied from *Explain that line* on
purpose: a plugin is loaded by its path and cannot import another plugin. Everything
below ``# --- pure`` needs no ``api`` and is tested on its own.
"""

import calendar
import datetime
import fnmatch
import os
import shutil
# B404 accepted: the plugin's purpose is to start the claude CLI (argument list, no shell)
import subprocess  # nosec B404
import tempfile

from cwatm_plugin import PluginError

TITLE = "Explain the result"
PAGE = 1000                  # lines per read_output call (a WaterBalance line is ~2 kB)
MAX_STATIONS = 6             # discharge stations summarised
TIMEOUT = 300                # seconds to wait for Claude
OUT_NAME = "result_explanation.md"
MONTHS = [calendar.month_abbr[m] for m in range(1, 13)]

INSTRUCTIONS = """\
You are helping a user of the CWatM GUI (Community Water Model, IIASA) understand the
result of a model run. Below is a numeric summary of the run's output (computed from its
result files) and its settings. The user is not necessarily a hydrologist.

Describe the result in plain language: the seasonal pattern of discharge, wet and dry
years, the extremes, where the water goes (evapotranspiration, runoff, recharge, storage
change) and, when there is water use, how large it is and when. Explain WHY things happen
by linking them to the processes in the numbers - e.g. "discharge is lowest in August,
when evapotranspiration and the irrigation withdrawal both peak" or "the spring high flow
follows the snow melt in March". Only state a cause when the summary shows it; when it is
a plausible guess, say so. Mention anything that looks wrong or worth checking (a cold
start, a water balance that does not close, a missing output).

Answer in Markdown with these level-3 headings, in this order, leaving out a heading
that has nothing to say:
### In short
### Seasonal pattern
### Year to year
### Where the water goes
### Water use
### Worth checking
"In short" is 2-3 sentences. Under the others write short paragraphs or '-' bullets;
use the numbers (with units) to back what you say, **bold** for the key finding of each
part. No tables, no code blocks, no other headings. At most about 450 words.
"""

INSTALL_HINT = (
    "Claude Code was not found on this PC.\n\n"
    "This item asks Claude through Claude Code, with your own Claude login "
    "(a Pro subscription is enough).\n"
    "Install Claude Code (Anthropic's installer for Windows, or 'npm install -g "
    "@anthropic-ai/claude-code'), run 'claude' once in a terminal to log in, then try "
    "again."
)


def start(api):
    api.add_menu_item("explain", "Explain the results in PathOut", on_click=explain,
                      tooltip="Claude describes the discharge and the water balance of "
                              "the last run in plain language")


def stop():
    pass


# --------------------------------------------------------------------------- the action

def explain(api):
    try:
        summary, sources = collect(api)
    except PluginError as exc:
        api.show_message(f"The results could not be read: {exc.message or exc.code}",
                         title=TITLE, level="warning")
        return
    if not sources:
        api.show_message(
            "There are no results to explain in PathOut.\n\nThis needs at least one of\n"
            "    OUT_TSS_Daily = discharge          (a discharge*.csv)\n"
            "    OUT_TSS_AreaSum_Daily = WaterBalance   (or WaterCycle)\n"
            "in [OUTPUT], and a finished run.", title=TITLE)
        return
    claude = find_claude()
    if claude is None:
        api.show_message(INSTALL_HINT, title=TITLE, level="warning")
        return
    api.log(f"Explain the result: asking Claude about {', '.join(sources)} ...")
    ok, answer = ask_claude(claude, INSTRUCTIONS + "\n" + summary)
    if not ok:
        api.show_message(answer, title=TITLE, level="warning")
        return
    document = format_document(answer, summary, sources)
    try:
        api.show_text("the results", document, markdown=True)
    except PluginError:                       # a GUI without show_text: plain window
        api.show_message(document, title=TITLE)
    saved = _save(api, document)
    api.log("Explain the result: done" + (f" - saved as {saved}" if saved else ""))


def _save(api, document):
    try:
        state = api.get_state()
        folder = api.list_pathout(pattern=OUT_NAME)["folder"]
    except PluginError:
        return None
    if not os.path.isabs(folder):
        folder = os.path.join(state.get("working_dir") or "", folder)
    try:
        with open(os.path.join(folder, OUT_NAME), "w", encoding="utf-8") as fh:
            fh.write(document)
    except OSError:
        return None
    return OUT_NAME


def collect(api):
    """``(summary text, [file names used])`` of the results in PathOut."""
    parts, sources = [settings_part(api)], []
    files = [f for f in api.list_pathout(pattern="*.csv")["files"] if not f["folder"]]
    names = sorted(f["name"] for f in files)
    for name in [n for n in names if fnmatch.fnmatch(n.lower(), "discharge*.csv")][:3]:
        text = discharge_summary(read_lines(api, name), name)
        if text:
            parts.append(text)
            sources.append(name)
    basin = pick_basin_table(names)
    if basin:
        text = balance_summary(read_lines(api, basin), basin)
        if text:
            parts.append(text)
            sources.append(basin)
    return "\n\n".join(p for p in parts if p), sources


def settings_part(api):
    try:
        state = api.get_state()
        options = api.get_settings("OPTIONS")
    except PluginError:
        return ""
    on, off = parse_options(options)
    lines = ["SETTINGS",
             f"Title: {state.get('title') or '-'}",
             f"Run: {state.get('StepStart')} to {state.get('StepEnd')}"
             f" (spin-up until {state.get('SpinUp')})",
             f"MaskMap: {state.get('MaskMap')}   Gauges: {state.get('Gauges')}"]
    if on:
        lines.append("Options switched on: " + ", ".join(on))
    if off:
        lines.append("Options switched off: " + ", ".join(off))
    return "\n".join(lines)


def read_lines(api, name):
    lines, start = [], 0
    while True:
        part = api.read_output(name, max_rows=PAGE, start=start)
        lines += part["lines"]
        start += len(part["lines"])
        if not part["lines"] or start >= part["lines_total"]:
            return lines


# --------------------------------------------------------------------------- pure

def parse_options(text):
    """``([on], [off])`` option names of an ``[OPTIONS]`` section text."""
    on, off = [], []
    for raw in text.split("\n"):
        line = raw.split("#", 1)[0].strip()
        if "=" not in line or line.startswith("["):
            continue
        key, value = (s.strip() for s in line.split("=", 1))
        low = value.lower()
        if low in ("true", "1", "yes", "on"):
            on.append(key)
        elif low in ("false", "0", "no", "off"):
            off.append(key)
    return on, off


def parse_table(lines):
    """A CWatM csv table (a title line, ``xloc``, ``yloc``, ``Date,<columns>``, rows) as
    ``{"columns", "lon", "lat", "dates" (y, m, d), "rows" (lists of float/None)}``."""
    head, body = {}, None
    for n, line in enumerate(lines[:10]):
        cells = [c.strip() for c in line.split(",")]
        key = cells[0].lower()
        if key in ("xloc", "yloc"):
            head[key] = cells[1:]
        elif key == "date":
            head["columns"] = cells[1:]
            body = n + 1
            break
    if body is None:
        return None
    columns = head["columns"]
    while columns and not columns[-1]:
        columns = columns[:-1]
    dates, rows = [], []
    for line in lines[body:]:
        cells = [c.strip() for c in line.split(",")]
        date = _date(cells[0]) if cells and cells[0] else None
        if date is None:
            continue
        dates.append(date)
        rows.append([_float(cells[i + 1]) if i + 1 < len(cells) else None
                     for i in range(len(columns))])
    pad = [""] * len(columns)
    return {"columns": columns, "lon": (head.get("xloc") or pad) + pad,
            "lat": (head.get("yloc") or pad) + pad, "dates": dates, "rows": rows}


def _date(text):
    for sep in ("/", "-", "."):
        parts = text.split(sep)
        if len(parts) == 3 and all(p.strip().isdigit() for p in parts):
            a, b, c = (int(p) for p in parts)
            return (a, b, c) if a > 31 else (c, b, a)       # yyyy-mm-dd or dd/mm/yyyy
    return None


def _float(text):
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value else None


def _iso(date):
    return f"{date[0]:04d}-{date[1]:02d}-{date[2]:02d}"


def _num(value, digits=3):
    if value is None:
        return "-"
    a = abs(value)
    if a >= 1000:
        return f"{value:,.0f}"
    if a >= 10:
        return f"{value:.1f}"
    return f"{value:.{digits}g}"


def _quantile(sorted_values, q):
    if not sorted_values:
        return None
    k = (len(sorted_values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (k - lo)


def _mean(values):
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def _step_word(dates):
    if len(dates) < 2:
        return "step"
    days = (datetime.date(*dates[-1]) - datetime.date(*dates[0])).days / (len(dates) - 1)
    return "monthly" if days > 25 else "daily"


def discharge_summary(lines, name):
    table = parse_table(lines)
    if not table or not table["rows"]:
        return ""
    dates = table["dates"]
    out = [f"DISCHARGE ({name}, m3/s, {_step_word(dates)} values, "
           f"{_iso(dates[0])} to {_iso(dates[-1])}, {len(dates)} steps)"]
    for i, station in enumerate(table["columns"][:MAX_STATIONS]):
        series = [r[i] for r in table["rows"]]
        known = sorted(v for v in series if v is not None)
        if not known:
            continue
        lo = min(range(len(series)), key=lambda k: series[k] if series[k] is not None else 1e300)
        hi = max(range(len(series)), key=lambda k: series[k] if series[k] is not None else -1)
        mean = sum(known) / len(known)
        out.append(f"Station {station} (lon {table['lon'][i]} lat {table['lat'][i]}): "
                   f"mean {_num(mean)}, P10 {_num(_quantile(known, .1))}, "
                   f"P50 {_num(_quantile(known, .5))}, P90 {_num(_quantile(known, .9))}, "
                   f"lowest {_num(series[lo])} on {_iso(dates[lo])}, "
                   f"highest {_num(series[hi])} on {_iso(dates[hi])}")
        out.append("  mean by calendar month: " + "  ".join(
            f"{MONTHS[m - 1]} {_num(_mean([v for d, v in zip(dates, series) if d[1] == m]))}"
            for m in range(1, 13)))
        years = sorted({d[0] for d in dates})
        out.append("  mean by year: " + "  ".join(
            f"{y} {_num(_mean([v for d, v in zip(dates, series) if d[0] == y]))}"
            for y in years))
        head = [v for v in series[:max(3, len(series) // 50)] if v is not None]
        if head and mean > 0 and sum(head) / len(head) < 0.1 * mean:
            out.append(f"  note: the first {len(head)} steps average {_num(sum(head) / len(head))}"
                       f" - far below the mean (a cold start without initial conditions?)")
    if len(table["columns"]) > MAX_STATIONS:
        out.append(f"(+ {len(table['columns']) - MAX_STATIONS} more stations not listed)")
    return "\n".join(out)


# basin-table columns: (column name prefix, label, kind) - kind flux (m3 per step) or store
BALANCE_TERMS = [
    ("precipitation_sn", "precipitation", "flux"),
    ("Snow_areasum", "snowfall", "flux"),
    ("SnowMelt", "snow melt", "flux"),
    ("IceMelt", "glacier melt", "flux"),
    ("totalET", "evapotranspiration", "flux"),
    ("sum_actTransTotal", "transpiration", "flux"),
    ("runoff_areasum", "runoff (total)", "flux"),
    ("sum_directRunoff", "surface runoff", "flux"),
    ("sum_interflow", "interflow", "flux"),
    ("baseflow", "baseflow", "flux"),
    ("sum_gwRecharge_", "groundwater recharge", "flux"),
    ("act_irrWithdrawal", "irrigation withdrawal", "flux"),
    ("act_totalIrrConsumption", "irrigation consumption", "flux"),
    ("act_nonIrrWithdrawal", "domestic+industry+livestock withdrawal", "flux"),
    ("act_SurfaceWaterAbstract", "surface water abstraction", "flux"),
    ("act_bigLakeResAbst", "abstraction from lakes/reservoirs", "flux"),
    ("nonFossilGroundwaterAbs", "groundwater abstraction", "flux"),
    ("unmetDemand", "unmet demand (fossil groundwater)", "flux"),
    ("EvapWaterBodyM", "evaporation from lakes/reservoirs", "flux"),
    ("SnowCover", "snow storage", "store"),
    ("sum_soil", "soil moisture storage", "store"),
    ("storGroundwater", "groundwater storage", "store"),
    ("lakeResStorage", "lake/reservoir storage", "store"),
]


def pick_basin_table(names):
    """The basin table to summarise: a daily WaterBalance first, then any WaterBalance,
    then a daily WaterCycle, then any WaterCycle."""
    low = {n.lower(): n for n in names}
    for pattern in ("waterbalance_areasum_daily*.csv", "waterbalance_areasum*.csv",
                    "watercycle_areasum_daily*.csv", "watercycle_areasum*.csv"):
        hits = sorted(n for n in low if fnmatch.fnmatch(n, pattern))
        if hits:
            return low[hits[0]]
    return None


def balance_summary(lines, name):
    table = parse_table(lines)
    if not table or not table["rows"]:
        return ""
    cols = table["columns"]
    # an AreaSum table of several stations repeats its columns: keep the first station
    first_lon, first_lat = table["lon"][0], table["lat"][0]
    keep = [i for i in range(len(cols))
            if table["lon"][i] == first_lon and table["lat"][i] == first_lat]
    index = {}
    for i in keep:
        index.setdefault(cols[i], i)
    area_col = next((i for c, i in index.items() if c.lower().startswith("cellarea")), None)
    if area_col is None:
        return ""
    dates, rows = table["dates"], table["rows"]
    areas = sorted(r[area_col] for r in rows if r[area_col])
    if not areas:
        return ""
    area = areas[len(areas) // 2]
    word = _step_word(dates)
    if word == "monthly" and areas[0] != areas[-1]:           # an older csv: summed area
        area = rows[0][area_col] / calendar.monthrange(dates[0][0], dates[0][1])[1]
    years = sorted({d[0] for d in dates})
    full_years = [y for y in years if sum(1 for d in dates if d[0] == y) >=
                  (12 if word == "monthly" else 365)]
    out = [f"BASIN WATER BALANCE ({name}, the area above lon {first_lon} lat {first_lat}, "
           f"{area / 1e6:,.0f} km2, {word} rows {_iso(dates[0])} to {_iso(dates[-1])})",
           "Fluxes: mm per month (mean over the years) and mm per year; storages: mean mm.",
           "term | " + " ".join(MONTHS) + " | year"]
    zero = []
    for prefix, label, kind in BALANCE_TERMS:
        col = next((i for c, i in index.items() if c.startswith(prefix)), None)
        if col is None:
            continue
        values = [r[col] for r in rows]
        if all(not v for v in values):
            zero.append(label)
            continue
        mm = [None if v is None else v / area * 1000 for v in values]
        monthly = []
        for m in range(1, 13):
            if kind == "flux":           # total of each (year, month), then the mean
                per = {}
                for d, v in zip(dates, mm):
                    if d[1] == m and v is not None:
                        per[d[0]] = per.get(d[0], 0.0) + v
                monthly.append(_mean(list(per.values())))
            else:
                monthly.append(_mean([v for d, v in zip(dates, mm) if d[1] == m]))
        if kind == "flux":
            yearly = _mean([sum(v for d, v in zip(dates, mm) if d[0] == y and v is not None)
                            for y in full_years]) if full_years else None
        else:
            yearly = _mean(mm)
        out.append(f"{label} | " + " ".join(_num(v, 2) for v in monthly)
                   + f" | {_num(yearly, 3)}")
    if zero:
        out.append("Zero during the whole run: " + ", ".join(zero))
    dis = next((i for c, i in index.items() if c.lower().startswith("discharge")), None)
    if dis is not None:
        out.append("Discharge at that outlet, mean by calendar month (m3/s): " + "  ".join(
            f"{MONTHS[m - 1]} {_num(_mean([r[dis] for d, r in zip(dates, rows) if d[1] == m]))}"
            for m in range(1, 13)))
    out.append(per_year_line(dates, rows, index, area, full_years))
    return "\n".join(line for line in out if line)


def per_year_line(dates, rows, index, area, years):
    """Precipitation, evapotranspiration and runoff of every full year, mm."""
    cols = {label: next((i for c, i in index.items() if c.startswith(prefix)), None)
            for prefix, label in (("precipitation_sn", "P"), ("totalET", "ET"),
                                  ("runoff_areasum", "runoff"))}
    if not years or all(c is None for c in cols.values()):
        return ""
    parts = []
    for y in years:
        bits = []
        for label, col in cols.items():
            if col is None:
                continue
            total = sum(r[col] for d, r in zip(dates, rows) if d[0] == y and r[col] is not None)
            bits.append(f"{label} {total / area * 1000:.0f}")
        parts.append(f"{y}: " + ", ".join(bits))
    return "Per year (mm): " + "; ".join(parts)


def format_document(answer, summary, sources):
    return ("## What the results show\n\n"
            + f"*From {', '.join(sources)} in PathOut.*\n\n"
            + "---\n\n" + tidy(answer) + "\n")


def tidy(answer):
    out = []
    for row in answer.split("\n"):
        stripped = row.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            continue
        if stripped.startswith("#"):
            row = "### " + stripped.lstrip("#").strip()
        out.append(row)
    return "\n".join(out).strip()


# --------------------------------------------------------------------------- Claude Code
# (the same as in the "Explain that line" plugin - plugins cannot import each other)

def find_claude():
    found = shutil.which("claude")
    if found:
        return found
    home = os.path.expanduser("~")
    candidates = [os.path.join(home, ".local", "bin", "claude.exe"),
                  os.path.join(home, ".local", "bin", "claude"),
                  os.path.join(home, ".claude", "local", "claude")]
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(os.path.join(appdata, "npm", "claude.cmd"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def claude_command(claude):
    """Fixed flags only - the prompt goes on stdin."""
    return [claude, "-p", "--strict-mcp-config", "--no-session-persistence",
            "--output-format", "text", "--tools", ""]


def ask_claude(claude, prompt, timeout=TIMEOUT):
    try:
        with tempfile.TemporaryDirectory(prefix="cwatm_explain_") as folder:
            # B603 accepted: an argument list of fixed flags, the prompt on stdin
            result = subprocess.run(  # nosec B603
                claude_command(claude), input=prompt, capture_output=True,
                encoding="utf-8", errors="replace", timeout=timeout, cwd=folder,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return False, f"Claude did not answer within {timeout} s. Please try again."
    except OSError as exc:
        return False, f"Claude Code could not be started: {exc}"
    answer = (result.stdout or "").strip()
    if result.returncode != 0 or not answer:
        detail = (result.stderr or result.stdout or "").strip()[-600:]
        return False, ("Claude Code did not give an answer"
                       + (f" (exit code {result.returncode})" if result.returncode else "")
                       + ".\nIf you are not logged in, run 'claude' once in a terminal.\n\n"
                       + detail)
    return True, answer
