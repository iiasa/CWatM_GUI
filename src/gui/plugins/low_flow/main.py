"""Low flow analysis - the low flows of a CWatM run, as tables and as a Word report.

Input: a **daily** ``discharge*.csv`` of PathOut (OUT_TSS_Daily = discharge).

* **Low flow table** - one row per station in a GUI table;
* **Write a Word report of the low flows** - ``low_flow_report.docx`` in PathOut: a table of
  all stations, then per station (at most ``MAX_STATIONS``) the tables and figures.

What is calculated (``analyse``):

- **Percentiles** of the flow duration curve: Q95 = the flow exceeded on 95 % of the days.
- **Low-flow year**: starts in the calendar month with the highest mean flow of the station,
  so a low-flow season is not cut in two. Only (nearly) complete years count.
- **Annual minima** of the 1-, 7- and 30-day mean flow; their means MAM1, MAM7, MAM30.
- **7QT**: the annual 7-day minimum which is not reached once in T years on average.
  Log-Pearson III by moments (as in the USGS / EPA 7Q10 practice), frequency factor of
  Wilson-Hilferty; years with zero flow by conditional probability; 90 % range by bootstrap.
- **Baseflow index** by the smoothed minima of 5-day blocks (UK Institute of Hydrology).
- **Drought events** below the fixed threshold Q90: events at most ``POOL_DAYS`` apart are
  one event, those shorter than ``MIN_DAYS`` are left out; deficit = missing volume.
- **Trend** of the annual 7-day minima: Sen's slope and the Mann-Kendall test.

The Word writer, the csv reader and the figure layout are the GUI's
``plugin_api/report_tools.py``, shared with *Report export*.
Everything is computed here - nothing is sent anywhere. Everything below ``# --- pure``
needs no ``api`` and is tested.
"""

import calendar
import datetime
import math
import os
import random
from statistics import NormalDist

from cwatm_plugin import PluginError
from src.gui.plugin_api import report_tools as tools

TITLE = "Low flow analysis"
OUT_NAME = "low_flow_report.docx"
MAX_STATIONS = 6             # stations with their own figures and tables in the report
MAX_EVENTS = 10              # rows of a station's drought table
PERCENTILES = (50, 70, 80, 90, 95, 99)
WINDOWS = (1, 7, 30)         # days of the annual minima
RETURN_PERIODS = (2, 5, 10, 20)
MIN_YEARS = 8                # low-flow years needed for the frequency analysis
MIN_YEAR_DAYS = 350          # days of a low-flow year which counts as complete
TREND_YEARS = 10             # low-flow years needed for the trend
THRESHOLD = 90               # drought: below this percentile of the duration curve
POOL_DAYS, MIN_DAYS = 5, 5
BOOTSTRAP = 400
MONTHS = [calendar.month_abbr[m] for m in range(1, 13)]
BLUE, LIGHT_BLUE, RED, ORANGE, GREY = "#1f5fa8", "#a9c4e8", "#c0392b", "#e07b39", "#7f7f7f"

NO_FILE = ("There is no daily discharge table in PathOut. Add\n"
           "OUT_TSS_Daily = discharge\nto [OUTPUT] and run CWatM.")


def start(api):
    api.add_menu_item("table", "Low flow table", on_click=show_table,
                      tooltip="The low-flow values of every station in PathOut as a table")
    api.add_menu_item("report", "Write a Word report of the low flows", on_click=write_report,
                      tooltip="A .docx in PathOut with the low-flow tables and figures of "
                              "the stations")


def stop():
    pass


# --------------------------------------------------------------------------- the actions

def show_table(api):
    found = _read(api)
    if found is None:
        return
    name, _folder, _state, stations = found
    header, rows = overview_table(stations)
    api.show_table(f"Low flows (m³/s) - {name}", header, rows)


def write_report(api):
    found = _read(api)
    if found is None:
        return
    name, folder, state, stations = found
    api.log("Low flow analysis: drawing the figures and writing the report ...")
    try:
        data = build_docx(state, name, stations, tools.figure_drawer(api))
        written = tools.save_docx(folder, data, OUT_NAME)
    except Exception as exc:                  # a drawing/saving problem is the user's message
        api.show_message(f"The report could not be written:\n{exc}", title=TITLE,
                         level="warning")
        return
    api.log(f"Low flow analysis: {written} written in PathOut")
    try:
        api.open_viewer("document", written)
    except PluginError:
        api.show_message(f"The report was saved as\n{os.path.join(folder, written)}",
                         title=TITLE)


