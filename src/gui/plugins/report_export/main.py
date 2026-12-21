"""Report export - a Word report of a CWatM run.

**Plugins ▸ Report export ▸ Write a Word report of the run** writes
``cwatm_report.docx`` into PathOut and opens it (``open_viewer("document")``):

1. **Settings summary** - settings file, title, run period, spin-up, MaskMap, Gauges,
   PathOut; the ``[OPTIONS]`` switched on and off; the main input maps (as written);
2. **Discharge** - from a ``discharge*.csv`` (OUT_TSS_* = discharge), per station (at
   most ``MAX_STATIONS``): the time series, the seasonal cycle (mean and P10-P90 of every
   calendar month), the flow duration curve, a statistics table; then the mean per year;
3. **Basin water balance** - from a WaterBalance / WaterCycle AreaSum table: precipitation,
   evapotranspiration and runoff per year, the mean month of the main terms, the mean
   annual terms in mm and as a share of precipitation, the mean storages;
4. **Mean discharge map** - the long-term mean of a ``discharge*.nc`` (OUT_MAP_* =
   discharge), with the gauges;
5. **Result files** - what is in PathOut.

A part without its result file is replaced by a line saying which output to add.
Everything is computed here, from the files in PathOut - nothing is sent anywhere.

The Word file is written with the standard library (a .docx is a zip of XML parts - no
python-docx). The figures are Plotly figures, built here as plain dicts and drawn to PNG by
the GUI's own plotly.js (``api.render_figure`` - no kaleido). The NetCDF is read under the
GUI's ``NETCDF_LOCK`` (HDF5 is not thread-safe).
A plugin cannot import another plugin, so the csv helpers are copied from
*Explain the result*. Everything below ``# --- pure`` needs no ``api`` and is tested.
"""

import calendar
import contextlib
import datetime
import fnmatch
import io
import os
import re
import struct
import zipfile
from xml.sax.saxutils import escape

from cwatm_plugin import PluginError

TITLE = "Report export"
OUT_NAME = "cwatm_report.docx"
PAGE = 1000                  # lines per read_output call
MAX_STATIONS = 4             # stations with figures and statistics
MAX_FILES = 80               # rows of the result-file table
READ_CHUNK = 64              # NetCDF time steps read at once
DPI = 220                    # of the figures' PNGs
FIG_WIDTH_CM = 16.5
MONTHS = [calendar.month_abbr[m] for m in range(1, 13)]

# (settings key, label) of the main input maps listed in the report
INPUT_KEYS = [
    ("PrecipitationMaps", "Precipitation"),
    ("TavgMaps", "Air temperature (mean)"),
    ("TminMaps", "Air temperature (min)"),
    ("TmaxMaps", "Air temperature (max)"),
    ("E0Maps", "Potential evaporation (open water)"),
    ("ETMaps", "Potential evapotranspiration"),
    ("Ldd", "River network (Ldd)"),
    ("CellArea", "Cell area"),
    ("PathRoot", "Root folder of the input data"),
]

# colours of the figures (the report is a document, not GUI chrome)
BLUE, LIGHT_BLUE, ORANGE, GREEN, GREY = "#1f5fa8", "#a9c4e8", "#e07b39", "#4c9a55", "#7f7f7f"


def start(api):
    api.add_menu_item("write", "Write a Word report of the run", on_click=write_report,
                      tooltip="A .docx in PathOut with the settings summary, the main "
                              "figures and the statistics of the results")


def stop():
    pass


# --------------------------------------------------------------------------- the action

def write_report(api):
    try:
        state = api.get_state()
    except PluginError as exc:
        api.show_message(f"The GUI could not be read: {exc.message or exc.code}",
                         title=TITLE, level="warning")
        return
    if not state.get("settings_file"):
        api.show_message("Load a settings file first - the report describes its run.",
                         title=TITLE)
        return
    if (state.get("run") or {}).get("running"):
        api.show_message("CWatM is running. Write the report when the run has finished - "
                         "the result files are not complete yet.", title=TITLE)
        return
    try:
        listing = api.list_pathout()
    except PluginError as exc:
        api.show_message(f"PathOut could not be read: {exc.message or exc.code}\n\n"
                         "Run CWatM first (Tools ▸ Create PathOut Folder creates it).",
                         title=TITLE, level="warning")
        return
    folder = listing["folder"]
    if not os.path.isabs(folder):
        folder = os.path.join(state.get("working_dir") or "", folder)
    explanation = explain_first(api)
    api.log("Report export: reading the settings and the results ...")
    try:
        report = collect(api, state, folder, listing["files"])
        report["explanation"] = explanation
        api.log("Report export: drawing the figures and writing the report ...")
        data = build_docx(report, figure_drawer(api))
    except PluginError as exc:
        api.show_message(f"The results could not be read: {exc.message or exc.code}",
                         title=TITLE, level="warning")
        return
    except Exception as exc:        # a reading/drawing problem is the user's message
        api.show_message(f"The report could not be written:\n{exc}", title=TITLE,
                         level="warning")
        return
    try:
        name = save_docx(folder, data)
    except OSError as exc:
        api.show_message(f"The report could not be saved in {folder}:\n{exc}",
                         title=TITLE, level="warning")
        return
    api.log(f"Report export: {name} written in PathOut")
    try:
        api.open_viewer("document", name)
    except PluginError:
        api.show_message(f"The report was saved as\n{os.path.join(folder, name)}",
                         title=TITLE)


EXPLAIN_ID = "explain_result"


def explain_first(api):
    """When the plugin *Explain the result* is turned on: its explanation of the results
    (Claude through Claude Code) for the top of the report - ``{"text", "sources"}``, or
    ``{"error"}`` when it could not be had, or None when that plugin is off / there is
    nothing to explain. Its code is loaded from its folder next to this one (a plugin
    cannot import another), and runs with this plugin's api - the same permissions."""
    try:
        if not api.plugin_running(EXPLAIN_ID).get("running"):
            return None
    except PluginError:                 # a GUI without plugin_running: leave it out
        return None
    try:
        module = _load_sibling(EXPLAIN_ID)
    except Exception as exc:            # its code is missing or broken: say so, go on
        return {"error": f"the plugin Explain the result could not be loaded ({exc})"}
    try:
        summary, sources = module.collect(api)
    except PluginError as exc:
        return {"error": f"the results could not be read ({exc.message or exc.code})"}
    if not sources:
        return None
    claude = module.find_claude()
    if claude is None:
        return {"error": "Claude Code was not found on this PC"}
    api.log("Report export: asking Claude to explain the results (Explain the result) - "
            "this can take a minute ...")
    ok, answer = module.ask_claude(claude, module.INSTRUCTIONS + "\n" + summary)
    if not ok:
        return {"error": answer.strip().split("\n")[0]}
    return {"text": module.tidy(answer), "sources": sources}


