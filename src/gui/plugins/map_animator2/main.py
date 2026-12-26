"""Map animator2 - the Map animator (a pulsing 3D river map of a CWatM discharge NetCDF)
with a second NetCDF, e.g. ``precipitation_sn_daily.nc``, shown flat on the ground below it.

Everything of the plugin *Map animator* is here too (its docstring explains the river map:
long-term mean, percentiles, downstream network, the tilted view). On top:

- **Animate a discharge NetCDF...** asks for two files (``api.choose_file``): the discharge
  (daily or monthly - the page follows the file) and the precipitation; Cancel at the second
  one shows the plain river map. The files may lie anywhere; title and Ldd come from the
  discharge file itself (``run_info``), so no settings need to be loaded.
- ``prepare_layer`` brings it from **metres per day** (CWatM's unit) to mm/day, to the **time
  steps** of the animation (matched by date; days are averaged for a monthly discharge) and
  to the **basin** of the discharge file (the nearest layer cell for every discharge cell,
  so the two grids may differ).
- the page paints it in 2D on the ground, light grey (0 mm) to blue (100 mm a day and more),
  and draws the 3D rivers over it. A cell that stays below ``DRY_MM`` for more than 5 days
  turns yellow, stronger the longer the dry spell (counted on every day of a daily file,
  also the days a long animation skips).
- **monthly averages** (``..._monthavg.nc``) work for either file or both: the months are
  matched, the page uses finer colour classes (a monthly mean seldom passes 10 mm/day) and
  the yellow counts the months in a row below ``DRY_MM``.

The code is a copy, not an import: plugins cannot import each other. The page is written as
``<file>_animation2.html`` next to the discharge NetCDF, the only file the plugin writes.
Permissions: ``read_settings`` and ``read_outputs``.
"""

import base64
import contextlib
import json
import math
import os
import re
import zlib

from cwatm_plugin import PluginError

TITLE = "Map animator2"
MAX_CELLS = 12000            # river cells sent to the page (the largest by mean)
MIN_SHARE = 1e-4             # ...and only those with a mean >= this share of the largest
CELL_FRAMES = 12_000_000     # budget: cells x frames in the page
MAX_FRAMES = 2000            # at most this many frames (time steps are thinned beyond)
READ_CHUNK = 64              # time steps read at once
LAYER_VALUES = 24_000_000    # budget: cells x time steps of the 2nd layer in the page
LAYER_MAX = 100.0            # mm/day drawn in full blue
TO_MM = 1000.0               # the 2nd NetCDF is in metres per day, shown in mm/day
DRY_MM = 0.5                 # a day below this is dry (the page's first class, RAIN_BOUNDS)
DRY_LOOKBACK = 100           # days read before the first frame, so a dry spell is counted whole
LAYER_NONE = 255             # the byte for "no value"
NC_FILTER = "NetCDF files (*.nc *.nc4)"
HERE = os.path.dirname(os.path.abspath(__file__))

DRY_CODE = math.ceil(254 * math.sqrt(DRY_MM / LAYER_MAX))   # the first byte that is not dry


# --------------------------------------------------------------------------- menu

def start(api):
    api.add_menu_item("animate", "Animate a discharge NetCDF…", on_click=choose_and_animate,
                      tooltip="Asks for a discharge NetCDF (daily or monthly), then for a "
                              "precipitation NetCDF - Cancel there shows the rivers only")


def stop():
    pass


def choose_and_animate(api):
    nc_path = api.choose_file(title="1. Discharge NetCDF (daily or monthly)",
                              file_filter=NC_FILTER)
    if not nc_path:
        return
    layer_path = api.choose_file(title="2. Precipitation NetCDF (Cancel = without "
                                       "precipitation)",
                                 file_filter=NC_FILTER, folder=os.path.dirname(nc_path))
    animate(api, os.path.normpath(nc_path),
            os.path.normpath(layer_path) if layer_path else None)


# --------------------------------------------------------------------------- the action