def _read(api):
    """``(file name, folder, state, [station])`` - or None after telling the user why not."""
    try:
        state = api.get_state()
        if (state.get("run") or {}).get("running"):
            api.show_message("CWatM is running. Start the low flow analysis when the run has "
                             "finished - the results are not complete yet.", title=TITLE)
            return None
        listing = api.list_pathout(pattern="discharge*.csv")
        names = sorted(f["name"] for f in listing["files"] if not f["folder"])
        name = tools.pick_discharge_table(names)
        if not name:
            api.show_message(NO_FILE, title=TITLE)
            return None
        api.log(f"Low flow analysis: reading {name} ...")
        table = tools.parse_table(tools.read_lines(api, name))
    except PluginError as exc:
        api.show_message(f"The results could not be read: {exc.message or exc.code}",
                         title=TITLE, level="warning")
        return None
    if not table or not table["rows"] or tools.step_word(table["dates"]) != "daily":
        api.show_message(f"{name} has no daily values.\n\n{NO_FILE}", title=TITLE)
        return None
    stations = analyse_table(table)
    if not stations:
        api.show_message(f"{name} has no station with discharge above 0.", title=TITLE)
        return None
    folder = listing["folder"]
    if not os.path.isabs(folder):
        folder = os.path.join(state.get("working_dir") or "", folder)
    return name, folder, state, stations


# --------------------------------------------------------------------------- pure

def analyse_table(table):
    """The analysis of every station of a ``parse_table`` table which has any flow."""
    stations = []
    for i, name in enumerate(table["columns"]):
        result = analyse(table["dates"], [r[i] for r in table["rows"]])
        if result:
            result.update(name=name, lon=table["lon"][i], lat=table["lat"][i])
            stations.append(result)
    return stations


def every_day(dates, values):
    """The series without gaps in the calendar: a missing day is None."""
    known = dict(zip(dates, values))
    first, last = min(known), max(known)
    days = [first + datetime.timedelta(days=k) for k in range((last - first).days + 1)]
    return days, [known.get(d) for d in days]


