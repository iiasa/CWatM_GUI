"""Discharge at a station - the first real plugin of the CWatM GUI (plan_plugins.md, step 8).

It reads the station time series CWatM writes to PathOut (``discharge*.csv``: OUT_TSS_* of
the variable ``discharge``) and

* **Discharge table** - shows every station of every such file: period, mean, lowest and
  highest discharge;
* **Open newest discharge file** - opens the newest one in the Timeseries window;
* after every successful run, writes one line per station to the output box.

Only the permission ``read_outputs`` is used. The parsing (``parse_tss``, ``station_stats``)
is plain Python without the ``api``, so it can be tested on its own.
"""

import os

from cwatm_plugin import PluginError

PATTERN = "discharge*.csv"
PAGE = 2000                     # the most lines one read_output call returns
SUMMARY_STATIONS = 5            # stations written to the output box after a run


def start(api):
    api.add_menu_item("table", "Discharge table", on_click=show_table,
                      tooltip="Period, mean, lowest and highest discharge of every "
                              "station in PathOut")
    api.add_menu_item("open", "Open newest discharge file", on_click=open_newest,
                      tooltip="The newest discharge*.csv in PathOut in the Timeseries "
                              "window")
    api.on("run_finished", lambda data: after_run(api, data))


def stop():
    pass


# --------------------------------------------------------------------------- the actions

def show_table(api):
    try:
        rows = collect(api)
    except PluginError as exc:
        api.show_message(_explain(exc), title="Discharge table", level="warning")
        return
    if not rows:
        api.show_message("There is no discharge*.csv in PathOut. Add for example\n"
                         "OUT_TSS_Daily = discharge\nto [OUTPUT] and run CWatM.",
                         title="Discharge table")
        return
    api.show_table("Discharge at the stations (m³/s)",
                   ["File", "Station", "Lon", "Lat", "From", "To", "Mean", "Lowest",
                    "Highest"],
                   [[r["file"], r["station"], r["lon"], r["lat"], r["first"], r["last"],
                     _num(r["mean"]), _num(r["min"]), _num(r["max"])] for r in rows])


def open_newest(api):
    try:
        files = discharge_files(api)
    except PluginError as exc:
        api.show_message(_explain(exc), title="Discharge", level="warning")
        return
    if not files:
        api.show_message("There is no discharge*.csv in PathOut.", title="Discharge")
        return
    newest = max(files, key=lambda f: f["modified"])
    api.open_viewer("timeseries", newest["name"])


def after_run(api, data):
    """A finished run (main, Windowed or Batch): summarise it when it wrote to the PathOut
    of the settings open in the GUI - the folder this plugin reads."""
    if not data.get("success"):
        return
    try:
        listing = api.list_pathout(pattern=PATTERN)
        if data.get("pathout") and not same_folder(data["pathout"], listing["folder"]):
            return
        rows = collect(api, listing)
    except PluginError:
        return                                   # no PathOut / no file: nothing to say
    for r in rows[:SUMMARY_STATIONS]:
        api.log(f"{r['station']} ({r['file']}): mean {_num(r['mean'])} m³/s, "
                f"{r['first']} - {r['last']}")
    if len(rows) > SUMMARY_STATIONS:
        api.log(f"... the full list: Plugins ▸ Discharge at a station ▸ Discharge table "
                f"({len(rows)} stations)")


# --------------------------------------------------------------------------- reading

def discharge_files(api, listing=None):
    listing = listing or api.list_pathout(pattern=PATTERN)
    return [f for f in listing["files"] if not f["folder"]]


def same_folder(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def read_lines(api, name):
    """Every line of one text result, page by page."""
    lines, start = [], 0
    while True:
        part = api.read_output(name, max_rows=PAGE, start=start)
        lines += part["lines"]
        start += len(part["lines"])
        if not part["lines"] or start >= part["lines_total"]:
            return lines


def collect(api, listing=None):
    """One row per station of every discharge*.csv in PathOut."""
    rows = []
    for f in sorted(discharge_files(api, listing), key=lambda f: f["name"].lower()):
        table = parse_tss(read_lines(api, f["name"]))
        if table is None:
            continue
        for row in station_stats(table):
            row["file"] = f["name"]
            rows.append(row)
    return rows


def parse_tss(lines):
    """A CWatM station csv - a title line, ``xloc,…``, ``yloc,…``, ``Date,<stations>``,
    then one line per time step - as ``{"stations", "lon", "lat", "dates", "values"}``
    (``values[i]`` = the column of station i, None where a value is not a number).
    None when the lines are not such a file."""
    head = {}
    body = None
    for n, line in enumerate(lines[:10]):
        cells = [c.strip() for c in line.split(",")]
        key = cells[0].lower()
        if key in ("xloc", "yloc"):
            head[key] = cells[1:]
        elif key == "date":
            head["date"] = cells[1:]
            body = n + 1
            break
    if body is None or not head["date"]:
        return None
    stations = head["date"]
    values = [[] for _ in stations]
    dates = []
    for line in lines[body:]:
        cells = [c.strip() for c in line.split(",")]
        if len(cells) < 2 or not cells[0]:
            continue
        dates.append(cells[0])
        for i in range(len(stations)):
            values[i].append(_float(cells[i + 1]) if i + 1 < len(cells) else None)
    pad = [""] * len(stations)
    return {"stations": stations, "lon": (head.get("xloc") or pad) + pad,
            "lat": (head.get("yloc") or pad) + pad, "dates": dates, "values": values}


def station_stats(table):
    """Period, mean, lowest and highest value of each station of a ``parse_tss`` table."""
    rows = []
    for i, name in enumerate(table["stations"]):
        known = [v for v in table["values"][i] if v is not None]
        rows.append({
            "station": name, "lon": table["lon"][i], "lat": table["lat"][i],
            "first": table["dates"][0] if table["dates"] else "",
            "last": table["dates"][-1] if table["dates"] else "",
            "mean": sum(known) / len(known) if known else None,
            "min": min(known) if known else None,
            "max": max(known) if known else None,
        })
    return rows


# --------------------------------------------------------------------------- helpers

def _float(text):
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value else None          # NaN = no value


def _num(value):
    return "" if value is None else f"{value:.3f}"


def _explain(exc):
    if exc.code == "permission_denied":
        return "The plugin may not read the results (permission read_outputs)."
    return f"The results could not be read: {exc.message or exc.code}"
