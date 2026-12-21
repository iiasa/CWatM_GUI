"""Map animator - a pulsing river map of a CWatM discharge NetCDF (after mapped.earth's
River Pulse).

The **Plugins ▸ Map animator** menu lists every ``discharge*.nc`` in PathOut (refreshed
when settings are loaded or saved and after every run). A click

1. reads the file (``discharge``, or the first ``time × y × x`` variable) - the long-term
   mean of every cell first, then the full series of the river cells only;
2. finds each cell's **downstream** neighbour - from the settings' ``Ldd`` when it is on
   the same grid, else from the discharge itself (the neighbour with the largest mean that
   is larger than the cell's own);
3. turns each day into the **percentile** of that day's discharge in the cell's own series
   (ties count half) and into the ratio day / long-term mean (the pulse);
4. writes ``<file>_animation.html`` next to the NetCDF - one self-contained page, no
   network - and opens it in the desktop's web browser (``open_viewer("browser")``).

The page shows the map tilted in 3D and draws every river cell as a line to its
downstream cell: the ribbon **width** follows the long-term mean and pulses with the
day's discharge, a **wall** on it rises with the day's discharge, and the **colour** is the
percentile on River Pulse's verdigris ramp (dry = brick red, normal = pale, wet = deep
teal). Drag turns and tilts, the wheel zooms (all in ``animator.html``).

Reading: this built-in plugin runs inside the GUI process, so it opens the NetCDF itself
(``read_output`` returns only a summary of a NetCDF) and holds the GUI's ``NETCDF_LOCK``
while it reads - HDF5 is not thread-safe. Permissions: ``read_settings`` (Title, Ldd,
working dir) and ``read_outputs`` (list PathOut, open the page). The page is the only
file it writes, inside PathOut.

``prepare`` (the numbers) and ``render_html`` (the page) are plain Python without the
``api``, so they can be tested on their own.
"""

import base64
import contextlib
import json
import math
import os
import zlib

from cwatm_plugin import PluginError

PATTERN = "discharge*.nc"
TITLE = "Map animator"
MAX_CELLS = 12000            # river cells sent to the page (the largest by mean)
MIN_SHARE = 1e-4             # ...and only those with a mean >= this share of the largest
CELL_FRAMES = 12_000_000     # budget: cells x frames in the page
MAX_FRAMES = 2000            # at most this many frames (time steps are thinned beyond)
READ_CHUNK = 64              # time steps read at once
HERE = os.path.dirname(os.path.abspath(__file__))

_items = []                  # the file items currently in the menu


# --------------------------------------------------------------------------- menu

def start(api):
    refresh_menu(api)
    for event in ("settings_loaded", "settings_saved", "run_finished"):
        api.on(event, lambda data: refresh_menu(api))


def stop():
    pass


def refresh_menu(api):
    for item_id in _items:
        with contextlib.suppress(PluginError):     # already gone: nothing to remove
            api.remove_item(item_id)
    _items.clear()
    try:
        files = [f for f in api.list_pathout(pattern=PATTERN)["files"] if not f["folder"]]
    except PluginError:
        files = []
    if not files:
        api.add_menu_item("none", "No discharge*.nc in PathOut", on_click=explain_missing,
                          tooltip="Add OUT_MAP_Daily = discharge to [OUTPUT] and run CWatM")
        _items.append("none")
        return
    for n, f in enumerate(sorted(files, key=lambda f: f["name"].lower())):
        item_id = f"file_{n}"
        api.add_menu_item(item_id, f"Animate {f['name']}",
                          on_click=lambda a, name=f["name"]: animate(a, name),
                          tooltip="A pulsing river map in your web browser")
        _items.append(item_id)


def explain_missing(api):
    api.show_message("There is no discharge*.nc in PathOut.\n\nAdd for example\n"
                     "    OUT_MAP_Daily = discharge\nor\n    OUT_MAP_MonthAvg = discharge\n"
                     "to [OUTPUT], run CWatM, and the file appears in this menu.",
                     title=TITLE)


# --------------------------------------------------------------------------- the action

def animate(api, name):
    try:
        state = api.get_state()
        folder = api.list_pathout(pattern=name)["folder"]
    except PluginError as exc:
        api.show_message(f"PathOut could not be read: {exc.message or exc.code}",
                         title=TITLE, level="warning")
        return
    base = state.get("working_dir") or ""
    if not os.path.isabs(folder):
        folder = os.path.join(base, folder)
    nc_path = os.path.normpath(os.path.join(folder, name))
    api.log(f"Map animator: reading {name} ...")
    try:
        payload = prepare(nc_path, ldd_path=_ldd_path(api, base),
                          title=state.get("title") or "", lock=_netcdf_lock(),
                          log=api.log)
    except Exception as exc:       # any reading/shape problem is the user's message
        api.show_message(f"{name} could not be animated:\n{exc}", title=TITLE,
                         level="warning")
        return
    out_name = os.path.splitext(name)[0] + "_animation.html"
    with open(os.path.join(folder, out_name), "w", encoding="utf-8") as fh:
        fh.write(render_html(payload))
    api.log(f"Map animator: {out_name} written ({payload['n_cells']} river cells, "
            f"{payload['n_frames']} frames) - opening it in the web browser")
    api.open_viewer("browser", out_name)


def _ldd_path(api, base):
    try:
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

def prepare(nc_path, ldd_path=None, title="", lock=None, log=None):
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
    note(f"Map animator: {n} river cells, {T} time steps"
         + (f" (every {stride}. shown)" if stride > 1 else ""))
    series = read_cells(nc_path, grid["var"], rows, cols, lock)          # (T, n)
    drow, dcol, source = downstream(mean, rows, cols, grid, ldd_path, lock)
    note(f"Map animator: river network from {source}")
    pct = percentiles(series)                                           # (T, n) uint8
    rel = relative_codes(series, mean.ravel()[flat])                    # (T, n) uint8
    frames = np.arange(0, T, stride)
    outlet = 0                                                          # largest mean
    q_out = series[frames, outlet]
    dates = [grid["dates"][i] for i in frames]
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