def animate(api, nc_path, layer_path=None):
    name = os.path.basename(nc_path)
    api.log(f"Map animator2: reading {name}"
            + (f" and {os.path.basename(layer_path)}" if layer_path else "") + " ...")
    page = os.path.splitext(nc_path)[0] + "_animation2.html"
    try:
        lock = _netcdf_lock()
        title, ldd_path = run_info(nc_path, lock)
        payload = prepare(nc_path, ldd_path=ldd_path or _ldd_path(api), title=title,
                          lock=lock, log=api.log, layer_path=layer_path)
        try:                      # the page's mp4 is saved through the GUI, in this folder
            payload["saver"] = api.save_address(os.path.dirname(nc_path))
        except PluginError:
            payload["saver"] = ""
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(render_html(payload))
    except Exception as exc:       # any reading/shape/writing problem is the user's message
        api.show_message(f"{name} could not be animated:\n{exc}", title=TITLE,
                         level="warning")
        return
    api.log(f"Map animator2: {page} written ({payload['n_cells']} river cells, "
            f"{payload['n_frames']} {'months' if payload['monthly'] else 'frames'}) - "
            "opening it in the web browser")
    api.open_viewer("browser", page)


def run_info(nc_path, lock):
    """``(title, Ldd path or None)`` of the run that wrote the file: CWatM stores the title,
    the settings file's path and its whole text in every NetCDF."""
    import netCDF4
    with lock:
        ds = netCDF4.Dataset(nc_path)
        try:
            title, where, text = (str(getattr(ds, a, "") or "") for a in
                                  ("title", "settingsfile", "version_settingsfile"))
        finally:
            ds.close()
    folder = os.path.dirname(re.split(r":\s", where, maxsplit=1)[0])
    ldd = _stored_value(text, "ldd")
    if not ldd:
        return title.strip(), None
    path = os.path.normpath(ldd if os.path.isabs(ldd) else os.path.join(folder, ldd))
    return title.strip(), path if os.path.isfile(path) else None


def _stored_value(text, key):
    """The value of `key` in a settings text with its ``$(KEY)`` / ``$(SECTION:KEY)``
    replaced, or "" when it is not there or cannot be resolved."""
    values, section = {}, ""
    for line in text.splitlines():
        line = line.strip()
        head = re.match(r"\[(.+?)\]", line)
        if head:
            section = head.group(1).strip().lower()
        elif "=" in line and line[0] not in "#;":
            name, value = line.split("=", 1)
            values[(section, name.strip().lower())] = re.split(r"\s[#;]", value)[0].strip()

    def find(name, sec=None):
        return next((v for (s, k), v in values.items()
                     if k == name.strip().lower() and sec in (None, s)), "")

    value = find(key)
    for _ in range(10):
        ref = re.search(r"\$\((?:([^():]+):)?([^():]+)\)", value)
        if not ref:
            return value
        sec = ref.group(1).strip().lower() if ref.group(1) else None
        value = value[:ref.start()] + find(ref.group(2), sec) + value[ref.end():]
    return ""


def _ldd_path(api):
    """The Ldd of the settings loaded in the GUI, for a file that does not name its own."""
    try:
        base = api.get_state().get("working_dir") or ""
        found = api.get_value("Ldd")
    except PluginError:
        return None
    if isinstance(found, list):
        found = found[-1] if found else {}
    path = found.get("resolved") or found.get("value")
    if not path:
        return None
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(base, path))


def _netcdf_lock():
    """The GUI's NetCDF lock when the plugin runs inside the GUI, else a no-op."""
    try:
        from src.gui.utils.netcdf_lock import NETCDF_LOCK
        return NETCDF_LOCK
    except ImportError:
        return contextlib.nullcontext()


# --------------------------------------------------------------------------- the numbers