def _load_sibling(plugin_id):
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(os.path.dirname(here), plugin_id, "main.py")
    spec = importlib.util.spec_from_file_location(f"cwatm_report_uses_{plugin_id}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"no {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def figure_drawer(api):
    """``draw(figure dict) -> PNG bytes`` through the GUI's plotly.js."""
    def draw(figure):
        layout = figure.get("layout") or {}
        try:
            return api.render_figure(figure, width=layout.get("width", FIG_W),
                                     height=layout.get("height", 320), dpi=DPI)
        except PluginError as exc:
            raise RuntimeError(f"a figure could not be drawn: {exc.message or exc.code}") \
                from None
    return draw


def save_docx(folder, data):
    """Write the report; when cwatm_report.docx is open in Word (locked), the next free
    ``cwatm_report_<n>.docx``. Returns the file name."""
    stem, ext = os.path.splitext(OUT_NAME)
    last = None
    for n in range(1, 50):
        name = OUT_NAME if n == 1 else f"{stem}_{n}{ext}"
        try:
            with open(os.path.join(folder, name), "wb") as fh:
                fh.write(data)
            return name
        except PermissionError as exc:          # open in Word: try the next name
            last = exc
    raise last or OSError("no file name free")


def collect(api, state, folder, files):
    """Everything the report shows, as plain data."""
    report = {"state": state, "created": datetime.datetime.now(),
              "files": [f for f in files if not f["folder"]], "notes": []}
    try:
        report["options"] = parse_options(api.get_settings("OPTIONS"))
    except PluginError:
        report["options"] = ([], [])
    report["inputs"] = input_values(api)
    names = sorted(f["name"] for f in report["files"])

    csv = pick_discharge_table(names)
    report["discharge"] = None
    if csv:
        table = parse_table(read_lines(api, csv))
        if table and table["rows"]:
            report["discharge"] = discharge_part(table, csv)

    basin = pick_basin_table(names)
    report["balance"] = None
    if basin:
        report["balance"] = balance_part(parse_table(read_lines(api, basin)), basin)

    nc = pick_discharge_map(names)
    report["map"] = None
    if nc:
        try:
            report["map"] = read_mean_map(os.path.join(folder, nc), _netcdf_lock())
            report["map"]["file"] = nc
        except Exception as exc:     # an unreadable map leaves out this part only
            report["notes"].append(f"The map of {nc} could not be read: {exc}")
    return report


def input_values(api):
    rows = []
    for key, label in INPUT_KEYS:
        try:
            found = api.get_value(key)
        except PluginError:
            continue
        if isinstance(found, list):
            found = found[-1] if found else {}
        value = (found or {}).get("value")
        if value:
            rows.append((label, key, value))
    return rows


def read_lines(api, name):
    lines, start = [], 0
    while True:
        part = api.read_output(name, max_rows=PAGE, start=start)
        lines += part["lines"]
        start += len(part["lines"])
        if not part["lines"] or start >= part["lines_total"]:
            return lines


def _netcdf_lock():
    """The GUI's NetCDF lock when the plugin runs inside the GUI, else a no-op."""
    try:
        from src.gui.utils.netcdf_lock import NETCDF_LOCK
        return NETCDF_LOCK
    except ImportError:
        return contextlib.nullcontext()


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


def pick_discharge_table(names):
    """A discharge*.csv - daily first."""
    hits = [n for n in names if fnmatch.fnmatch(n.lower(), "discharge*.csv")]
    daily = [n for n in hits if "daily" in n.lower()]
    return (daily or hits or [None])[0]


def pick_discharge_map(names):
    hits = [n for n in names if fnmatch.fnmatch(n.lower(), "discharge*.nc")]
    for word in ("totalavg", "annualavg", "monthavg", "daily"):   # the smallest first
        found = [n for n in hits if word in n.lower()]
        if found:
            return found[0]
    return (hits or [None])[0]


def pick_basin_table(names):
    """A daily WaterBalance first, then any WaterBalance, a daily WaterCycle, any."""
    low = {n.lower(): n for n in names}
    for pattern in ("waterbalance_areasum_daily*.csv", "waterbalance_areasum*.csv",
                    "watercycle_areasum_daily*.csv", "watercycle_areasum*.csv"):
        hits = sorted(n for n in low if fnmatch.fnmatch(n, pattern))
        if hits:
            return low[hits[0]]
    return None


def parse_table(lines):
    """A CWatM csv table (a title line, ``xloc``, ``yloc``, ``Date,<columns>``, rows) as
    ``{"columns", "lon", "lat", "dates" (datetime.date), "rows" (lists of float/None)}``."""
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
            y, m, d = (a, b, c) if a > 31 else (c, b, a)       # yyyy-mm-dd or dd/mm/yyyy
            try:
                return datetime.date(y, m, d)
            except ValueError:
                return None
    return None


def _float(text):
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value else None


def _num(value, digits=3):
    if value is None:
        return "-"
    a = abs(value)
    if a >= 1000:
        return f"{value:,.0f}"
    if a >= 10:
        return f"{value:.1f}"
    if a == 0:
        return "0"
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


def step_word(dates):
    if len(dates) < 2:
        return "single"
    days = (dates[-1] - dates[0]).days / (len(dates) - 1)
    if days > 300:
        return "annual"
    return "monthly" if days > 25 else "daily"


def _steps_per_year(word):
    return {"daily": 365, "monthly": 12, "annual": 1}.get(word, 1)


def station_stats(dates, values):
    """The statistics, seasonal cycle, duration curve and annual means of one series."""
    pairs = [(d, v) for d, v in zip(dates, values) if v is not None]
    if not pairs:
        return None
    known = sorted(v for _d, v in pairs)
    mean = sum(known) / len(known)
    var = sum((v - mean) ** 2 for v in known) / len(known)
    low = min(pairs, key=lambda p: p[1])
    high = max(pairs, key=lambda p: p[1])
    word = step_word(dates)
    regime = []
    for m in range(1, 13):
        month = sorted(v for d, v in pairs if d.month == m)
        regime.append((_mean(month), _quantile(month, .1), _quantile(month, .9)))
    per_year = {}
    for d, v in pairs:
        per_year.setdefault(d.year, []).append(v)
    need = _steps_per_year(word)
    annual = [(y, sum(vs) / len(vs), len(vs) >= need) for y, vs in sorted(per_year.items())]
    n = len(known)
    duration = [((i + 1) / (n + 1) * 100, v) for i, v in enumerate(reversed(known))]
    head = [v for v in values[:max(3, len(values) // 50)] if v is not None]
    cold = bool(head) and mean > 0 and sum(head) / len(head) < 0.1 * mean
    return {
        "n": n, "step": word, "mean": mean, "median": _quantile(known, .5),
        "min": low[1], "min_date": low[0], "max": high[1], "max_date": high[0],
        "p10": _quantile(known, .1), "p90": _quantile(known, .9),
        "q95": _quantile(known, .05), "q5": _quantile(known, .95),
        "cv": (var ** 0.5 / mean) if mean else None,
        "regime": regime, "annual": annual, "duration": duration, "cold_start": cold,
    }


def discharge_part(table, name):
    stations = []
    for i, column in enumerate(table["columns"][:MAX_STATIONS]):
        series = [r[i] for r in table["rows"]]
        stats = station_stats(table["dates"], series)
        if stats:
            stations.append({"name": column, "lon": table["lon"][i], "lat": table["lat"][i],
                             "values": series, "stats": stats})
    points = []                     # every station of the table, for the map
    for column, lon, lat in zip(table["columns"], table["lon"], table["lat"]):
        x, y = _float(lon or ""), _float(lat or "")
        if x is not None and y is not None:
            points.append((column, x, y))
    return {"file": name, "dates": table["dates"], "stations": stations, "points": points,
            "step": step_word(table["dates"]),
            "more": max(0, len(table["columns"]) - MAX_STATIONS)}


# basin-table columns: (column name prefix, label, kind) - flux (m3 per step) or store
BALANCE_TERMS = [
    ("precipitation_sn", "Precipitation", "flux"),
    ("Snow_areasum", "Snowfall", "flux"),
    ("SnowMelt", "Snow melt", "flux"),
    ("IceMelt", "Glacier melt", "flux"),
    ("totalET", "Evapotranspiration", "flux"),
    ("sum_actTransTotal", "Transpiration", "flux"),
    ("runoff_areasum", "Runoff (total)", "flux"),
    ("sum_directRunoff", "Surface runoff", "flux"),
    ("sum_interflow", "Interflow", "flux"),
    ("baseflow", "Baseflow", "flux"),
    ("sum_gwRecharge_", "Groundwater recharge", "flux"),
    ("act_irrWithdrawal", "Irrigation withdrawal", "flux"),
    ("act_totalIrrConsumption", "Irrigation consumption", "flux"),
    ("act_nonIrrWithdrawal", "Domestic, industry, livestock withdrawal", "flux"),
    ("nonFossilGroundwaterAbs", "Groundwater abstraction", "flux"),
    ("unmetDemand", "Unmet demand (fossil groundwater)", "flux"),
    ("EvapWaterBodyM", "Evaporation from lakes/reservoirs", "flux"),
    ("SnowCover", "Snow storage", "store"),
    ("sum_soil", "Soil moisture storage", "store"),
    ("storGroundwater", "Groundwater storage", "store"),
    ("lakeResStorage", "Lake/reservoir storage", "store"),
]


def balance_part(table, name):
    """The basin terms in mm: per calendar month (mean over the years), per full year,
    the mean year. None when the table has no usable cell area."""
    if not table or not table["rows"]:
        return None
    cols = table["columns"]
    # an AreaSum table of several stations repeats its columns: keep the first station
    first_lon, first_lat = table["lon"][0], table["lat"][0]
    index = {}
    for i in range(len(cols)):
        if table["lon"][i] == first_lon and table["lat"][i] == first_lat:
            index.setdefault(cols[i], i)
    area_col = next((i for c, i in index.items() if c.lower().startswith("cellarea")), None)
    if area_col is None:
        return None
    dates, rows = table["dates"], table["rows"]
    areas = sorted(r[area_col] for r in rows if r[area_col])
    if not areas:
        return None
    area = areas[len(areas) // 2]
    word = step_word(dates)
    if word == "monthly" and areas[0] != areas[-1]:           # an older csv: summed area
        area = rows[0][area_col] / calendar.monthrange(dates[0].year, dates[0].month)[1]
    need = _steps_per_year(word)
    full_years = sorted(y for y in {d.year for d in dates}
                        if sum(1 for d in dates if d.year == y) >= need)
    terms, zero = [], []
    for prefix, label, kind in BALANCE_TERMS:
        col = next((i for c, i in index.items() if c.startswith(prefix)), None)
        if col is None:
            continue
        values = [r[col] for r in rows]
        if all(not v for v in values):
            zero.append(label)
            continue
        mm = [None if v is None else v / area * 1000 for v in values]
        monthly, per_year = [], {}
        for m in range(1, 13):
            if kind == "flux":           # the total of each (year, month), then the mean
                per = {}
                for d, v in zip(dates, mm):
                    if d.month == m and v is not None:
                        per[d.year] = per.get(d.year, 0.0) + v
                monthly.append(_mean(list(per.values())))
            else:
                monthly.append(_mean([v for d, v in zip(dates, mm) if d.month == m]))
        for y in full_years:
            part = [v for d, v in zip(dates, mm) if d.year == y and v is not None]
            per_year[y] = sum(part) if kind == "flux" else _mean(part)
        yearly = _mean(list(per_year.values())) if per_year else (
            None if kind == "flux" else _mean(mm))
        terms.append({"label": label, "kind": kind, "monthly": monthly,
                      "per_year": per_year, "year": yearly})
    return {"file": name, "area_km2": area / 1e6, "lon": first_lon, "lat": first_lat,
            "step": word, "start": dates[0], "end": dates[-1], "full_years": full_years,
            "terms": terms, "zero": zero}


def term(balance, label):
    return next((t for t in balance["terms"] if t["label"] == label), None)


def parse_gauges(text):
    """The (x, y) pairs of a Gauges value ("17.25 48.60 18.1 49.2")."""
    numbers = []
    for token in re.split(r"[\s,;]+", text or ""):
        try:
            numbers.append(float(token))
        except ValueError:
            return []
    return [(numbers[i], numbers[i + 1]) for i in range(0, len(numbers) - 1, 2)]


def map_points(report):
    """(label, x, y) to mark on the map: the stations of the discharge table (where the
    run really put them), else the settings' Gauges as G1, G2, ..."""
    part = report.get("discharge")
    if part and part.get("points"):
        return part["points"]
    return [(f"G{k + 1}", x, y)
            for k, (x, y) in enumerate(parse_gauges(report["state"].get("Gauges")))]


def points_inside(points, xr, yr, pad=1e-9):
    return [p for p in points
            if xr[0] - pad <= p[1] <= xr[1] + pad and yr[0] - pad <= p[2] <= yr[1] + pad]


def _cell(grid):
    x = grid["x"]
    return float(abs(x[1] - x[0])) if len(x) > 1 else 0.0


def _short(value):
    """A number for the narrow monthly table: no wrapping tiny values."""
    if value is not None and 0 < abs(value) < 0.01:
        return "<0.01" if value > 0 else ">-0.01"
    return _num(value, 2)


def fmt_date(value):
    return value.strftime("%d %b %Y") if isinstance(value, datetime.date) else str(value)


def fmt_size(size):
    for unit in ("B", "kB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return str(size)


def run_days(state):
    a, b = _date(str(state.get("StepStart") or "")), _date(str(state.get("StepEnd") or ""))
    return (b - a).days + 1 if a and b and b >= a else None


# --------------------------------------------------------------------------- the NetCDF

def read_mean_map(nc_path, lock):
    """The long-term mean of the discharge map (read in time chunks under ``lock``)."""
    import netCDF4
    import numpy as np
    with lock:
        ds = netCDF4.Dataset(nc_path)
        try:
            var = ds.variables.get("discharge")
            if var is None or len(var.dimensions) not in (2, 3):
                var = next((v for v in ds.variables.values() if len(v.dimensions) == 3),
                           None)
            if var is None:
                raise ValueError("no map variable in the file")
            ynames = var.dimensions[-2:]
            y = np.asarray(ds.variables[ynames[0]][:], dtype=float)
            x = np.asarray(ds.variables[ynames[1]][:], dtype=float)
            var.set_auto_mask(False)
            fill = getattr(var, "_FillValue", None)
            if len(var.dimensions) == 2:
                mean, steps = _clean(np.asarray(var[:], dtype=np.float64), fill), 1
            else:
                steps = var.shape[0]
                total = np.zeros(var.shape[1:], dtype=np.float64)
                count = np.zeros(var.shape[1:], dtype=np.int64)
                for t0 in range(0, steps, READ_CHUNK):
                    block = _clean(np.asarray(var[t0:t0 + READ_CHUNK], dtype=np.float64),
                                   fill)
                    ok = np.isfinite(block)
                    total += np.where(ok, block, 0.0).sum(axis=0)
                    count += ok.sum(axis=0)
                with np.errstate(invalid="ignore", divide="ignore"):
                    mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
            unit = getattr(var, "units", "") or "m3/s"
        finally:
            ds.close()
    latlon = ynames[1].lower().startswith("lon") or ynames[0].lower().startswith("lat")
    return {"mean": mean, "x": x, "y": y, "steps": steps, "unit": unit, "latlon": latlon}


def _clean(block, fill):
    import numpy as np
    if fill is not None:
        block[block == float(fill)] = np.nan
    block[np.abs(block) > 1e15] = np.nan               # CWatM's 1e20 / netCDF's fill
    return block


# --------------------------------------------------------------------------- figures
# Plain Plotly figure dicts (JSON-able): the GUI draws them with its own plotly.js
# (api.render_figure) - the plugin needs neither plotly nor kaleido.

FIG_W = 820                  # CSS pixels of a figure; placed FIG_WIDTH_CM wide in Word


def _axis(**extra):
    axis = {"showgrid": True, "gridcolor": "#e6e6e6", "zeroline": False,
            "linecolor": "#9a9a9a", "showline": True, "ticks": "outside",
            "tickcolor": "#9a9a9a", "ticklen": 4, "automargin": True}
    axis.update(extra)
    return axis


def _layout(height, **extra):
    layout = {"width": FIG_W, "height": height, "paper_bgcolor": "white",
              "plot_bgcolor": "white",
              "font": {"family": "Calibri, Carlito, Arial, sans-serif", "size": 13,
                       "color": "#333333"},
              "margin": {"l": 70, "r": 20, "t": 40, "b": 50},
              "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                         "font": {"size": 12}},
              "xaxis": _axis(), "yaxis": _axis()}
    layout.update(extra)
    return layout


def fig_series(dates, station):
    xs = [d.isoformat() for d, v in zip(dates, station["values"]) if v is not None]
    ys = [v for v in station["values"] if v is not None]
    mean = station["stats"]["mean"]
    data = [
        {"type": "scatter", "x": xs, "y": ys, "mode": "lines", "name": "discharge",
         "line": {"color": BLUE, "width": 1}, "fill": "tozeroy",
         "fillcolor": "rgba(169,196,232,0.45)"},
        {"type": "scatter", "x": [xs[0], xs[-1]], "y": [mean, mean], "mode": "lines",
         "name": f"mean {_num(mean)} m³/s",
         "line": {"color": ORANGE, "width": 1.5, "dash": "dash"}},
    ]
    return {"data": data, "layout": _layout(
        300, yaxis=_axis(title={"text": "Discharge (m³/s)"}, rangemode="tozero"))}


def fig_regime_duration(station):
    regime = station["stats"]["regime"]
    months = MONTHS
    lo = [r[1] if r[1] is not None else 0 for r in regime]
    hi = [r[2] if r[2] is not None else 0 for r in regime]
    duration = station["stats"]["duration"]
    if len(duration) > 2000:              # the curve's shape needs no more points
        step = len(duration) / 2000
        duration = [duration[int(i * step)] for i in range(2000)] + [duration[-1]]
    positive = bool(duration) and min(v for _p, v in duration) > 0
    data = [
        {"type": "scatter", "x": months, "y": hi, "mode": "lines", "showlegend": False,
         "line": {"width": 0}, "hoverinfo": "skip"},
        {"type": "scatter", "x": months, "y": lo, "mode": "lines", "name": "P10 - P90",
         "fill": "tonexty", "fillcolor": "rgba(169,196,232,0.6)", "line": {"width": 0}},
        {"type": "scatter", "x": months, "y": [r[0] for r in regime],
         "mode": "lines+markers", "name": "mean", "line": {"color": BLUE, "width": 2},
         "marker": {"size": 5}},
        {"type": "scatter", "x": [p for p, _v in duration], "y": [v for _p, v in duration],
         "mode": "lines", "name": "flow duration", "showlegend": False,
         "line": {"color": BLUE, "width": 2}, "xaxis": "x2", "yaxis": "y2"},
    ]
    layout = _layout(
        310, margin={"l": 70, "r": 20, "t": 60, "b": 55},
        xaxis=_axis(domain=[0, 0.44]),
        yaxis=_axis(title={"text": "Discharge (m³/s)"}, rangemode="tozero"),
        xaxis2=_axis(domain=[0.56, 1], anchor="y2", range=[0, 100],
                     title={"text": "Time the discharge is exceeded (%)"}),
        yaxis2=_axis(anchor="x2", type="log" if positive else "linear"),
        annotations=[
            {"text": "<b>Seasonal cycle</b>", "x": 0.22, "y": 1.0, "xref": "paper",
             "yref": "paper", "xanchor": "center", "yanchor": "bottom", "showarrow": False,
             "yshift": 26},
            {"text": "<b>Flow duration curve</b>", "x": 0.78, "y": 1.0, "xref": "paper",
             "yref": "paper", "xanchor": "center", "yanchor": "bottom", "showarrow": False,
             "yshift": 26}])
    return {"data": data, "layout": layout}


def fig_balance_years(balance):
    years = [str(y) for y in balance["full_years"]]
    data = []
    for label, colour in (("Precipitation", BLUE), ("Evapotranspiration", GREEN),
                          ("Runoff (total)", ORANGE)):
        found = term(balance, label)
        if found:
            data.append({"type": "bar", "name": label, "x": years,
                         "y": [found["per_year"].get(int(y), 0) for y in years],
                         "marker": {"color": colour}})
    return {"data": data, "layout": _layout(
        320, barmode="group", bargap=0.25,
        xaxis=_axis(type="category", showgrid=False),
        yaxis=_axis(title={"text": "mm per year"}))}


def fig_balance_months(balance):
    data = []
    for label, colour, dash in (("Precipitation", BLUE, "solid"),
                                ("Evapotranspiration", GREEN, "solid"),
                                ("Runoff (total)", ORANGE, "solid"),
                                ("Groundwater recharge", GREY, "dash"),
                                ("Snow melt", LIGHT_BLUE, "dot"),
                                ("Irrigation withdrawal", "#b04a8c", "dashdot")):
        found = term(balance, label)
        if found:
            data.append({"type": "scatter", "mode": "lines+markers", "name": label,
                         "x": MONTHS, "y": [v or 0 for v in found["monthly"]],
                         "line": {"color": colour, "width": 2, "dash": dash},
                         "marker": {"size": 5}})
    return {"data": data, "layout": _layout(
        320, yaxis=_axis(title={"text": "mm per month"}, rangemode="tozero"))}


MAP_CELLS = 360              # the map is reduced to at most this many cells per side


def fig_map(grid, gauges):
    """The mean discharge on a log colour scale; big grids reduced by a block maximum
    (a river stays visible), so the figure stays small."""
    import math
    import numpy as np
    mean = np.array(grid["mean"], dtype=float)
    mean[~(mean > 0)] = np.nan
    if not np.isfinite(mean).any():
        raise ValueError("the map holds no discharge above 0")
    x, y = np.asarray(grid["x"], dtype=float), np.asarray(grid["y"], dtype=float)
    block = max(1, math.ceil(max(mean.shape) / MAP_CELLS))
    if block > 1:
        ny, nx = (s // block * block for s in mean.shape)
        mean = mean[:ny, :nx].reshape(ny // block, block, nx // block, block)
        with np.errstate(all="ignore"):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)   # all-NaN blocks
                mean = np.nanmax(np.nanmax(mean, axis=3), axis=1)
        x = x[:nx].reshape(-1, block).mean(axis=1)
        y = y[:ny].reshape(-1, block).mean(axis=1)
    top = float(np.nanmax(mean))
    low = max(float(np.nanmin(mean)), top * 1e-4)
    z = np.log10(np.clip(mean, low, None))
    zlist = [[None if not np.isfinite(v) else round(float(v), 3) for v in row]
             for row in z]
    lo_exp, hi_exp = math.floor(math.log10(low)), math.ceil(math.log10(top))
    ticks = list(range(lo_exp, hi_exp + 1))
    xr = [float(x.min()), float(x.max())]
    yr = [float(y.min()), float(y.max())]
    ratio = 1.0
    if grid["latlon"]:
        ratio = 1 / max(0.2, math.cos(math.radians(sum(yr) / 2)))
    plot_w = FIG_W - 70 - 110
    height = int(min(900, max(300, plot_w * (yr[1] - yr[0] or 1) * ratio
                              / (xr[1] - xr[0] or 1) + 70)))
    data = [{"type": "heatmap", "x": [round(float(v), 5) for v in x],
             "y": [round(float(v), 5) for v in y], "z": zlist,
             "colorscale": [[0, "#ffffd9"], [0.25, "#c7e9b4"], [0.5, "#41b6c4"],
                            [0.75, "#225ea8"], [1, "#081d58"]],
             "zmin": math.log10(low), "zmax": math.log10(top),
             "colorbar": {"title": {"text": f"Mean discharge ({grid['unit']})",
                                    "side": "right"},
                          "tickvals": ticks, "ticktext": [f"{10.0 ** t:g}" for t in ticks],
                          "thickness": 14, "len": 0.9}}]
    cell = float(abs(x[1] - x[0])) if len(x) > 1 else 0.0
    inside = points_inside(gauges, xr, yr, pad=cell / 2 + 1e-9)
    if inside:
        data.append({"type": "scatter", "mode": "markers+text", "name": "gauges",
                     "x": [g[1] for g in inside], "y": [g[2] for g in inside],
                     "text": [g[0] for g in inside], "textposition": "top right",
                     "textfont": {"color": "#c0392b", "size": 12},
                     "marker": {"symbol": "triangle-up", "size": 11, "color": "#c0392b",
                                "line": {"color": "white", "width": 1}},
                     "showlegend": False})
    layout = _layout(
        height, margin={"l": 70, "r": 20, "t": 20, "b": 50}, showlegend=False,
        xaxis=_axis(title={"text": "Longitude" if grid["latlon"] else "X"},
                    showgrid=False, constrain="domain"),
        yaxis=_axis(title={"text": "Latitude" if grid["latlon"] else "Y"},
                    showgrid=False, scaleanchor="x", scaleratio=ratio,
                    constrain="domain"))
    return {"data": data, "layout": layout}


# --------------------------------------------------------------------------- the document

def build_docx(report, draw):
    """The whole report as the bytes of a .docx; ``draw(figure dict)`` -> PNG bytes."""
    doc = Docx()
    st = report["state"]
    title = st.get("title") or os.path.basename(st.get("settings_file") or "")
    doc.paragraph("CWatM run report", style="Title")
    doc.paragraph(title or "Community Water Model", style="Subtitle")
    doc.paragraph(f"Created on {report['created']:%d %B %Y, %H:%M} with the CWatM GUI "
                  f"{st.get('gui_version') or ''} from {st.get('settings_file')}",
                  style="Small")
    if st.get("unsaved_changes"):
        doc.paragraph("The settings shown are the ones in the editor, which has unsaved "
                      "changes; the results come from the last run of the file on disk.",
                      style="Note")
    for warning in st.get("warnings") or []:
        doc.paragraph(f"GUI warning: {warning}", style="Note")
    for note in report["notes"]:
        doc.paragraph(note, style="Note")

    section = _Counter()
    _explanation_section(doc, report.get("explanation"))
    _settings_section(doc, report, section)
    _discharge_section(doc, report, section, draw)
    _balance_section(doc, report, section, draw)
    _map_section(doc, report, section, draw)
    _files_section(doc, report, section)
    doc.paragraph("Figures and statistics were computed by the Report export plugin of "
                  "the CWatM GUI from the result files in PathOut. CWatM - Community Water "
                  "Model, IIASA (cwatm.iiasa.ac.at).", style="Small")
    return doc.save(title=f"CWatM run report - {title}")


class _Counter:
    def __init__(self):
        self.n = 0

    def next(self):
        self.n += 1
        return self.n


def _explanation_section(doc, explanation):
    """Claude's explanation (plugin Explain the result) at the top, unnumbered."""
    if not explanation:
        return
    if explanation.get("error"):
        doc.paragraph("Claude's explanation of the results (plugin Explain the result) is "
                      f"not included: {explanation['error']}.", style="Note")
        return
    doc.heading("What the results show", 1)
    doc.paragraph("Written by Claude (through Claude Code, plugin Explain the result) from a "
                  "numeric summary of " + ", ".join(explanation["sources"]) + " - check "
                  "important points against the figures and tables below.", style="Small")
    doc.markdown(explanation["text"])


def _settings_section(doc, report, section):
    st = report["state"]
    doc.heading(f"{section.next()}  Settings summary", 1)
    days = run_days(st)
    rows = [("Settings file", st.get("settings_file") or "-"),
            ("Title", st.get("title") or "-"),
            ("Run period", f"{st.get('StepStart') or '-'} to {st.get('StepEnd') or '-'}"
                           + (f"  ({days:,} days)" if days else "")),
            ("Spin-up until", st.get("SpinUp") or "-"),
            ("Mask (MaskMap)", st.get("MaskMap") or "-"),
            ("Gauges", st.get("Gauges") or "-"),
            ("Output folder (PathOut)", st.get("PathOut_resolved") or st.get("PathOut")
             or "-")]
    doc.table(["Setting", "Value"], rows, widths=[4.6, 12.4])
    on, off = report["options"]
    if on or off:
        doc.heading("Options", 2)
        doc.paragraph(f"{len(on)} options of [OPTIONS] are switched on, {len(off)} off.")
        n = max(len(on), len(off))
        doc.table(["Switched on", "Switched off"],
                  [(on[i] if i < len(on) else "", off[i] if i < len(off) else "")
                   for i in range(n)], widths=[8.5, 8.5], font_pt=8.5)
    if report["inputs"]:
        doc.heading("Main input data", 2)
        doc.table(["Input", "Key", "Value in the settings"],
                  [(label, key, value) for label, key, value in report["inputs"]],
                  widths=[4.6, 3.2, 9.2], font_pt=8.5)


def _discharge_section(doc, report, section, draw):
    part = report["discharge"]
    doc.heading(f"{section.next()}  Discharge", 1)
    if not part or not part["stations"]:
        doc.paragraph("There is no discharge table in PathOut. Add for example "
                      "OUT_TSS_Daily = discharge to [OUTPUT] and run CWatM to get this "
                      "part.", style="Note")
        return
    dates = part["dates"]
    doc.paragraph(f"From {part['file']}: {len(part['stations'])} station(s), "
                  f"{part['step']} values from {fmt_date(dates[0])} to {fmt_date(dates[-1])}"
                  f" ({len(dates):,} time steps)."
                  + (f" {part['more']} more station(s) in the file are not shown."
                     if part["more"] else ""))
    for k, station in enumerate(part["stations"]):
        s = station["stats"]
        where = f"lon {station['lon']}, lat {station['lat']}" if station["lon"] else ""
        doc.heading(f"Station {station['name']}" + (f" ({where})" if where else ""), 2)
        doc.image(draw(fig_series(dates, station)), FIG_WIDTH_CM,
                  f"Discharge at station {station['name']}, {fmt_date(dates[0])} - "
                  f"{fmt_date(dates[-1])}.")
        doc.image(draw(fig_regime_duration(station)), FIG_WIDTH_CM,
                  f"Seasonal cycle (mean and P10 - P90 of each calendar month) and flow "
                  f"duration curve at station {station['name']}.")
        doc.table(["Statistic", "Value", "Statistic", "Value"], [
            ("Mean", f"{_num(s['mean'])} m³/s", "Median", f"{_num(s['median'])} m³/s"),
            ("Lowest", f"{_num(s['min'])} m³/s", "on", fmt_date(s["min_date"])),
            ("Highest", f"{_num(s['max'])} m³/s", "on", fmt_date(s["max_date"])),
            ("P10", f"{_num(s['p10'])} m³/s", "P90", f"{_num(s['p90'])} m³/s"),
            ("Q95 (low flow)", f"{_num(s['q95'])} m³/s",
             "Q5 (high flow)", f"{_num(s['q5'])} m³/s"),
            ("Coefficient of variation", _num(s["cv"]), "Time steps", f"{s['n']:,}"),
        ], widths=[4.4, 4.1, 4.4, 4.1], align="lrlr", font_pt=9,
            caption=f"Statistics of the discharge at station {station['name']}.")
        if s["cold_start"]:
            doc.paragraph("The first time steps are far below the mean - this looks like a "
                          "cold start without initial conditions (see load_initial in "
                          "[OPTIONS]); the start of the series is not representative.",
                          style="Note")
    _annual_table(doc, part)


def _annual_table(doc, part):
    years = sorted({y for st in part["stations"] for y, _m, _f in st["stats"]["annual"]})
    if len(years) < 2:
        return
    doc.heading("Mean discharge per year", 2)
    names = [st["name"] for st in part["stations"]]
    lookup = [{y: (m, full) for y, m, full in st["stats"]["annual"]}
              for st in part["stations"]]
    rows, partial = [], False
    for y in years:
        cells = []
        for table in lookup:
            m, full = table.get(y, (None, True))
            cells.append(_num(m) + ("" if full or m is None else " *"))
            partial = partial or (m is not None and not full)
        rows.append([str(y)] + cells)
    width = 17.0 / (len(names) + 1)
    doc.table(["Year"] + [f"{n} (m³/s)" for n in names], rows,
              widths=[width] * (len(names) + 1), align="l" + "r" * len(names), font_pt=8.5,
              caption="Mean discharge of every year"
                      + (" (* = a year that is not complete in the results)." if partial
                         else "."))


def _balance_section(doc, report, section, draw):
    bal = report["balance"]
    doc.heading(f"{section.next()}  Basin water balance", 1)
    if not bal or not bal["terms"]:
        doc.paragraph("There is no basin water-balance table in PathOut. Add "
                      "OUT_TSS_AreaSum_Daily = WaterBalance (or WaterCycle) to [OUTPUT] "
                      "and run CWatM to get this part.", style="Note")
        return
    doc.paragraph(f"From {bal['file']}: the area upstream of lon {bal['lon']}, lat "
                  f"{bal['lat']} ({bal['area_km2']:,.0f} km²), {bal['step']} values from "
                  f"{fmt_date(bal['start'])} to {fmt_date(bal['end'])}. Fluxes are in mm "
                  f"over the basin area, storages in mm as a mean.")
    if len(bal["full_years"]) >= 1 and term(bal, "Precipitation"):
        doc.image(draw(fig_balance_years(bal)), FIG_WIDTH_CM,
                  "Precipitation, evapotranspiration and runoff of every complete year.")
    doc.image(draw(fig_balance_months(bal)), FIG_WIDTH_CM,
              "The mean month of the main water-balance terms.")
    precip = (term(bal, "Precipitation") or {}).get("year")
    fluxes = [t for t in bal["terms"] if t["kind"] == "flux"]
    if fluxes:
        rows = [(t["label"], _num(t["year"]),
                 f"{t['year'] / precip * 100:.1f} %" if precip and t["year"] is not None
                 else "-") for t in fluxes]
        doc.table(["Flux", "mm per year", "Share of precipitation"], rows,
                  widths=[8.0, 4.5, 4.5], align="lrr", font_pt=9,
                  caption="Mean annual fluxes"
                          + (f" over {len(bal['full_years'])} complete year(s)."
                             if bal["full_years"] else " (no complete year in the results)."))
    et, runoff = (term(bal, "Evapotranspiration") or {}).get("year"), \
        (term(bal, "Runoff (total)") or {}).get("year")
    if precip and et is not None and runoff is not None:
        doc.paragraph(f"Precipitation minus evapotranspiration minus runoff: "
                      f"{_num(precip - et - runoff)} mm per year - the storage change and "
                      f"the water use, which are not part of this difference, should explain "
                      f"it.", style="Small")
    stores = [t for t in bal["terms"] if t["kind"] == "store"]
    if stores:
        doc.table(["Storage", "Mean (mm)"], [(t["label"], _num(t["year"])) for t in stores],
                  widths=[11.0, 6.0], align="lr", font_pt=9, caption="Mean storages.")
    doc.table(["Term"] + MONTHS, [[t["label"]] + [_short(v) for v in t["monthly"]]
                                  for t in bal["terms"]],
              widths=[3.8] + [1.1] * 12, align="l" + "r" * 12, font_pt=7,
              caption="The mean month of every term (fluxes mm per month, storages mm).")
    if bal["zero"]:
        doc.paragraph("Zero during the whole run: " + ", ".join(bal["zero"]) + ".",
                      style="Small")


def _map_section(doc, report, section, draw):
    grid = report["map"]
    if grid is None:
        return
    gauges = map_points(report)
    try:
        picture = draw(fig_map(grid, gauges))
        shown = points_inside(gauges, [float(min(grid["x"])), float(max(grid["x"]))],
                              [float(min(grid["y"])), float(max(grid["y"]))],
                              pad=_cell(grid) / 2 + 1e-9)
    except ValueError as exc:
        report["notes"].append(f"The map was left out: {exc}")
        return
    doc.heading(f"{section.next()}  Mean discharge map", 1)
    doc.paragraph(f"The mean of {grid['steps']:,} time step(s) of {grid['file']}, on a "
                  f"logarithmic colour scale"
                  + (", with the stations (red triangles)." if shown else "."))
    doc.image(picture, FIG_WIDTH_CM, f"Mean discharge ({grid['file']}).")


def _files_section(doc, report, section):
    files = sorted((f for f in report["files"]
                    if not fnmatch.fnmatch(f["name"].lower(), "cwatm_report*.docx")),
                   key=lambda f: f["name"].lower())
    if not files:
        return
    doc.heading(f"{section.next()}  Result files", 1)
    doc.paragraph(f"{len(files)} file(s) in PathOut"
                  + (f"; the first {MAX_FILES} are listed." if len(files) > MAX_FILES
                     else "."))
    doc.table(["File", "Size", "Changed"],
              [(f["name"], fmt_size(f["size"]), f["modified"]) for f in files[:MAX_FILES]],
              widths=[10.0, 2.6, 4.4], align="lrl", font_pt=8)


# --------------------------------------------------------------------------- .docx writer

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_EMU_PER_CM = 360000
_TWIPS_PER_CM = 567
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _text(value):
    return escape(_BAD_XML.sub("", str(value)))


def png_size(data):
    """(width, height) in pixels of a PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    return struct.unpack(">II", data[16:24])


class Docx:
    """A small Word document: styled paragraphs, tables, PNG pictures, a page footer."""

    def __init__(self):
        self.body = []
        self.images = []                 # PNG bytes; rId = "rIdImg<n>"
        self.figures = 0
        self.tables = 0

    # -- content
    def paragraph(self, text, style=None, align=None, bold=False):
        ppr = ""
        if style or align:
            ppr = ("<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "")
                   + (f'<w:jc w:val="{align}"/>' if align else "") + "</w:pPr>")
        self.body.append(f"<w:p>{ppr}{self._run(text, bold=bold)}</w:p>")

    def heading(self, text, level):
        self.paragraph(text, style=f"Heading{level}")

    def rich(self, text, style=None, bullet=False):
        """One paragraph with **bold** parts (the only inline Markdown kept; `code`
        and *italic* markers are dropped)."""
        runs = []
        for k, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
            part = part.replace("`", "")
            part = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", part)
            if part:
                runs.append(self._run(part, bold=k % 2 == 1))
        if bullet:
            runs.insert(0, "<w:r><w:t>•</w:t></w:r><w:r><w:tab/></w:r>")
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        self.body.append(f"<w:p>{ppr}{''.join(runs)}</w:p>")

    def markdown(self, text):
        """Claude's Markdown answer: ``#``-headings -> Heading 2, ``-``/``*``/``1.`` items
        -> bullet paragraphs, the rest -> paragraphs (lines joined), ``**bold**`` kept."""
        para = []

        def flush():
            if para:
                self.rich(" ".join(para))
                para.clear()
        for raw in text.split("\n"):
            line = raw.strip()
            if not line or line in ("---", "***"):
                flush()
            elif line.startswith("#"):
                flush()
                self.paragraph(line.lstrip("#").strip().replace("**", ""), style="Heading2")
            elif re.match(r"^([-*•]|\d+[.)])\s+", line):
                flush()
                self.rich(re.sub(r"^([-*•]|\d+[.)])\s+", "", line),
                          style="ListBullet", bullet=True)
            else:
                para.append(line)
        flush()

    def image(self, png, width_cm, caption=None):
        w, h = png_size(png)
        self.images.append(png)
        n = len(self.images)
        cx = int(width_cm * _EMU_PER_CM)
        cy = int(cx * h / w)
        self.body.append(
            '<w:p><w:pPr><w:pStyle w:val="Figure"/></w:pPr><w:r><w:drawing>'
            '<wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Figure {n}"/>'
            '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/>'
            '</wp:cNvGraphicFramePr><a:graphic><a:graphicData '
            'uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            f'<pic:nvPicPr><pic:cNvPr id="{n}" name="image{n}.png"/><pic:cNvPicPr/>'
            f'</pic:nvPicPr><pic:blipFill><a:blip r:embed="rIdImg{n}"/><a:stretch>'
            '<a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm>'
            f'<a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
        if caption:
            self.figures += 1
            self.body.append('<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>'
                             + self._run(f"Figure {self.figures}: ", bold=True)
                             + self._run(caption) + "</w:p>")

    def table(self, header, rows, widths=None, align=None, font_pt=9, caption=None):
        ncol = len(header)
        widths = widths or [17.0 / ncol] * ncol
        twips = [int(w * _TWIPS_PER_CM) for w in widths]
        align = align or "l" * ncol
        out = ['<w:tbl><w:tblPr><w:tblStyle w:val="ReportTable"/>'
               f'<w:tblW w:w="{sum(twips)}" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
               '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="0" '
               'w:lastColumn="0" w:noHBand="0" w:noVBand="1"/></w:tblPr><w:tblGrid>']
        out += [f'<w:gridCol w:w="{t}"/>' for t in twips]
        out.append("</w:tblGrid>")
        out.append(self._row(header, twips, "l" * ncol, font_pt, header=True))
        for k, row in enumerate(rows):
            out.append(self._row(row, twips, align, font_pt, shade=k % 2 == 1))
        out.append("</w:tbl>")
        self.body.append("".join(out))
        if caption:
            self.tables += 1
            self.body.append('<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>'
                             + self._run(f"Table {self.tables}: ", bold=True)
                             + self._run(caption) + "</w:p>")
        else:
            self.body.append('<w:p><w:pPr><w:pStyle w:val="AfterTable"/></w:pPr></w:p>')

    # -- pieces
    @staticmethod
    def _run(text, bold=False, size=None, colour=None):
        rpr = ""
        if bold or size or colour:
            rpr = ("<w:rPr>" + ("<w:b/>" if bold else "")
                   + (f'<w:color w:val="{colour}"/>' if colour else "")
                   + (f'<w:sz w:val="{int(size * 2)}"/><w:szCs w:val="{int(size * 2)}"/>'
                      if size else "") + "</w:rPr>")
        return f'<w:r>{rpr}<w:t xml:space="preserve">{_text(text)}</w:t></w:r>'

    def _row(self, cells, twips, align, font_pt, header=False, shade=False):
        out = ["<w:tr>" + ("<w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>" if header
                           else "<w:trPr><w:cantSplit/></w:trPr>")]
        fill = "DCE6F2" if header else ("F5F8FC" if shade else None)
        for k, cell in enumerate(cells):
            jc = "right" if align[k] == "r" else "left"
            out.append(f'<w:tc><w:tcPr><w:tcW w:w="{twips[k]}" w:type="dxa"/>'
                       + (f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>'
                          if fill else "")
                       + '</w:tcPr><w:p><w:pPr><w:spacing w:before="0" w:after="0" '
                       f'w:line="240" w:lineRule="auto"/><w:jc w:val="{jc}"/></w:pPr>'
                       + self._run(cell, bold=header, size=font_pt,
                                   colour="1F3864" if header else None)
                       + "</w:p></w:tc>")
        out.append("</w:tr>")
        return "".join(out)

    # -- the package
    def save(self, title="CWatM run report"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", _CONTENT_TYPES)
            z.writestr("_rels/.rels", _ROOT_RELS)
            z.writestr("docProps/core.xml", _core(title))
            z.writestr("word/styles.xml", _STYLES)
            z.writestr("word/footer1.xml", _FOOTER)
            rels = [f'<Relationship Id="rIdStyles" Type="{_REL}/styles" '
                    'Target="styles.xml"/>',
                    f'<Relationship Id="rIdFooter" Type="{_REL}/footer" '
                    'Target="footer1.xml"/>']
            for n, png in enumerate(self.images, 1):
                z.writestr(f"word/media/image{n}.png", png)
                rels.append(f'<Relationship Id="rIdImg{n}" Type="{_REL}/image" '
                            f'Target="media/image{n}.png"/>')
            z.writestr("word/_rels/document.xml.rels",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       f'<Relationships xmlns="{_PKG}">' + "".join(rels)
                       + "</Relationships>")
            z.writestr("word/document.xml", self._document())
        return buf.getvalue()

    def _document(self):
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{_W}" xmlns:r="{_R}" '
                'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/'
                'wordprocessingDrawing" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                "<w:body>" + "".join(self.body)
                + '<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter"/>'
                '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1304" w:right="1134" '
                'w:bottom="1134" w:left="1134" w:header="709" w:footer="510" '
                'w:gutter="0"/></w:sectPr></w:body></w:document>')


def _core(title):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
            'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{_text(title)}</dc:title><dc:creator>CWatM GUI</dc:creator>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
            "</cp:coreProperties>")


_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="png" ContentType="image/png"/>'
    '<Override PartName="/word/document.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/word/footer1.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
    '<Override PartName="/docProps/core.xml" '
    'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    "</Types>")

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<Relationships xmlns="{_PKG}">'
    f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
    'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    "</Relationships>")

_FOOTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:ftr xmlns:w="{_W}"><w:p><w:pPr><w:pStyle w:val="Footer"/></w:pPr>'
    '<w:r><w:t xml:space="preserve">CWatM run report  ·  page </w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>')


def _pstyle(style_id, name, ppr="", rpr="", based="Normal", nxt="Normal", outline=None):
    return (f'<w:style w:type="paragraph" w:styleId="{style_id}"><w:name w:val="{name}"/>'
            f'<w:basedOn w:val="{based}"/><w:next w:val="{nxt}"/><w:qFormat/>'
            "<w:pPr>" + ppr + (f'<w:outlineLvl w:val="{outline}"/>' if outline is not None
                               else "") + "</w:pPr>"
            f"<w:rPr>{rpr}</w:rPr></w:style>")


_LIGHT = '<w:rFonts w:ascii="Calibri Light" w:hAnsi="Calibri Light" w:cs="Calibri Light"/>'
_BORDER = 'w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"'
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/>'
    '<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/>'
    "</w:pPr></w:pPrDefault></w:docDefaults>"
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    "<w:qFormat/></w:style>"
    + _pstyle("Title", "Title", '<w:spacing w:before="1200" w:after="80"/>',
              _LIGHT + '<w:color w:val="1F3864"/><w:sz w:val="56"/><w:szCs w:val="56"/>')
    + _pstyle("Subtitle", "Subtitle", '<w:spacing w:after="160"/>',
              _LIGHT + '<w:color w:val="1F5FA8"/><w:sz w:val="32"/><w:szCs w:val="32"/>')
    + _pstyle("Heading1", "heading 1",
              '<w:keepNext/><w:keepLines/><w:spacing w:before="480" w:after="160"/>'
              '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="A9C4E8"/>'
              "</w:pBdr>",
              _LIGHT + '<w:color w:val="1F3864"/><w:sz w:val="34"/><w:szCs w:val="34"/>',
              outline=0)
    + _pstyle("Heading2", "heading 2",
              '<w:keepNext/><w:keepLines/><w:spacing w:before="320" w:after="100"/>',
              '<w:b/><w:color w:val="1F5FA8"/><w:sz w:val="25"/><w:szCs w:val="25"/>',
              outline=1)
    + _pstyle("Caption", "caption", '<w:spacing w:before="60" w:after="280"/>'
              '<w:jc w:val="center"/>',
              '<w:color w:val="595959"/><w:sz w:val="17"/><w:szCs w:val="17"/>')
    + _pstyle("Figure", "Figure", '<w:keepNext/><w:spacing w:before="120" w:after="0"/>'
              '<w:jc w:val="center"/>')
    + _pstyle("Small", "Small text", "",
              '<w:color w:val="595959"/><w:sz w:val="18"/><w:szCs w:val="18"/>')
    + _pstyle("Note", "Note", '<w:ind w:left="170"/><w:pBdr><w:left w:val="single" '
              'w:sz="18" w:space="8" w:color="E07B39"/></w:pBdr>',
              '<w:i/><w:color w:val="404040"/><w:sz w:val="19"/><w:szCs w:val="19"/>')
    + _pstyle("ListBullet", "List Bullet", '<w:spacing w:after="60"/>'
              '<w:tabs><w:tab w:val="left" w:pos="357"/></w:tabs>'
              '<w:ind w:left="357" w:hanging="357"/>')
    + _pstyle("AfterTable", "After table", '<w:spacing w:before="0" w:after="160"/>',
              '<w:sz w:val="8"/><w:szCs w:val="8"/>')
    + _pstyle("Footer", "footer", '<w:spacing w:after="0"/><w:jc w:val="center"/>',
              '<w:color w:val="7F7F7F"/><w:sz w:val="16"/><w:szCs w:val="16"/>')
    + '<w:style w:type="table" w:default="1" w:styleId="TableNormal">'
      '<w:name w:val="Normal Table"/><w:uiPriority w:val="99"/><w:semiHidden/><w:tblPr>'
      '<w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
      '<w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
      '<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
    + '<w:style w:type="table" w:styleId="ReportTable"><w:name w:val="Report Table"/>'
      '<w:basedOn w:val="TableNormal"/><w:tblPr><w:jc w:val="center"/><w:tblBorders>'
      f"<w:top {_BORDER}/><w:left {_BORDER}/><w:bottom {_BORDER}/><w:right {_BORDER}/>"
      f"<w:insideH {_BORDER}/><w:insideV {_BORDER}/></w:tblBorders><w:tblCellMar>"
      '<w:top w:w="45" w:type="dxa"/><w:left w:w="90" w:type="dxa"/>'
      '<w:bottom w:w="45" w:type="dxa"/><w:right w:w="90" w:type="dxa"/>'
      "</w:tblCellMar></w:tblPr></w:style>"
    "</w:styles>")