def analyse(dates, values):
    """Every low-flow value of one daily series, None without any flow."""
    dates, values = every_day(dates, values)
    known = sorted(v for v in values if v is not None)
    if not known or known[-1] <= 0:
        return None
    mean = sum(known) / len(known)
    percentiles = {p: quantile(known, 1 - p / 100) for p in PERCENTILES}
    start_month = high_flow_month(dates, values)
    years = annual_minima(dates, values, start_month)
    minima = {n: [y["min"][n] for y in years] for n in WINDOWS}
    threshold = percentiles[THRESHOLD]
    low_days = [0] * 12
    for d, v in zip(dates, values):
        if v is not None and (v < threshold or v == 0):
            low_days[d.month - 1] += 1
    head = [v for v in values[:max(3, len(values) // 50)] if v is not None]
    return {
        "dates": dates, "values": values, "sorted": known, "mean": mean,
        "percentiles": percentiles, "zero_days": sum(1 for v in known if v == 0),
        "start_month": start_month, "years": years,
        "mam": {n: sum(m) / len(m) if m else None for n, m in minima.items()},
        "frequency": low_flow_frequency(minima[7]),
        "bfi": baseflow_index(values), "threshold": threshold, "low_days": low_days,
        "events": drought_events(dates, values, threshold),
        "trend": trend([y["year"] for y in years], minima[7]),
        "cold_start": bool(head) and sum(head) / len(head) < 0.1 * mean,
    }


def quantile(sorted_values, q):
    k = (len(sorted_values) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (k - lo)


def high_flow_month(dates, values):
    """The calendar month (1-12) with the highest mean flow: the low-flow year starts there."""
    total, count = [0.0] * 12, [0] * 12
    for d, v in zip(dates, values):
        if v is not None:
            total[d.month - 1] += v
            count[d.month - 1] += 1
    means = [t / c if c else -1.0 for t, c in zip(total, count)]
    return means.index(max(means)) + 1


def year_label(year, start_month):
    return str(year) if start_month == 1 else f"{year}/{(year + 1) % 100:02d}"


def annual_minima(dates, values, start_month):
    """Per complete low-flow year the lowest n-day mean flow (windows inside the year):
    ``[{"year", "label", "min": {n: flow}, "date" (middle of the lowest 7 days)}]``."""
    groups = {}
    for d, v in zip(dates, values):
        groups.setdefault(d.year if d.month >= start_month else d.year - 1, []).append((d, v))
    years = []
    for year, days in sorted(groups.items()):
        if sum(1 for _d, v in days if v is not None) < MIN_YEAR_DAYS:
            continue
        lowest, when = {}, None
        for n in WINDOWS:
            best = None
            total, gaps = 0.0, 0
            for k, (_d, v) in enumerate(days):
                total += v or 0.0
                gaps += v is None
                if k >= n:
                    old = days[k - n][1]
                    total -= old or 0.0
                    gaps -= old is None
                if k >= n - 1 and not gaps and (best is None or total < best[0]):
                    best = (total, k)
            if best is None:
                break
            # summed again: the running total carries rounding, which matters for a flow of 0
            window = [v for _d, v in days[best[1] - n + 1:best[1] + 1]]
            lowest[n] = sum(window) / n
            if n == 7:
                when = days[best[1] - n // 2][0]
        else:
            years.append({"year": year, "label": year_label(year, start_month),
                          "min": lowest, "date": when})
    return years


# -- frequency

def _frequency_factor(p, skew):
    """Pearson III frequency factor (Wilson-Hilferty) for the non-exceedance p."""
    z = NormalDist().inv_cdf(p)
    if abs(skew) < 1e-4:
        return z
    k = skew / 6
    root = 1 + k * z - k * k
    return 2 / skew * (max(root, 0.0) ** 3 - 1)


def low_flow_quantile(minima, period):
    """The annual minimum with the non-exceedance probability 1 / period (log-Pearson III;
    years with zero flow by conditional probability). None when it cannot be fitted."""
    logs = [math.log(v) for v in minima if v > 0]
    p = 1 / period
    zero = 1 - len(logs) / len(minima)
    if p <= zero:
        return 0.0
    p = (p - zero) / (1 - zero)
    n = len(logs)
    if n < 4:
        return None
    mean = sum(logs) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in logs) / (n - 1))
    if sd < 1e-9:
        return math.exp(mean)
    skew = n * sum((x - mean) ** 3 for x in logs) / ((n - 1) * (n - 2) * sd ** 3)
    return math.exp(mean + _frequency_factor(p, max(-2.0, min(2.0, skew))) * sd)


def low_flow_frequency(minima):
    """``{T: (flow, low, high)}`` with the 90 % bootstrap range; {} with too few years."""
    if len(minima) < MIN_YEARS:
        return {}
    rng = random.Random(1)                    # the same report for the same results
    samples = [rng.choices(minima, k=len(minima)) for _ in range(BOOTSTRAP)]
    out = {}
    for period in RETURN_PERIODS:
        flow = low_flow_quantile(minima, period)
        if flow is None:
            continue
        spread = sorted(q for q in (low_flow_quantile(s, period) for s in samples)
                        if q is not None)
        out[period] = (flow, quantile(spread, .05), quantile(spread, .95))
    return out


# -- baseflow, droughts, trend

def baseflow_index(values):
    """Baseflow / total flow by the smoothed minima of 5-day blocks. None when the series
    has too few turning points (or gaps: the longest part without a gap is used)."""
    best, part = [], []
    for v in values + [None]:
        if v is None:
            if len(part) > len(best):
                best = part
            part = []
        else:
            part.append(v)
    blocks = [min((v, k) for k, v in enumerate(best[i:i + 5], i))
              for i in range(0, len(best) - 4, 5)]
    turning = [(k, v) for (a, _), (v, k), (b, _) in zip(blocks, blocks[1:], blocks[2:])
               if 0.9 * v <= a and 0.9 * v <= b]
    if len(turning) < 2:
        return None
    base = flow = 0.0
    for (k0, v0), (k1, v1) in zip(turning, turning[1:]):
        for k in range(k0, k1):
            line = v0 + (v1 - v0) * (k - k0) / (k1 - k0)
            base += min(line, best[k])
            flow += best[k]
    return base / flow if flow > 0 else None


def drought_events(dates, values, threshold):
    """The periods below the threshold: ``[{"start", "end", "days", "deficit" (m3),
    "lowest"}]`` in the order of time; pooled and without the minor ones."""
    raw, first = [], None
    for k, v in enumerate(values + [None]):
        low = v is not None and v < threshold
        if low and first is None:
            first = k
        elif not low and first is not None:
            raw.append([first, k - 1])
            first = None
    pooled = []
    for a, b in raw:
        if pooled and a - pooled[-1][1] - 1 <= POOL_DAYS:
            pooled[-1][1] = b
        else:
            pooled.append([a, b])
    events = []
    for a, b in pooled:
        if b - a + 1 < MIN_DAYS:
            continue
        flows = [v for v in values[a:b + 1] if v is not None]
        events.append({"start": dates[a], "end": dates[b], "days": b - a + 1,
                       "deficit": sum(max(threshold - v, 0.0) for v in flows) * 86400,
                       "lowest": min(flows)})
    return events


def trend(years, values):
    """``{"slope" (per year, Sen), "p" (Mann-Kendall, two-sided), "middle"}``; None with too
    few years."""
    n = len(values)
    if n < TREND_YEARS:
        return None
    slopes, s = [], 0
    for i in range(n):
        for j in range(i + 1, n):
            diff = values[j] - values[i]
            slopes.append(diff / (years[j] - years[i]))
            s += (diff > 0) - (diff < 0)
    ties = {}
    for v in values:
        ties[v] = ties.get(v, 0) + 1
    var = (n * (n - 1) * (2 * n + 5)
           - sum(t * (t - 1) * (2 * t + 5) for t in ties.values())) / 18
    z = 0.0 if s == 0 or var <= 0 else (s - (1 if s > 0 else -1)) / math.sqrt(var)
    slope = quantile(sorted(slopes), .5)
    middle = quantile(sorted(v - slope * y for y, v in zip(years, values)), .5)
    return {"slope": slope, "p": 2 * (1 - NormalDist().cdf(abs(z))), "middle": middle}


# -- words and numbers

def num(value):
    if value is None:
        return "-"
    a = abs(value)
    if a >= 1000:
        return f"{value:,.0f}"
    if a >= 10:
        return f"{value:.1f}"
    return "0" if a == 0 else f"{value:.3g}" if a >= 1e-4 else f"{value:.1e}"


def percent(part, whole):
    return f"{part / whole * 100:.0f} %" if whole and part is not None else "-"


def day(value):
    return value.strftime("%d %b %Y")


def flow_of(station, period):
    """7QT as text; * = a return period longer than the number of years."""
    found = station["frequency"].get(period)
    if not found:
        return "-"
    return num(found[0]) + (" *" if period > len(station["years"]) else "")


def trend_text(station):
    t = station["trend"]
    if not t:
        return "-"
    if t["p"] >= 0.05:
        return "no clear trend"
    mam = station["mam"][7]
    change = f"{t['slope'] * 10 / mam * 100:+.0f} % per decade" if mam else \
        f"{t['slope'] * 10:+.2g} m³/s per decade"
    return ("rising, " if t["slope"] > 0 else "falling, ") + change


def droughts_per_year(station):
    return len(station["events"]) / (len(station["dates"]) / 365.25)


def longest(station):
    return max((e["days"] for e in station["events"]), default=0)


def main_months(station):
    """The fewest months holding at least 60 % of the low-flow days, in calendar order - a
    season over the turn of the year starts in its first month (December, January)."""
    days = station["low_days"]
    total, chosen = sum(days), []
    for m in sorted(range(12), key=lambda m: -days[m]):
        if not total or sum(days[c] for c in chosen) >= 0.6 * total:
            break
        chosen.append(m)
    first = 0
    if 0 in chosen and 11 in chosen and len(chosen) < 12:
        first = next(m for m in range(11, 0, -1) if m - 1 not in chosen)
    return [calendar.month_name[m + 1] for m in sorted(chosen, key=lambda m: (m - first) % 12)]


def summary(station):
    """Two or three plain sentences on top of a station."""
    q95 = station["percentiles"][95]
    text = (f"On 95 % of the days the flow is at least {num(q95)} m³/s (Q95), "
            f"{percent(q95, station['mean'])} of the mean flow of {num(station['mean'])} m³/s.")
    months = main_months(station)
    if len(months) == 12 or not months:
        pass
    elif len(months) == 1:
        text += f" Most low-flow days are in {months[0]}."
    else:
        text += f" Most low-flow days are in {', '.join(months[:-1])} and {months[-1]}."
    ten = station["frequency"].get(10)
    if ten:
        text += (f" In one year out of ten the lowest 7-day flow is {num(ten[0])} m³/s or less "
                 "(7Q10).")
    if station["events"]:
        worst = max(station["events"], key=lambda e: e["days"])
        text += (f" The longest drought lasted {worst['days']} days, from {day(worst['start'])} "
                 f"to {day(worst['end'])}.")
    return text


def notes(station):
    out = []
    if station["cold_start"]:
        out.append("The first days are far below the mean - this looks like a cold start without "
                   "initial conditions (load_initial). It makes the low flows too low: use a "
                   "spin-up or an initial file before you use these values.")
    if station["zero_days"]:
        out.append(f"The river is dry on {station['zero_days']:,} days "
                   f"({percent(station['zero_days'], len(station['sorted']))} of the days).")
    if station["threshold"] <= 0:
        out.append(f"Q{THRESHOLD} is 0, so no drought events can be found below it.")
    if len(station["years"]) < MIN_YEARS:
        out.append(f"Only {len(station['years'])} complete low-flow year(s): the return periods "
                   f"(7Q10) need at least {MIN_YEARS}.")
    return out


def overview_table(stations):
    header = ["Station", "Lon", "Lat", "From", "To", "Low-flow years", "Mean", "Q90", "Q95",
              "MAM7", "7Q2", "7Q10", "Baseflow index", "Droughts per year",
              "Longest drought (days)", "Trend of the 7-day minimum"]
    rows = []
    for s in stations:
        rows.append([s["name"], s["lon"], s["lat"], day(s["dates"][0]), day(s["dates"][-1]),
                     len(s["years"]), num(s["mean"]), num(s["percentiles"][90]),
                     num(s["percentiles"][95]), num(s["mam"][7]), flow_of(s, 2), flow_of(s, 10),
                     "-" if s["bfi"] is None else f"{s['bfi']:.2f}",
                     f"{droughts_per_year(s):.1f}", longest(s), trend_text(s)])
    return header, rows


# --------------------------------------------------------------------------- figures
# plain Plotly dicts, drawn by the GUI's plotly.js (api.render_figure)

def _panel_title(text, x):
    return {"text": f"<b>{text}</b>", "x": x, "y": 1.0, "xref": "paper", "yref": "paper",
            "xanchor": "center", "yanchor": "bottom", "showarrow": False, "yshift": 26}


def _log_ticks(low, high):
    """A log axis with 1-2-5 labels only."""
    ticks = [f * 10.0 ** e for e in range(math.floor(math.log10(low)), math.ceil(math.log10(high)) + 1)
             for f in (1, 2, 5)]
    if math.log10(high / low) > 2.5:
        ticks = ticks[::3]
    return {"type": "log", "tickvals": ticks, "ticktext": [f"{t:g}" for t in ticks]}


def fig_hydrograph(s):
    """The lower part of the hydrograph, what is missing below the threshold in red."""
    xs = [d.isoformat() for d in s["dates"]]
    thr = s["threshold"]
    data = [
        {"type": "scatter", "x": xs, "y": s["values"], "mode": "lines", "name": "discharge",
         "line": {"color": LIGHT_BLUE, "width": 1}},
        {"type": "scatter", "x": [xs[0], xs[-1]], "y": [thr, thr], "mode": "lines",
         "name": f"Q{THRESHOLD} = {num(thr)} m³/s", "line": {"color": RED, "width": 1.2}},
        {"type": "scatter", "x": xs, "y": [None if v is None else min(v, thr) for v in s["values"]],
         "mode": "lines", "line": {"width": 1, "color": RED}, "fill": "tonexty",
         "fillcolor": "rgba(192,57,43,0.8)", "name": "below the threshold"},
    ]
    top = max(1.6 * s["percentiles"][50], 2 * thr) or s["sorted"][-1]
    return {"data": data, "layout": tools.layout(300, yaxis=tools.axis(
        title={"text": "Discharge (m³/s)"}, range=[0, top]))}


def fig_minima_frequency(s):
    """Left the annual 7-day minima, right their return periods with the fitted curve."""
    years = s["years"]
    x = [y["label"] for y in years]
    flows = [y["min"][7] for y in years]
    data = [{"type": "bar", "x": x, "y": flows, "marker": {"color": LIGHT_BLUE},
             "name": "lowest 7-day flow"},
            {"type": "scatter", "x": x, "y": [s["mam"][7]] * len(x), "mode": "lines",
             "name": "mean (MAM7)", "line": {"color": BLUE, "width": 1.5, "dash": "dash"}}]
    if s["trend"] and s["trend"]["p"] < 0.05:
        t = s["trend"]
        data.append({"type": "scatter", "x": x, "mode": "lines", "name": "trend",
                     "y": [t["middle"] + t["slope"] * y["year"] for y in years],
                     "line": {"color": ORANGE, "width": 2}})
    right = {"xaxis": "x2", "yaxis": "y2"}
    n = len(flows)
    data.append({"type": "scatter", "mode": "markers", "name": "years", "showlegend": False,
                 "x": [(n + 1) / (k + 1) for k in range(n)], "y": sorted(flows),
                 "marker": {"color": BLUE, "size": 6}, **right})
    if s["frequency"]:
        periods = [1.05 * (max(n + 1, 20) / 1.05) ** (k / 40) for k in range(41)]
        curve = [(t, low_flow_quantile(flows, t)) for t in periods]
        curve = [(t, q) for t, q in curve if q is not None]
        known = [(t, *s["frequency"][t]) for t in sorted(s["frequency"])]
        data += [
            {"type": "scatter", "mode": "lines", "showlegend": False, "name": "fitted",
             "x": [t for t, _q in curve], "y": [q for _t, q in curve],
             "line": {"color": ORANGE, "width": 2}, **right},
            {"type": "scatter", "mode": "markers", "showlegend": False, "name": "7QT",
             "x": [k[0] for k in known], "y": [k[1] for k in known],
             "marker": {"color": ORANGE, "size": 8, "symbol": "diamond"},
             "error_y": {"type": "data", "symmetric": False, "color": ORANGE, "thickness": 1.2,
                         "array": [max(k[3] - k[1], 0) for k in known],
                         "arrayminus": [max(k[1] - k[2], 0) for k in known]}, **right}]
    ticks = [1, 2, 5, 10, 20, 50, 100]
    layout = tools.layout(
        320, margin={"l": 70, "r": 20, "t": 60, "b": 60}, bargap=0.25,
        xaxis=tools.axis(domain=[0, 0.46], type="category", showgrid=False, nticks=12),
        yaxis=tools.axis(title={"text": "Discharge (m³/s)"}, rangemode="tozero"),
        xaxis2=tools.axis(domain=[0.56, 1], anchor="y2", type="log", tickvals=ticks,
                          ticktext=[str(t) for t in ticks],
                          title={"text": "Return period (years)"}),
        yaxis2=tools.axis(anchor="x2", rangemode="tozero"),
        annotations=[_panel_title("Lowest 7-day flow of every year", 0.23),
                     _panel_title("How rare is it?", 0.78)])
    return {"data": data, "layout": layout}


def fig_duration_season(s):
    """Left the flow duration curve with the percentiles, right the months of the low flows."""
    known = s["sorted"][::-1]
    n = len(known)
    picks = sorted({int(k * (n - 1) / 1000) for k in range(1001)})
    positive = known[-1] > 0
    data = [{"type": "scatter", "mode": "lines", "name": "flow duration", "showlegend": False,
             "x": [(k + 1) / (n + 1) * 100 for k in picks], "y": [known[k] for k in picks],
             "line": {"color": BLUE, "width": 2}},
            {"type": "scatter", "mode": "markers+text", "showlegend": False,
             "x": [p for p in PERCENTILES if p >= 70],
             "y": [s["percentiles"][p] for p in PERCENTILES if p >= 70],
             "text": [f"Q{p}" for p in PERCENTILES if p >= 70], "textposition": "top right",
             "textfont": {"size": 11}, "cliponaxis": False,
             "marker": {"color": RED, "size": 6}}]
    total = sum(s["low_days"]) or 1
    data.append({"type": "bar", "x": MONTHS, "y": [d / total * 100 for d in s["low_days"]],
                 "marker": {"color": RED, "opacity": 0.75}, "showlegend": False,
                 "xaxis": "x2", "yaxis": "y2"})
    layout = tools.layout(
        310, margin={"l": 70, "r": 20, "t": 60, "b": 55},
        xaxis=tools.axis(domain=[0, 0.44], range=[0, 104],
                         title={"text": "Time the flow is exceeded (%)"}),
        yaxis=tools.axis(title={"text": "Discharge (m³/s)"},
                         **(_log_ticks(known[-1], known[0]) if positive else {})),
        xaxis2=tools.axis(domain=[0.56, 1], anchor="y2", showgrid=False),
        yaxis2=tools.axis(anchor="x2", rangemode="tozero",
                          title={"text": "Share of the low-flow days (%)"}),
        annotations=[_panel_title("Flow duration curve", 0.22),
                     _panel_title(f"When the flow is below Q{THRESHOLD}", 0.78)])
    return {"data": data, "layout": layout}


# --------------------------------------------------------------------------- the document

def build_docx(state, name, stations, draw):
    """The report as the bytes of a .docx; ``draw(figure dict)`` -> PNG bytes."""
    doc = tools.Docx(footer="CWatM low flow analysis")
    title = state.get("title") or os.path.basename(state.get("settings_file") or "")
    doc.paragraph("Low flow analysis", style="Title")
    doc.paragraph(title or "Community Water Model", style="Subtitle")
    first, last = stations[0]["dates"][0], stations[0]["dates"][-1]
    doc.paragraph(f"Created on {datetime.datetime.now():%d %B %Y, %H:%M} with the CWatM GUI "
                  f"{state.get('gui_version') or ''} from {name} (daily discharge, {day(first)} "
                  f"to {day(last)}).", style="Small")
    doc.heading("1  All stations", 1)
    _overview(doc, stations)
    for k, s in enumerate(stations[:MAX_STATIONS]):
        _station(doc, s, k + 2, draw)
    if len(stations) > MAX_STATIONS:
        doc.paragraph(f"{len(stations) - MAX_STATIONS} more station(s) are only in the table of "
                      "all stations.", style="Note")
    _methods(doc, min(len(stations), MAX_STATIONS) + 2)
    return doc.save(title=f"Low flow analysis - {title}")


def _overview(doc, stations):
    doc.table(["Station", "Mean", "Q90", "Q95", "MAM7", "7Q2", "7Q10", "Droughts per year",
               "Longest (days)"],
              [[s["name"], num(s["mean"]), num(s["percentiles"][90]), num(s["percentiles"][95]),
                num(s["mam"][7]), flow_of(s, 2), flow_of(s, 10), f"{droughts_per_year(s):.1f}",
                longest(s)] for s in stations],
              widths=[3.4, 1.7, 1.7, 1.7, 1.7, 1.7, 1.7, 1.8, 1.6], align="lrrrrrrrr", font_pt=8.5,
              caption="Low flows of all stations in m³/s. MAM7 = mean of the lowest 7-day flow of "
                      "every year; 7Q10 = lowest 7-day flow reached in one year out of ten. "
                      "* = return period longer than the series.")


def _station(doc, s, number, draw):
    where = f" (lon {s['lon']}, lat {s['lat']})" if s["lon"] else ""
    doc.heading(f"{number}  Station {s['name']}{where}", 1)
    doc.paragraph(summary(s))
    for note in notes(s):
        doc.paragraph(note, style="Note")

    doc.heading("Low-flow values", 2)
    left = [(f"Q{p}", num(s["percentiles"][p]), percent(s["percentiles"][p], s["mean"]))
            for p in PERCENTILES]
    right = [(f"MAM{n} (lowest {n}-day flow, mean of the years)" if n > 1 else
              "MAM1 (lowest day, mean of the years)", num(s["mam"][n]),
              percent(s["mam"][n], s["mean"])) for n in WINDOWS]
    doc.table(["Value", "m³/s", "of the mean flow"], left + right, widths=[9.0, 4.0, 4.0],
              align="lrr", font_pt=9,
              caption="Percentiles of the flow duration curve (Q95 = exceeded on 95 % of the days) "
                      "and mean annual minima.")
    starts = calendar.month_name[s["start_month"]]
    doc.table(["Property", "Value"], [
        ("Baseflow index (0 = flashy, 1 = steady)", "-" if s["bfi"] is None else f"{s['bfi']:.2f}"),
        ("Q95 / Q50", "-" if not s["percentiles"][50]
         else f"{s['percentiles'][95] / s['percentiles'][50]:.2f}"),
        ("Low-flow year starts in", f"{starts} ({len(s['years'])} complete years)"),
        ("Trend of the lowest 7-day flow", trend_text(s) + (
            f" (p = {s['trend']['p']:.2f})" if s["trend"] else " (too few years)")),
        ("Days without flow", f"{s['zero_days']:,}")], widths=[9.0, 8.0], align="ll", font_pt=9,
        caption="Character of the low flows.")
    doc.image(draw(fig_duration_season(s)), tools.FIG_WIDTH_CM,
              f"Flow duration curve, and the months of the days below Q{THRESHOLD}.")

    if s["years"]:
        doc.heading("Annual minima and return periods", 2)
        doc.image(draw(fig_minima_frequency(s)), tools.FIG_WIDTH_CM,
                  "Lowest 7-day flow of every low-flow year"
                  + (", and the return period with the fitted log-Pearson III curve (bars: 90 % "
                     "range)." if s["frequency"] else ", and its return period."))
    if s["frequency"]:
        doc.table(["Low flow", "Return period", "m³/s", "90 % range (m³/s)"],
                  [(f"7Q{t}", f"{t} years", flow_of(s, t), f"{num(lo)} - {num(hi)}")
                   for t, (_q, lo, hi) in sorted(s["frequency"].items())],
                  widths=[3.5, 4.0, 4.0, 5.5], align="llrr", font_pt=9,
                  caption="Lowest 7-day flow by return period"
                          + (" (* = longer than the series: an extrapolation)."
                             if max(s["frequency"]) > len(s["years"]) else "."))

    if s["threshold"] <= 0:
        return
    doc.heading("Droughts", 2)
    events = s["events"]
    doc.paragraph(f"A drought is a period of at least {MIN_DAYS} days below Q{THRESHOLD} = "
                  f"{num(s['threshold'])} m³/s; there were {len(events)} of them, "
                  f"{droughts_per_year(s):.1f} per year"
                  + (f", with a mean length of {sum(e['days'] for e in events) / len(events):.0f} "
                     "days." if events else "."))
    doc.image(draw(fig_hydrograph(s)), tools.FIG_WIDTH_CM,
              f"The lower part of the discharge; the water missing below Q{THRESHOLD} in red.")
    if events:
        worst = sorted(events, key=lambda e: -e["deficit"])[:MAX_EVENTS]
        doc.table(["Rank", "Start", "End", "Days", "Missing water (million m³)", "Lowest (m³/s)"],
                  [(k + 1, day(e["start"]), day(e["end"]), e["days"], num(e["deficit"] / 1e6),
                    num(e["lowest"])) for k, e in enumerate(worst)],
                  widths=[1.4, 3.2, 3.2, 1.8, 4.4, 3.0], align="lllrrr", font_pt=9,
                  caption=f"The {len(worst)} largest droughts by missing water below Q{THRESHOLD}.")


def _methods(doc, number):
    doc.heading(f"{number}  How it was calculated", 1)
    for text in (
        "**Low-flow year**: starts in the month with the highest mean flow of the station, so that a "
        f"low-flow season is not cut in two. Only years with at least {MIN_YEAR_DAYS} days count.",
        "**Return periods (7Q2, 7Q10, ...)**: log-Pearson III distribution fitted by moments to the "
        "lowest 7-day flow of every year; years without flow are included by conditional "
        f"probability. The 90 % range comes from {BOOTSTRAP} bootstrap samples; it shows the "
        "uncertainty of a short series, not the error of the model.",
        f"**Droughts**: fixed threshold Q{THRESHOLD}; droughts at most {POOL_DAYS} days apart are "
        f"counted as one, those shorter than {MIN_DAYS} days are left out.",
        "**Baseflow index**: smoothed minima of 5-day blocks (UK Institute of Hydrology).",
        "**Trend**: Sen's slope of the lowest 7-day flow of every year; it is named only when the "
        "Mann-Kendall test gives p < 0.05."):
        doc.rich(text, style="ListBullet", bullet=True)
    doc.paragraph("These are simulated flows: compare them with observations before you use them "
                  "for a decision. Computed by the Low flow analysis plugin of the CWatM GUI. "
                  "CWatM - Community Water Model, IIASA (cwatm.iiasa.ac.at).", style="Small")