def prepare(nc_path, ldd_path=None, title="", lock=None, log=None, layer_path=None):
    """Everything the page needs, as a JSON-able dict."""
    import numpy as np
    lock = lock or contextlib.nullcontext()
    note = log or (lambda text: None)
    grid = read_grid(nc_path, lock)
    T, ny, nx = grid["shape"]
    if T < 2:
        raise ValueError("the file has only one time step - nothing to animate")
    mean = grid["mean"]
    valid = np.isfinite(mean) & (mean > 0)
    if not valid.any():
        raise ValueError("the file holds no discharge above 0")
    top = float(mean[valid].max())
    flat = np.flatnonzero(valid.ravel() & (mean.ravel() >= top * MIN_SHARE))
    flat = flat[np.argsort(-mean.ravel()[flat], kind="stable")][:MAX_CELLS]
    rows, cols = np.unravel_index(flat, (ny, nx))
    n = len(flat)
    stride = max(1, math.ceil(T * n / CELL_FRAMES), math.ceil(T / MAX_FRAMES))
    note(f"Map animator2: {n} river cells, {T} time steps"
         + (f" (every {stride}. shown)" if stride > 1 else ""))
    series = read_cells(nc_path, grid["var"], rows, cols, lock)          # (T, n)
    drow, dcol, source = downstream(mean, rows, cols, grid, ldd_path, lock)
    note(f"Map animator2: river network from {source}")
    pct = percentiles(series)                                           # (T, n) uint8
    rel = relative_codes(series, mean.ravel()[flat])                    # (T, n) uint8
    frames = np.arange(0, T, stride)
    outlet = 0                                                          # largest mean
    q_out = series[:, outlet]                    # the chart: every time step, not only the frames
    dates = [grid["dates"][i] for i in frames]
    layer = None
    if layer_path:
        layer = prepare_layer(layer_path, grid, valid, dates, lock, note)
    return {
        "title": title, "file": os.path.basename(nc_path), "var": grid["var"],
        "unit": grid["unit"] or "m3/s", "latlon": grid["latlon"],
        "x": [float(v) for v in grid["x"]], "y": [float(v) for v in grid["y"]],
        "nx": nx, "ny": ny, "n_cells": n, "n_frames": len(frames), "stride": stride,
        "n_steps": T, "monthly": grid["monthly"], "dates": dates,
        "network": source,
        "row": rows.tolist(), "col": cols.tolist(),
        "drow": drow.tolist(), "dcol": dcol.tolist(),
        "mean": [round(float(v), 4) for v in mean.ravel()[flat]],
        "mask": _pack(valid.astype(np.uint8)),
        "pct": _pack(pct[frames]), "rel": _pack(rel[frames]),
        "outlet_q": [None if not np.isfinite(v) else round(float(v), 4) for v in q_out],
        "layer": layer,
    }


def _pack(array):
    import numpy as np
    raw = np.ascontiguousarray(array, dtype=np.uint8).tobytes()
    return base64.b64encode(zlib.compress(raw, 6)).decode("ascii")


def _block(var, t0, dtype):
    """Time steps ``t0 .. t0+READ_CHUNK`` of `var` as a plain array, NaN where there is
    no value (faster than netCDF4's masked arrays)."""
    import numpy as np
    block = np.asarray(var[t0:t0 + READ_CHUNK], dtype=dtype)
    fill = getattr(var, "_FillValue", None)
    if fill is not None:
        block[block == np.asarray(fill, dtype=dtype)] = np.nan
    block[np.abs(block) > 1e15] = np.nan               # CWatM's 1e20 / netCDF's fill
    return block


def _names(var):
    """(time, y, x) dimension names of a 3-D variable."""
    if len(var.dimensions) != 3:
        raise ValueError(f"'{var.name}' is not a time x y x x map")
    return var.dimensions


def read_grid(nc_path, lock):
    """Coordinates, dates and the long-term mean of every cell (read in time chunks)."""
    import netCDF4
    import numpy as np
    with lock:
        ds = netCDF4.Dataset(nc_path)
        try:
            var = ds.variables.get("discharge")
            if var is None or len(var.dimensions) != 3:
                var = next((v for v in ds.variables.values() if len(v.dimensions) == 3),
                           None)
            if var is None:
                raise ValueError("no time x y x x variable in the file")
            tname, yname, xname = _names(var)
            x = np.asarray(ds.variables[xname][:], dtype=float)
            y = np.asarray(ds.variables[yname][:], dtype=float)
            T = var.shape[0]
            var.set_auto_mask(False)
            total = np.zeros(var.shape[1:], dtype=np.float64)
            count = np.zeros(var.shape[1:], dtype=np.int64)
            for t0 in range(0, T, READ_CHUNK):
                block = _block(var, t0, np.float32)
                ok = np.isfinite(block)
                total += np.where(ok, block, 0.0).sum(axis=0)
                count += ok.sum(axis=0)
            with np.errstate(invalid="ignore", divide="ignore"):
                mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
            dates, monthly = _dates(ds, tname, T)
            unit = getattr(var, "units", "")
            name = var.name
        finally:
            ds.close()
    latlon = xname.lower().startswith("lon") or yname.lower().startswith("lat")
    return {"var": name, "x": x, "y": y, "shape": (T,) + mean.shape, "mean": mean,
            "dates": dates, "monthly": monthly, "unit": unit, "latlon": latlon}


def _dates(ds, tname, T):
    """ISO dates of the time steps (``YYYY-MM`` for monthly files), and whether monthly."""
    import netCDF4
    tv = ds.variables.get(tname)
    try:
        times = netCDF4.num2date(tv[:], tv.units, getattr(tv, "calendar", "standard"))
        iso = [t.strftime("%Y-%m-%d") for t in times]
        if len(times) > 1:
            span = (times[-1] - times[0]).total_seconds() / 86400 / (len(times) - 1)
        else:
            span = 1
    except Exception:              # no usable time axis: number the steps
        return [str(i + 1) for i in range(T)], False
    monthly = 25 <= span <= 35
    return ([d[:7] for d in iso] if monthly else iso), monthly


def read_cells(nc_path, var_name, rows, cols, lock):
    """The full series of the chosen cells, ``(T, n)`` float32 (NaN = no value)."""
    import netCDF4
    import numpy as np
    with lock:
        ds = netCDF4.Dataset(nc_path)
        try:
            var = ds.variables[var_name]
            var.set_auto_mask(False)
            T = var.shape[0]
            out = np.empty((T, len(rows)), dtype=np.float32)
            for t0 in range(0, T, READ_CHUNK):
                block = _block(var, t0, np.float32)
                out[t0:t0 + block.shape[0]] = block[:, rows, cols]
        finally:
            ds.close()
    return out


def percentiles(series, block=1000):
    """Percentile 0-100 of each value in its own column, uint8: (values below + half the
    equal values) / values in the column. NaN = no value (0, and not counted)."""
    import numpy as np
    T, n = series.shape
    out = np.zeros((T, n), dtype=np.uint8)
    steps = np.arange(T)[:, None]
    for c0 in range(0, n, block):
        part = series[:, c0:c0 + block]
        ok = np.isfinite(part)
        vals = np.where(ok, part, np.inf)              # no value: sorted to the end
        order = np.argsort(vals, axis=0, kind="stable")
        srt = np.take_along_axis(vals, order, axis=0)
        first = np.ones(srt.shape, dtype=bool)
        first[1:] = srt[1:] != srt[:-1]
        start = np.maximum.accumulate(np.where(first, steps, 0), axis=0)
        last = np.ones(srt.shape, dtype=bool)
        last[:-1] = srt[:-1] != srt[1:]
        end = np.minimum.accumulate(np.where(last, steps, T - 1)[::-1], axis=0)[::-1]
        count = np.maximum(ok.sum(axis=0), 1)
        pct = (start + 0.5 * (end - start + 1)) * 100.0 / count
        back = np.empty_like(pct)
        np.put_along_axis(back, order, pct, axis=0)
        out[:, c0:c0 + block] = np.where(ok, np.rint(np.clip(back, 0, 100)), 0)
    return out


def relative_codes(series, means):
    """Day / long-term mean as a byte: 128 = the mean, 32 steps per doubling
    (1/16 x ... 16 x)."""
    import numpy as np
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = series / np.asarray(means, dtype=np.float32)[None, :]
        code = np.log2(np.clip(ratio, 1 / 16, 15.9)) * 32 + 128
    return np.nan_to_num(np.rint(code), nan=0).clip(0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- the 2nd layer

def prepare_layer(path, grid, valid, dates, lock, note):
    """The 2nd NetCDF for the page: ``cell`` = per grid cell the column of ``values`` + 1
    (0 = outside), ``step`` = per frame the row of ``values`` (-1 = no data), ``values`` =
    bytes on a square-root scale, 0 .. LAYER_MAX mm/day (LAYER_NONE = no value); ``mean`` =
    the basin mean of every time step of the discharge file, also of those between the frames."""
    import netCDF4
    import numpy as np
    name = os.path.basename(path)
    with lock:
        ds = netCDF4.Dataset(path)
        try:
            var = _layer_variable(ds, name)
            tname, yname, xname = var.dimensions
            if any(w in f"{name} {var.name}".lower() for w in ("monthtot", "annualtot")):
                raise ValueError(f"{name} holds totals of a month or year, not metres per day "
                                 "- please use the average (monthavg) file")
            for dim in (yname, xname):
                if dim not in ds.variables:
                    raise ValueError(f"{name}: no coordinates '{dim}'")
            ly = np.asarray(ds.variables[yname][:], dtype=float)
            lx = np.asarray(ds.variables[xname][:], dtype=float)
            if grid["latlon"] and lx.max() > 180:
                lx = (lx + 180) % 360 - 180
            ldates, _ = _dates(ds, tname, var.shape[0])
            keys, step, want = _match_dates(ldates, dates, grid["dates"], name)
            bar_keys, bar_step, bar_want = _match_dates(ldates, grid["dates"], grid["dates"], name)
            # the layer cell of every land cell of the discharge grid
            rows, cols = np.nonzero(valid)
            si = _nearest(ly, np.asarray(grid["y"]))[rows]
            sj = _nearest(lx, np.asarray(grid["x"]))[cols]
            hit = (si >= 0) & (sj >= 0)
            if not hit.any():
                raise ValueError(f"{name} does not cover the basin of the discharge file")
            group, n_groups, pair_group, pair_src, block = _groups(
                rows[hit], cols[hit], si[hit], sj[hit], len(lx), len(keys))
            pi, pj = pair_src // len(lx), pair_src % len(lx)
            r0, r1, c0, c1 = pi.min(), pi.max() + 1, pj.min(), pj.max() + 1
            starts = np.flatnonzero(np.r_[True, pair_group[1:] != pair_group[:-1]])
            # the basin mean (bars below the map) is weighted by the cells' area
            lat = np.asarray(grid["y"])[rows[hit]]
            area = np.cos(np.radians(lat)) if grid["latlon"] else np.ones(len(lat))
            weight = np.bincount(group, weights=area, minlength=n_groups)
            bar_sum, bar_weight = np.zeros(len(bar_keys)), np.zeros(len(bar_keys))
            total = np.zeros((len(keys), n_groups), dtype=np.float32)
            count = np.zeros((len(keys), n_groups), dtype=np.int32)
            used = np.flatnonzero(want >= 0)
            period = min(_resolution(ldates), _resolution(grid["dates"]))   # 7 = months
            daily = period == 10 and _is_daily(ldates)
            spell = np.zeros((len(keys), n_groups), dtype=np.uint8)
            run = np.zeros(n_groups, dtype=np.int32)           # dry days in a row, so far
            first = max(0, used[0] - DRY_LOOKBACK) if daily else used[0]
            bars = np.flatnonzero(bar_want >= 0)               # holds every step of `used`
            first, end = min(first, bars[0]), bars[-1] + 1
            for t0 in range(first, end, READ_CHUNK):
                t1 = min(t0 + READ_CHUNK, end)
                part = np.ma.filled(np.ma.asarray(var[t0:t1, r0:r1, c0:c1])
                                    .astype(np.float32), np.nan)
                part = part[:, pi - r0, pj - c0]
                part[np.abs(part) > 1e15] = np.nan
                part *= TO_MM
                ok = np.isfinite(part)
                sums = np.add.reduceat(np.where(ok, part, 0), starts, axis=1)
                nums = np.add.reduceat(ok.astype(np.int32), starts, axis=1)
                means = np.where(nums > 0, sums / np.maximum(nums, 1), np.nan)
                codes = layer_codes(means)
                here = bar_want[t0:t1]
                np.add.at(bar_sum, here[here >= 0], np.nansum(means * weight, axis=1)[here >= 0])
                np.add.at(bar_weight, here[here >= 0], ((nums > 0) * weight).sum(axis=1)[here >= 0])
                for k in range(t1 - t0):
                    run = np.where(codes[k] < DRY_CODE, run + 1, 0)    # no value ends it too
                    if want[t0 + k] >= 0:
                        spell[want[t0 + k]] = np.minimum(run, 255)
                        total[want[t0 + k]] += sums[k]
                        count[want[t0 + k]] += nums[k]
            var_name = var.name
        finally:
            ds.close()
    mm = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    if period == 7:
        spell = _dry_months(keys, layer_codes(mm))
    if not np.isfinite(mm).any():
        raise ValueError(f"{name} has no values in the basin")
    basin = bar_sum / np.where(bar_weight > 0, bar_weight, np.nan)
    cell = np.zeros(valid.shape, dtype="<u4")
    cell[rows[hit], cols[hit]] = group + 1
    missing = int((step < 0).sum())
    note(f"Map animator2: 2nd layer {name} ({var_name}), highest "
         f"{np.nanmax(mm):.1f} mm/day"
         + (f"; averaged over {block} x {block} cells" if block > 1 else "")
         + (f"; no data for {missing} of {len(step)} steps" if missing else ""))
    return {"file": name, "var": var_name.removesuffix("_monthavg"), "max": LAYER_MAX,
            "n": n_groups, "block": block, "step": step.tolist(),
            "cell": base64.b64encode(zlib.compress(cell.tobytes(), 6)).decode("ascii"),
            "mean": [None if s < 0 or not np.isfinite(basin[s]) else round(float(basin[s]), 2)
                     for s in bar_step],
            "values": _pack(layer_codes(mm)), "spell": _pack(spell) if daily or period == 7 else None,
            "period": "month" if period == 7 else "day"}


def _dry_months(keys, codes):
    """Per month (``YYYY-MM``, sorted) and value the months in a row below DRY_MM, itself
    included; a month without a value or a gap between the months starts again."""
    import numpy as np
    out = np.zeros(codes.shape, dtype=np.uint8)
    run, before = np.zeros(codes.shape[1], dtype=np.int32), None
    for k, key in enumerate(keys):
        number = int(key[:4]) * 12 + int(key[5:7])
        if before is not None and number != before + 1:
            run[:] = 0
        before = number
        run = np.where(codes[k] < DRY_CODE, run + 1, 0)
        out[k] = np.minimum(run, 255)
    return out


def _is_daily(dates):
    """Whether the steps are single days without gaps - only then dry days can be counted."""
    import datetime
    if _resolution(dates) != 10:
        return False
    try:
        first, last = (datetime.date.fromisoformat(d) for d in (dates[0], dates[-1]))
    except ValueError:                                 # a model calendar (30 February)
        return False
    return abs((last - first).days - (len(dates) - 1)) <= len(dates) // 365 + 1   # 365_day too


def layer_codes(mm):
    """mm/day as bytes: 254 * sqrt(mm / LAYER_MAX), so light rain keeps its detail."""
    import numpy as np
    ok = np.isfinite(mm)
    share = np.clip(np.where(ok, mm, 0) / LAYER_MAX, 0, 1)
    return np.where(ok, np.rint(254 * np.sqrt(share)), LAYER_NONE).astype(np.uint8)


def _layer_variable(ds, name):
    """The time x y x x variable of the 2nd file - one that is named like precipitation
    when there are several."""
    found = [v for v in ds.variables.values() if len(v.dimensions) == 3]
    if not found:
        raise ValueError(f"{name}: no time x y x x variable in the file")
    for v in found:
        if v.name.lower().startswith(("prec", "pr", "rain", "tp", "snow")):
            return v
    return found[0]


def _resolution(dates):
    """How many characters of the ISO dates tell the steps apart: 10 = day, 7 = month,
    4 = year; 0 = the steps are only numbered."""
    import datetime
    if "-" not in dates[0]:
        return 0
    if len(dates[0]) == 7:
        return 7
    if len(dates) > 1:
        try:
            first, last = (datetime.date.fromisoformat(d) for d in (dates[0], dates[-1]))
        except ValueError:                             # a model calendar (30 February)
            return 10
        if (last - first).days / (len(dates) - 1) > 350:
            return 4
    return 10


def _match_dates(ldates, frame_dates, all_dates, name):
    """``(keys, step, want)``: the periods to collect, per frame the index of its period (-1 =
    the layer has none), per layer step the index of the period it belongs to (-1 = unused).
    Two files with another time resolution meet at the coarser one."""
    import numpy as np
    a, b = _resolution(ldates), _resolution(all_dates)
    if not a or not b:
        if a != b or len(ldates) != len(all_dates):
            raise ValueError(f"{name} and the discharge file cannot be matched in time")
        size = None                                    # both only numbered: by number
    else:
        size = min(a, b)
    have = {d[:size] for d in ldates}
    keys = sorted({d[:size] for d in frame_dates} & have)
    if not keys:
        raise ValueError(f"{name} ({ldates[0]} - {ldates[-1]}) has no time step in the "
                         f"period of the discharge file ({all_dates[0]} - {all_dates[-1]})")
    index = {k: i for i, k in enumerate(keys)}
    step = np.array([index.get(d[:size], -1) for d in frame_dates])
    want = np.array([index.get(d[:size], -1) for d in ldates])
    return keys, step, want


def _nearest(src, want):
    """For each `want` coordinate the index of the `src` cell that holds it, -1 outside."""
    import numpy as np
    if len(src) < 2:
        raise ValueError("the 2nd NetCDF has only one row or column")
    order = np.argsort(src)
    ordered = src[order]
    pos = np.clip(np.searchsorted(ordered, want), 1, len(src) - 1)
    pos = np.where(want - ordered[pos - 1] <= ordered[pos] - want, pos - 1, pos)
    res = float(np.median(np.diff(ordered)))
    return np.where(np.abs(ordered[pos] - want) <= res * 0.51, order[pos], -1)


def _groups(rows, cols, si, sj, width, n_steps):
    """Which layer cells make up one value of the page. Normally each layer cell in the
    basin is one; when cells x steps go over LAYER_VALUES, blocks of discharge cells share
    the mean of their layer cells. ``(group of each land cell, number of groups, and the
    sorted unique (group, layer cell) pairs, block size)``."""
    import numpy as np
    src = si.astype(np.int64) * width + sj
    key, block = src, 1
    while True:
        names, group = np.unique(key, return_inverse=True)
        if len(names) == 1 or len(names) * n_steps <= LAYER_VALUES:
            break
        block += 1
        key = (rows // block).astype(np.int64) * (int(cols.max()) + 1) + cols // block
    group = group.reshape(-1)
    pairs = np.unique(np.stack([group, src]), axis=1)
    return group, len(names), pairs[0], pairs[1], block


# --------------------------------------------------------------------------- the network

# PCRaster ldd: 7 8 9 / 4 5 6 / 1 2 3 - (north, east) of the downstream neighbour
_LDD_STEP = {1: (-1, -1), 2: (-1, 0), 3: (-1, 1), 4: (0, -1), 5: (0, 0), 6: (0, 1),
             7: (1, -1), 8: (1, 0), 9: (1, 1)}


def downstream(mean, rows, cols, grid, ldd_path, lock):
    """``(drow, dcol, source)``: the row/column step from each chosen cell to its
    downstream neighbour in the output grid (0, 0 = an outlet)."""
    import numpy as np
    codes = None
    if ldd_path and os.path.isfile(ldd_path):
        try:
            codes = ldd_on_grid(ldd_path, grid["x"], grid["y"], lock)
        except Exception:         # a different grid / an unreadable map: infer instead
            codes = None
    if codes is not None:
        north = 1 if len(grid["y"]) < 2 or grid["y"][1] > grid["y"][0] else -1
        east = 1 if len(grid["x"]) < 2 or grid["x"][1] > grid["x"][0] else -1
        c = codes[rows, cols]
        drow = np.zeros(len(rows), dtype=np.int8)
        dcol = np.zeros(len(rows), dtype=np.int8)
        for code, (dn, de) in _LDD_STEP.items():
            hit = c == code
            drow[hit] = dn * north
            dcol[hit] = de * east
        return drow, dcol, "Ldd (" + os.path.basename(ldd_path) + ")"
    return (*steepest_ascent(mean, rows, cols), "the discharge (no matching Ldd)")


def steepest_ascent(mean, rows, cols):
    """Downstream = the neighbour with the largest mean that is larger than the cell's."""
    import numpy as np
    ny, nx = mean.shape
    filled = np.where(np.isfinite(mean), mean, -np.inf)
    pad = np.full((ny + 2, nx + 2), -np.inf)
    pad[1:-1, 1:-1] = filled
    best = filled[rows, cols].copy()
    drow = np.zeros(len(rows), dtype=np.int8)
    dcol = np.zeros(len(rows), dtype=np.int8)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            nb = pad[rows + 1 + dr, cols + 1 + dc]
            better = nb > best
            best = np.where(better, nb, best)
            drow[better] = dr
            dcol[better] = dc
    return drow, dcol


def ldd_on_grid(path, x, y, lock):
    """The Ldd codes on the output grid (``ny x nx`` int), or an exception when the Ldd
    is not on the same grid."""
    import numpy as np
    lx, ly, data = _read_ldd(path, lock)
    res = abs(x[1] - x[0]) if len(x) > 1 else abs(y[1] - y[0])
    lres = abs(lx[1] - lx[0])
    if not math.isclose(res, lres, rel_tol=0.01):
        raise ValueError("Ldd is on another resolution")

    def index(src, want):
        order = np.argsort(src)
        pos = np.clip(np.searchsorted(src[order], want), 1, len(src) - 1)
        left, right = order[pos - 1], order[pos]
        pick = np.where(np.abs(src[left] - want) <= np.abs(src[right] - want), left, right)
        if np.abs(src[pick] - want).max() > res * 0.25:
            raise ValueError("Ldd does not cover the output grid")
        return pick

    return np.nan_to_num(data[np.ix_(index(ly, y), index(lx, x))], nan=0).astype(int)


def _read_ldd(path, lock):
    import numpy as np
    if path.lower().endswith((".nc", ".nc4")):
        import netCDF4
        with lock:
            ds = netCDF4.Dataset(path)
            try:
                var = next(v for v in ds.variables.values() if len(v.dimensions) == 2)
                yname, xname = var.dimensions
                return (np.asarray(ds.variables[xname][:], dtype=float),
                        np.asarray(ds.variables[yname][:], dtype=float),
                        np.ma.filled(var[:].astype(float), np.nan))
            finally:
                ds.close()
    import rasterio
    with rasterio.open(path) as src:
        data = src.read(1, masked=True).astype(float).filled(np.nan)
        t = src.transform
        lx = t.c + t.a * (np.arange(src.width) + 0.5)
        ly = t.f + t.e * (np.arange(src.height) + 0.5)
    return lx, ly, data


# --------------------------------------------------------------------------- the page

def render_html(payload):
    with open(os.path.join(HERE, "animator.html"), encoding="utf-8") as fh:
        template = fh.read()
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    title = (payload.get("title") or payload["file"]).replace("&", "&amp;") \
        .replace("<", "&lt;").replace(">", "&gt;")
    return template.replace("/*__DATA__*/null", data).replace("__TITLE__", title)
