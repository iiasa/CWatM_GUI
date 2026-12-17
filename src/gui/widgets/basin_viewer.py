"""
Basin Viewer - Pure PySide6 Implementation
==========================================

A comprehensive basin data visualization tool using Qt's native rendering capabilities.
Displays NetCDF basin data with interactive zoom, pan, and overlay features.

Features:
- Native Qt painting (no matplotlib dependency)
- Mouse wheel and button zoom controls
- Click and drag panning
- UPS data visualization with viridis-like colormap
- Semi-transparent mask overlay in green
- Coordinate display on click
- Keyboard shortcuts
- Clean axis frame without gridlines

Author: CWatM GUI Team
"""

import os
import sys
import numpy as np
# xarray / rasterio are imported lazily at their call sites (§4.1, three sites:
# _load_netcdf_data, _load_mask_data's raster branch, build_mask_context's raster
# branch) - loading this module (which happens on every settings-file load, via the
# gauge-in-mask check) must not force the whole xarray/rasterio stack in just to
# define classes and helpers that may never touch a mask/basin file this session.
import configparser
import re
from typing import Optional, Tuple, Union

from src.gui.utils.window_geometry import GeometryMemoryMixin
from src.gui.utils import display_format
from src.gui.utils import theme

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QApplication, QMessageBox, QStackedWidget, QSlider, QComboBox
)
from PySide6.QtCore import (Qt, QPoint, Signal, QRect, QUrl, QByteArray, QBuffer, QObject,
                            Slot, QTimer, QFile, QIODevice)
from PySide6.QtGui import (
    QPainter, QWheelEvent, QKeyEvent, QMouseEvent,
    QColor, QBrush, QPen, QFont, QPixmap, QImage, QIcon
)

from src.gui.utils.gui_log import get_logger

log = get_logger("basin_viewer")

# Optional interactive OpenStreetMap view (Leaflet rendered in QtWebEngine)
try:
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebChannel import QWebChannel
    import folium
    _OSM_AVAILABLE = True
    _OSM_IMPORT_ERROR = ""

    class _MapBridge(QObject):
        """Exposed to the map's JavaScript for click + logging callbacks."""
        def __init__(self, click_cb, log_cb):
            super().__init__()
            self._click_cb = click_cb
            self._log_cb = log_cb

        @Slot(float, float)
        def click(self, lat, lon):
            self._click_cb(lat, lon)

        @Slot(str)
        def log(self, msg):
            self._log_cb(msg)

    class _MapPage(QWebEnginePage):
        """Web page that ignores TLS certificate errors so OpenStreetMap tiles load
        behind HTTPS-intercepting proxies (a common cause of blank tiles)."""
        def certificateError(self, error):
            try:
                error.acceptCertificate()
            except Exception:
                log.debug("certificateError: ignored", exc_info=True)
            return True

    from PySide6.QtWebEngineCore import (QWebEngineUrlScheme, QWebEngineUrlSchemeHandler,
                                         QWebEngineUrlRequestJob)

    # Custom "osmtile" scheme so map tiles are fetched with Python's network stack
    # (which works) instead of QtWebEngine/Chromium (which may be blocked by a proxy).
    # registerScheme must run before the QApplication is created - this module is
    # imported before that happens.
    try:
        _tile_scheme = QWebEngineUrlScheme(b"osmtile")
        _flags = (QWebEngineUrlScheme.Flag.SecureScheme
                  | QWebEngineUrlScheme.Flag.LocalAccessAllowed
                  | QWebEngineUrlScheme.Flag.CorsEnabled)
        # Qt >= 6.6: fetch()/XHR on a custom scheme needs FetchApiAllowed.
        # Leaflet loads tiles via <img> (no fetch), but MapLibre (Show Basin2)
        # fetches them - without this flag it dies with "Failed to fetch".
        _fetch_flag = getattr(QWebEngineUrlScheme.Flag, "FetchApiAllowed", None)
        if _fetch_flag is not None:
            _flags |= _fetch_flag
        _tile_scheme.setFlags(_flags)
        QWebEngineUrlScheme.registerScheme(_tile_scheme)
    except Exception:
        log.debug("certificateError: ignored", exc_info=True)

    # Selectable basemaps (all free, no API key). "Transport"/"Cycle" (Thunderforest)
    # need an API key and are intentionally omitted.
    _TILE_PROVIDERS = {
        "standard": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "hot": "https://a.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png",
        "topo": "https://a.tile.opentopomap.org/{z}/{x}/{y}.png",
        "cartolight": "https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        "cartovoyager": "https://a.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
    }

    class _TileSchemeHandler(QWebEngineUrlSchemeHandler):
        """Serve BOTH the map page and basemap tiles via Python (same origin, so a proxy
        that blocks Chromium's own network is bypassed and there is no cross-origin
        restriction between the page and the tiles). Tile URLs carry the provider:
        osmtile://tile/{provider}/{z}/{x}/{y}.png"""
        _session = None
        _logged = False

        def __init__(self):
            super().__init__()
            self._html = b""
            self._html2 = b""  # Show Basin2's Plotly/MapLibre page (osmtile://map2)
            self._pages = {}   # extra same-origin pages by host (e.g. NetCDF)

        def set_html(self, html):
            self._html = html.encode("utf-8") if isinstance(html, str) else html

        def set_html2(self, html):
            self._html2 = html.encode("utf-8") if isinstance(html, str) else html

        def set_page(self, name, html):
            """Register an extra page served at osmtile://<name>/ (same-origin as the
            tiles/WMS). Used by Analyse ▸ NetCDF."""
            self._pages[name] = html.encode("utf-8") if isinstance(html, str) else html

        def requestStarted(self, job):
            url = job.requestUrl()
            # The map pages themselves (served same-origin as the tiles, so no
            # cross-origin restriction applies to the tile fetches)
            host = url.host()
            if host in ("map", "map2") or host in self._pages:
                buf = QBuffer(job)
                buf.setData(QByteArray(self._html if host == "map"
                                       else self._html2 if host == "map2"
                                       else self._pages[host]))
                buf.open(QBuffer.ReadOnly)
                job.reply(b"text/html", buf)
                return
            import re as _re, os as _os
            # A WMS GetMap request (Show Basin2, EPSG:4326, and CWatM Academy's
            # outlet-picker map): osmtile://wms/service?<query>. The query
            # (LAYERS/BBOX/SRS/...) is forwarded verbatim to a real OSM WMS
            # endpoint - so an EPSG:4326 map gets a correctly-projected OSM basemap
            # (XYZ tiles are Web-Mercator and cannot align on a 4326 map). Fetched with
            # Python (proxy-proof) and cached by the query.
            if url.host() == "wms":
                import hashlib
                q = url.query()
                real = "https://ows.terrestris.de/osm/service?" + q
                # per-user cache, not the shared temp dir (security.md #2)
                from src.gui.utils.web_assets import user_cache_dir
                cache = user_cache_dir('wms')
                # md5 only names the cache file (not security) - same value as before
                fp = _os.path.join(cache, hashlib.md5(
                    q.encode("utf-8"), usedforsecurity=False).hexdigest() + ".png")
                try:
                    if not _os.path.exists(fp):
                        import requests
                        if _TileSchemeHandler._session is None:
                            sess = requests.Session()
                            sess.headers.update({"User-Agent": "CWatM-GUI/1.0 (basin viewer)"})
                            _TileSchemeHandler._session = sess
                        r = _TileSchemeHandler._session.get(real, timeout=15)
                        if r.status_code != 200 or "image" not in r.headers.get("content-type", ""):
                            job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
                            return
                        with open(fp, "wb") as f:
                            f.write(r.content)
                    buf = QBuffer(job)
                    buf.setData(QByteArray(open(fp, "rb").read()))
                    buf.open(QBuffer.ReadOnly)
                    job.reply(b"image/png", buf)
                except Exception as _e:
                    if not _TileSchemeHandler._logged:
                        _TileSchemeHandler._logged = True
                        print("WMS: fetch via Python FAILED: %s" % _e, file=sys.stderr)
                    try:
                        job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
                    except Exception:
                        log.debug("requestStarted: ignored", exc_info=True)
                return
            # A tile: osmtile://tile/{provider}/{z}/{x}/{y}.png
            m = _re.search(r'/tile/([^/]+)/(\d+)/(\d+)/(\d+)\.png', url.toString())
            if not m:
                job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
                return
            provider, z, x, y = m.groups()
            tmpl = _TILE_PROVIDERS.get(provider, _TILE_PROVIDERS["standard"])
            tile_url = tmpl.format(z=z, x=x, y=y)
            from src.gui.utils.web_assets import user_cache_dir
            cache = user_cache_dir('tiles')
            fp = _os.path.join(cache, "%s_%s_%s_%s.png" % (provider, z, x, y))
            try:
                if not _os.path.exists(fp):
                    import requests
                    if _TileSchemeHandler._session is None:
                        sess = requests.Session()
                        sess.headers.update({"User-Agent": "CWatM-GUI/1.0 (basin viewer)"})
                        _TileSchemeHandler._session = sess
                    r = _TileSchemeHandler._session.get(tile_url, timeout=12)
                    if r.status_code != 200:
                        job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
                        return
                    with open(fp, "wb") as f:
                        f.write(r.content)
                buf = QBuffer(job)
                buf.setData(QByteArray(open(fp, "rb").read()))
                buf.open(QBuffer.ReadOnly)
                job.reply(b"image/png", buf)
            except Exception as _e:
                if not _TileSchemeHandler._logged:
                    _TileSchemeHandler._logged = True
                    print("OSM: tile fetch via Python FAILED: %s" % _e, file=sys.stderr)
                try:
                    job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
                except Exception:
                    log.debug("requestStarted: ignored", exc_info=True)

    # A single, app-lifetime scheme handler. QWebEngineView uses the shared default
    # profile, so re-installing a per-window handler on the 2nd Show Basin was ignored
    # ("already registered") and left a dead handler -> blank map. Reuse one handler.
    _TILE_HANDLER_SINGLETON = None

    def _get_tile_handler():
        global _TILE_HANDLER_SINGLETON
        if _TILE_HANDLER_SINGLETON is None:
            _TILE_HANDLER_SINGLETON = _TileSchemeHandler()
        return _TILE_HANDLER_SINGLETON
except Exception as _osm_err:
    _OSM_AVAILABLE = False
    _OSM_IMPORT_ERROR = f"{type(_osm_err).__name__}: {_osm_err}"
    # not printed into the output box on every start: the map windows say so themselves
    # when opened, and gui.log keeps the cause (usually a missing folium / QtWebEngine)
    log.warning("OpenStreetMap view unavailable: %s", _OSM_IMPORT_ERROR)


class BasinDataHelpers:
    """Display-agnostic helpers shared by the basin viewer. They only read
    ``self.basin_data`` / ``lats`` / ``lons`` / ``mask_data`` / ``settings_file`` and
    the live main-window fields, so they carry no UI of their own. (Extracted from the
    former classic ``BasinWindow`` / ``BasinCanvas``, now removed - Show Basin is the
    folium EPSG:4326 viewer in ``basin_viewer2``.)"""

    def _orient(self, rgba):
        """Flip an image so the top row is north and the left column is west (as the
        map's ImageOverlay expects), based on the lat/lon coordinate order."""
        lats = np.asarray(self.lats)
        lons = np.asarray(self.lons)
        if lats.ndim == 1 and lats.size > 1 and lats[0] < lats[-1]:
            rgba = rgba[::-1]
        if lons.ndim == 1 and lons.size > 1 and lons[0] > lons[-1]:
            rgba = rgba[:, ::-1]
        return rgba

    def _build_ups_rgba(self):
        """RGBA image of the full upstream-area grid (ups.nc), blue by log(area)."""
        basin = np.asarray(self.basin_data, dtype=float)
        H, W = basin.shape
        valid = np.isfinite(basin) & (basin > 0)
        if valid.any():
            v = np.log1p(np.where(valid, basin, 0.0))
            vmin, vmax = float(v[valid].min()), float(v[valid].max())
            norm = np.clip((v - vmin) / (vmax - vmin + 1e-9), 0.0, 1.0)
        else:
            norm = np.zeros((H, W))
        c0 = np.array([222, 235, 247], dtype=float)  # light blue
        c1 = np.array([8, 48, 107], dtype=float)      # dark blue
        col = (c0 * (1 - norm[..., None]) + c1 * norm[..., None]).astype(np.uint8)
        rgba = np.zeros((H, W, 4), dtype=np.uint8)
        rgba[..., :3] = col
        # Valid cells are FULLY opaque (alpha 255): the overlay opacity is then
        # controlled solely by the transparency slider, so at the slider's left
        # extreme (opacity 1.0) the ups overlay completely hides the OSM basemap.
        rgba[..., 3] = np.where(valid, 255, 0).astype(np.uint8)
        return self._orient(rgba)

    def _build_mask_rgba(self):
        """RGBA image of the mask (basin) as a semi-transparent green layer."""
        basin = np.asarray(self.basin_data, dtype=float)
        H, W = basin.shape
        mask = np.asarray(self.mask_data) if self.mask_data is not None else None
        rgba = np.zeros((H, W, 4), dtype=np.uint8)
        if mask is not None and mask.shape == (H, W):
            inside = mask == 1
            rgba[inside] = np.array([0, 170, 0, 110], dtype=np.uint8)
        return self._orient(rgba)

    def _rgba_to_datauri(self, rgba):
        """Encode an RGBA numpy array to a base64 PNG data URI (via QImage)."""
        import base64
        H, W = rgba.shape[:2]
        buf = np.ascontiguousarray(rgba).tobytes()
        qimg = QImage(buf, W, H, 4 * W, QImage.Format_RGBA8888).copy()
        ba = QByteArray()
        b = QBuffer(ba)
        b.open(QBuffer.WriteOnly)
        qimg.save(b, "PNG")
        b.close()
        return "data:image/png;base64," + base64.b64encode(bytes(ba)).decode("ascii")

    def _main_window(self):
        """Return the main GUI window (holds the live MaskMap/Gauges text boxes)."""
        app = QApplication.instance()
        if app:
            for w in app.allWidgets():
                if hasattr(w, 'maskmap_field') and hasattr(w, 'gauges_field'):
                    return w
        return None

    def _field_gauges(self):
        """Red-point source: gauge (lon, lat) pairs from the live Gauges text box,
        falling back to the settings file if the text box is unavailable."""
        mw = self._main_window()
        if mw is not None:
            try:
                pairs = _parse_coord_pairs(mw.gauges_field.text())
                if pairs:
                    return pairs
            except Exception:
                log.debug("_field_gauges: ignored", exc_info=True)
        try:
            return _parse_gauges(open(self.settings_file, encoding="utf-8",
                                      errors="ignore").read())
        except Exception:
            return []

    def _mask_start_point(self):
        """Blue-point source: the MaskMap coordinate from the live MaskMap text box (if
        it is a 'lon lat' pair), else the MaskMap in the settings file, else the
        largest-ups cell inside the mask (the catchment outlet)."""
        mw = self._main_window()
        if mw is not None:
            try:
                pairs = _parse_coord_pairs(mw.maskmap_field.text())
                if pairs:
                    return pairs[0]
            except Exception:
                log.debug("_mask_start_point: ignored", exc_info=True)
        try:
            content = open(self.settings_file, encoding="utf-8", errors="ignore").read()
            viewer = BasinViewer(content)
            mask_path = viewer._find_mask_path()
            if mask_path:
                resolved = viewer._resolve_placeholders(mask_path) or mask_path
                parts = resolved.split()
                if len(parts) >= 2:
                    return float(parts[0]), float(parts[1])
        except Exception:
            log.debug("_mask_start_point: ignored", exc_info=True)
        return self._largest_ups_point()

    def _largest_ups_point(self):
        """Return (lon, lat) of the ups.nc cell with the largest upstream area that is
        inside the mask, computed directly from the in-memory arrays. None if absent."""
        try:
            basin = np.asarray(self.basin_data, dtype=float)
            lats = np.asarray(self.lats)
            lons = np.asarray(self.lons)
            if basin.ndim != 2 or lats.ndim != 1 or lons.ndim != 1:
                return None
            if self.mask_data is not None and np.asarray(self.mask_data).shape == basin.shape:
                inside = np.asarray(self.mask_data) == 1
            else:
                inside = np.isfinite(basin)
            u = np.where(inside & np.isfinite(basin), basin, -np.inf)
            if not np.isfinite(u).any():
                return None
            r, c = np.unravel_index(int(np.argmax(u)), u.shape)
            return float(lons[c]), float(lats[r])
        except Exception as e:
            print(f"Error finding largest ups point: {e}", file=sys.stderr)
            return None

    def _ups_text(self, lon, lat):
        """ups.nc value (upstream area) at the cell nearest to (lon, lat), shown in
        the marker tooltips as 'UPS: <n> km2' - no decimals by design. Empty string
        when it cannot be determined."""
        try:
            lats = np.asarray(self.lats)
            lons = np.asarray(self.lons)
            if lats.ndim != 1 or lons.ndim != 1:
                return ""
            row = int(np.abs(lats - float(lat)).argmin())
            col = int(np.abs(lons - float(lon)).argmin())
            basin = np.asarray(self.basin_data, dtype=float)
            if not (0 <= row < basin.shape[0] and 0 <= col < basin.shape[1]):
                return ""
            val = basin[row, col]
            if np.isnan(val):
                return "no data"
            return "%d km<sup>2</sup>" % int(round(val))
        except Exception:
            return ""

    def _mask_bbox(self):
        """Return (row0, row1, col0, col1) bounding box of the mask==1 cells, or None."""
        if self.mask_data is None:
            return None
        m = np.asarray(self.mask_data) == 1
        if not m.any():
            return None
        rows = np.where(m.any(axis=1))[0]
        cols = np.where(m.any(axis=0))[0]
        return int(rows.min()), int(rows.max()), int(cols.min()), int(cols.max())

    def _run_gauge_check(self, main_window, rebuild_mask=False):
        """Apply the just-edited field into the settings content and re-check whether
        the gauge is inside the mask (rebuilding the mask cache first if MaskMap
        changed). Called after Copy Mask / Copy Gauge / gauge removal."""
        try:
            flush = getattr(main_window, "_flush_pending_field_changes", None)
            if callable(flush):
                flush()
            if rebuild_mask:
                rebuild = getattr(main_window, "_rebuild_mask_cache", None)
                if callable(rebuild):
                    rebuild(force=True)
            check = getattr(main_window, "_update_warnings", None)
            if callable(check):
                check(check_pathout=False)
        except Exception as e:
            print(f"Gauge-in-mask check failed: {e}", file=sys.stderr)


class BasinViewer:
    """
    Main basin viewer class for loading and displaying NetCDF basin data.
    Handles configuration parsing, data loading, and window management.
    """
    
    def __init__(self, config_content: Optional[str] = None):
        """
        Initialize the basin viewer.
        
        Args:
            config_content: INI configuration file content as string
        """
        self.config_content = config_content
        # Data loader only now: the window is opened by basin_viewer2.show_basin2
        # (Tools ▸ Show Basin). The classic BasinWindow launcher was removed.

    def _find_ups_path(self) -> Optional[str]:
        """Find UPS file path from TOPOP.ldd configuration."""
        if not self.config_content:
            return None
            
        try:
            config = configparser.ConfigParser()
            config.read_string(self.config_content)
            
            if config.has_section("TOPOP") and config.has_option("TOPOP", "ldd"):
                ldd_path = config.get("TOPOP", "ldd")
                # Replace filename with ups.nc
                directory = os.path.dirname(ldd_path)
                return os.path.join(directory, "ups.nc")
            else:
                print("Warning: ldd not found in [TOPOP] section", file=sys.stderr)
                return None
                
        except Exception as e:
            print(f"Error finding UPS path: {e}", file=sys.stderr)
            return None
            
    def _find_title(self) -> Optional[str]:
        """Return the 'Title' value from the settings file, or None if absent."""
        if not self.config_content:
            return None
        try:
            config = configparser.ConfigParser(interpolation=None)
            config.read_string(self.config_content)
            for section_name in config.sections():
                for key, value in config.items(section_name):
                    if key.lower() == 'title':
                        return value.strip()
        except Exception as e:
            print(f"Error finding Title: {e}", file=sys.stderr)
        return None

    def _find_mask_path(self) -> Optional[str]:
        """Find mask file path from configuration."""
        if not self.config_content:
            return None
            
        try:
            config = configparser.ConfigParser()
            config.read_string(self.config_content)
            
            # Search for MaskMap in all sections
            for section_name in config.sections():
                for key, value in config.items(section_name):
                    if key.lower() == 'maskmap':
                        return value
            return None
            
        except Exception as e:
            print(f"Error finding mask path: {e}", file=sys.stderr)
            return None
            
    def _resolve_placeholders(self, path: str) -> str:
        """Resolve $(section:key) placeholders in file paths (a ``/mnt/wdrv/...`` path of
        settings made for Accelerator is read from the mounted drive W:)."""
        return _local_drive_path(self._resolve_placeholders_plain(path))

    def _resolve_placeholders_plain(self, path: str) -> str:
        """Resolve $(section:key) placeholders in file paths."""
        if not path or '$' not in path or not self.config_content:
            return path
            
        try:
            config = configparser.ConfigParser()
            config.read_string(self.config_content)
            
            # Resolve placeholders iteratively (up to 10 iterations)
            for _ in range(10):
                placeholders = re.findall(r'\$\(([^)]+)\)', path)

                if not placeholders:
                    break
                    
                for placeholder in placeholders:
                    parts = placeholder.split(":")
                    if len(parts) >= 2:
                        section_name, key_name = parts[0], parts[1]
                        if config.has_section(section_name) and config.has_option(section_name, key_name):
                            value = config.get(section_name, key_name)
                            path = path.replace(f'$({placeholder})', value)
                    else:
                        # Try FILE_PATHS section
                        key_name = parts[0]
                        if config.has_section("FILE_PATHS") and config.has_option("FILE_PATHS", key_name):
                            value = config.get("FILE_PATHS", key_name)
                            path = path.replace(f'$({placeholder})', value)
                            
            return path
            
        except Exception as e:
            print(f"Error resolving placeholders: {e}", file=sys.stderr)
            return path
            
    def _load_netcdf_data(self, file_path: str) -> Tuple[Optional[np.ndarray], Optional[np.ndarray], Optional[np.ndarray]]:
        """Load basin data from NetCDF file."""
        try:
            import xarray as xr  # lazy (§4.1) - not paid just for importing this module
            ds = xr.open_dataset(file_path)
            
            # Find data variable
            data_vars = [var for var in ds.data_vars.keys()]
            coord_vars = [var for var in ds.coords.keys()]
            
            # Pick the first data variable that is at least 2D. GDAL-written NetCDFs
            # often expose a 0-dim grid-mapping variable (e.g. 'crs') as the first
            # data_var; using it blindly makes basin_data 0-dimensional and later
            # crashes mask loading with "too many indices ... array is 0-dim".
            basin_var = next((v for v in data_vars if ds[v].ndim >= 2), None)
            if basin_var is not None:
                basin_data = ds[basin_var]
            else:
                # Fallback to first suitable variable
                suitable_var = None
                for var in ds.variables.keys():
                    if var not in coord_vars and len(ds[var].dims) >= 2:
                        suitable_var = var
                        break
                        
                if suitable_var:
                    basin_data = ds[suitable_var]
                else:
                    print("No suitable data variable found", file=sys.stderr)
                    ds.close()
                    return None, None, None
                    
            # Find coordinate variables
            lat_var = lon_var = None
            lat_names = ['lat', 'latitude', 'y', 'LAT', 'LATITUDE', 'Y']
            lon_names = ['lon', 'longitude', 'x', 'LON', 'LONGITUDE', 'X']
            
            for name in lat_names:
                if name in ds.coords or name in ds.variables:
                    lat_var = name
                    break
                    
            for name in lon_names:
                if name in ds.coords or name in ds.variables:
                    lon_var = name
                    break
                    
            if not lat_var or not lon_var:
                # Use dimensions as fallback
                dims = list(basin_data.dims)
                if len(dims) >= 2:
                    lat_var, lon_var = dims[-2], dims[-1]
                else:
                    print("Cannot determine coordinate system", file=sys.stderr)
                    ds.close()
                    return None, None, None
                    
            # Extract data
            lats = ds[lat_var].values
            lons = ds[lon_var].values
            
            # Handle extra dimensions
            if basin_data.ndim > 2:
                # Reduce non-spatial dims (everything except the last two, which are
                # the spatial axes) to their first index. Using positions avoids
                # over-reducing to 0-dim when dim names differ from the coord names.
                spatial_dims = basin_data.dims[-2:]
                basin_data = basin_data.isel({dim: 0 for dim in basin_data.dims
                                              if dim not in spatial_dims})

            basin_array = basin_data.values
            ds.close()

            if basin_array.ndim != 2:
                print(f"Basin data is not 2D (shape {basin_array.shape}); cannot display",
                      file=sys.stderr)
                return None, None, None

            return basin_array, lats, lons
            
        except Exception as e:
            print(f"Error loading NetCDF data: {e}", file=sys.stderr)
            return None, None, None
            
    @staticmethod
    def _paste_mask_on_ups(mask, transform, upsshape, ups_lats, ups_lons):
        """Place a region MaskMap raster at its geographic position in the ups grid.

        The offset is found by matching the mask's first cell CENTRE against the
        ups lat/lon coordinate arrays (both grids are cell-centred and, for a CWatM
        setup, share the resolution). Returns the mask unchanged when it cannot be
        placed (no coordinates, different resolution, or no overlap) - callers
        already guard on a shape mismatch.
        """
        try:
            if ups_lats is None or ups_lons is None or transform is None:
                return mask
            lats = np.asarray(ups_lats, dtype=float)
            lons = np.asarray(ups_lons, dtype=float)
            if lats.ndim != 1 or lons.ndim != 1 or lats.size < 2 or lons.size < 2:
                return mask
            # Resolutions must match (cell-for-cell paste, no resampling)
            ups_dlon = abs(float(lons[1] - lons[0]))
            ups_dlat = abs(float(lats[1] - lats[0]))
            m_dlon, m_dlat = abs(float(transform.a)), abs(float(transform.e))
            if (abs(m_dlon - ups_dlon) > ups_dlon * 0.01
                    or abs(m_dlat - ups_dlat) > ups_dlat * 0.01):
                print("MaskMap resolution differs from ups.nc - mask not aligned",
                      file=sys.stderr)
                return mask
            # Longitude always runs west->east (both grids), so columns need no
            # direction handling. LATITUDE does vary: north->south is the common
            # NetCDF/raster layout, but south->north occurs too (_orient flips the
            # overlay for it). Pasting rows against the ups grid's direction would
            # land the mask mirrored and a full mask-height off the basin, silently.
            mask_n_to_s = float(transform.e) < 0        # raster row 0 is the north edge
            ups_n_to_s = float(lats[0]) > float(lats[-1])
            if mask_n_to_s != ups_n_to_s:
                mask = mask[::-1]                       # flip rows to the ups direction
            h, w = mask.shape
            # Geographic centre of the row that is now first, and of column 0
            first_row = 0 if mask_n_to_s == ups_n_to_s else h - 1
            lat0 = float(transform.f) + float(transform.e) * (first_row + 0.5)
            lon0 = float(transform.c) + float(transform.a) / 2.0
            col0 = int(np.abs(lons - lon0).argmin())
            row0 = int(np.abs(lats - lat0).argmin())
            big = np.zeros(tuple(upsshape), dtype=mask.dtype)
            # Clip to the ups grid in case the mask overhangs an edge
            r1, c1 = min(row0 + h, big.shape[0]), min(col0 + w, big.shape[1])
            if r1 <= row0 or c1 <= col0:
                print("MaskMap lies outside the ups.nc grid - mask not aligned",
                      file=sys.stderr)
                return mask
            big[row0:r1, col0:c1] = mask[:r1 - row0, :c1 - col0]
            return big
        except Exception as e:
            print(f"Could not align MaskMap to the ups grid: {e}", file=sys.stderr)
            return mask

    def _load_mask_data(self, settings_file: str, upsshape,
                        ups_lats=None, ups_lons=None):
        """Load mask data if available, always returned on the ups.nc grid.

        A MaskMap raster (.map/.tif/.nc) usually covers only the modelled region,
        while ups.nc is often the full global grid - e.g. rhine5min.map is 68x77
        against a 1800x4320 ups. Such a mask must be PASTED at its geographic
        position in the ups grid (the coordinate branch below already does this
        with mainwarm's x/y offsets); returned raw, its indices mean nothing on the
        ups grid, which left the mask overlay invisible (shape guard in
        _build_mask_rgba), the blue marker at the GLOBAL ups maximum instead of the
        basin outlet, and "zoom to mask" pointing at the wrong place.
        Pass ups_lats/ups_lons to enable the alignment; without them (or if the
        resolutions differ) the raster is returned as read, as before.
        """
        try:
            mask_path = self._find_mask_path()
            if not mask_path:
                return None

            coord = mask_path.split()
            if len(coord) < 2:
                # File path - load with rasterio
                resolved_path = self._resolve_placeholders(mask_path)
                if resolved_path and os.path.exists(resolved_path):
                    import rasterio  # lazy (§4.1)
                    with rasterio.open(resolved_path) as src:
                        mask = src.read(1)
                        transform = src.transform
                    mask = np.where(mask > 1, 0, 1)
                    if mask.shape != tuple(upsshape):
                        mask = self._paste_mask_on_ups(
                            mask, transform, upsshape, ups_lats, ups_lons)
                    return mask
                else:
                    print(f"Mask file not found: {resolved_path}", file=sys.stderr)
                    return None
            else:
                # Coordinate-based - use CWatM's mask routine (mainwarm -vgm).
                # IMPORTANT: the gauge check is defined against the LIVE settings
                # content (self.config_content = the left-window boxes), which can
                # differ from the file on disk - e.g. right after Copy Mask /
                # Copy Gauge or a manual MaskMap edit, before saving. mainwarm can
                # only read a file, so write the live content to a temporary .ini
                # next to the original (same dir, so relative paths and
                # placeholders resolve identically) and run the routine on that.
                # Running it on `settings_file` directly built the OLD basin and
                # made the check wrongly flag gauges as outside.
                import tempfile
                # Imported here, not at module level: cwatm.run_cwatm pulls in
                # nearly the whole CWatM model (cwatm_model/cwatm_initial/readmeteo/
                # ...), and this coordinate-MaskMap branch is the only place in the
                # GUI that needs it - a raster MaskMap (the common case) must not
                # pay for it just because basin_viewer.py got imported.
                import cwatm.run_cwatm as run_cwatm
                run_file = settings_file
                temp_path = None
                try:
                    if self.config_content:
                        base_dir = (os.path.dirname(os.path.abspath(settings_file))
                                    if settings_file else os.getcwd())
                        fd, temp_path = tempfile.mkstemp(
                            suffix=".ini", prefix="temp_gaugecheck_", dir=base_dir)
                        with os.fdopen(fd, "w", encoding="utf-8") as f:
                            f.write(_content_for_local_read(self.config_content))
                        run_file = temp_path
                    mask_result = run_cwatm.mainwarm(run_file, ["-vgm"], [])
                finally:
                    if temp_path:
                        try:
                            os.remove(temp_path)
                        except Exception:
                            log.debug("_load_mask_data: ignored", exc_info=True)
                if mask_result:
                    # CWatM's catchment() returns a plain ndarray now (a masked
                    # array before). ndarray.data is a memoryview, which made
                    # np.where return a 0-d array -> "tuple index out of range".
                    # np.ma.filled handles both types.
                    mask_data = np.asarray(np.ma.filled(mask_result[0], 0))
                    mask_data = np.where(mask_data != 1, 0, 1)
                    if mask_data.shape != tuple(upsshape):
                        x = mask_result[1]
                        y = mask_result[2]
                        maskbig = np.zeros(upsshape)
                        maskbig[y:y + mask_data.shape[0], x:x + mask_data.shape[1]] = mask_data
                        mask_data = maskbig
                    # (a mask generated on the full ups grid needs no pasting -
                    # the old code fell through to `return None` in that case)
                    return mask_data
                return None
                
        except Exception as e:
            print(f"Error loading mask data: {e}", file=sys.stderr)
            return None


def grid_is_latlon(lats, lons):
    """True if the coordinate arrays look like geographic lon/lat (EPSG:4326).

    Projected grids (e.g. Norway UTM33 in metres, with y around 6.9e6) have
    values far outside the +-90 / +-360 degree ranges; those are shown without
    an OSM basemap (Leaflet ``CRS.Simple``) by the map viewers."""
    try:
        la = np.asarray(lats, dtype=float)
        lo = np.asarray(lons, dtype=float)
        if la.size == 0 or lo.size == 0:
            return True
        lamax = float(np.nanmax(np.abs(la)))
        lomax = float(np.nanmax(np.abs(lo)))
        if not (np.isfinite(lamax) and np.isfinite(lomax)):
            return True  # unusable coords -> keep the normal lat/lon path
        return lamax <= 90.0001 and lomax <= 360.0001
    except Exception:
        return True


def _parse_gauges(config_content: str):
    """Extract gauge (lon, lat) pairs from the 'Gauges' setting.

    CWatM gives Gauges as whitespace-separated "lon lat" pairs. Returns a list of
    (lon, lat) tuples, or an empty list if none can be parsed.
    """
    try:
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(config_content)
        value = None
        for section in config.sections():
            for key, val in config.items(section):
                if key.lower() == 'gauges':
                    value = val
                    break
            if value is not None:
                break
        if not value:
            return []
        nums = [float(x) for x in re.split(r'[\s,]+', value.strip()) if x]
        return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
    except Exception:
        return []


def _parse_coord_pairs(value: str):
    """Parse a raw 'lon lat [lon lat ...]' string (e.g. a Gauges/MaskMap text-box
    value) into a list of (lon, lat) tuples. Empty list if it is not coordinates."""
    try:
        nums = [float(x) for x in re.split(r'[\s,]+', (value or '').strip()) if x]
        return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
    except Exception:
        return []


def gauge_names_from_pairs(gauges_value, names_value):
    """{(lon, lat) rounded to 4 decimals: name} from a Gauges value ('lon lat lon lat
    ...') and a GaugesNames value. Paired in order exactly as CWatM's output.py does:
    names split on blanks or commas, a gauge without a name stays unnamed, a name
    without a gauge is ignored. Empty when Gauges is not coordinates (e.g. a map)."""
    pairs = _parse_coord_pairs(gauges_value or "")
    names = str(names_value or "").replace(",", " ").split()
    return {(round(lon, 4), round(lat, 4)): name for (lon, lat), name in zip(pairs, names)}


def gauge_names(config_content):
    """Gauge names of a settings file (``GaugesNames``, matched to ``Gauges``) as
    {(lon, lat): name} - see gauge_names_from_pairs. Empty without GaugesNames."""
    try:
        config = configparser.ConfigParser(interpolation=None, strict=False)
        config.read_string(config_content or "")
    except Exception:
        return {}
    names = _find_setting_value(config, "GaugesNames")
    gauges = _find_setting_value(config, "Gauges")
    if not names or not gauges:
        return {}
    return gauge_names_from_pairs(_resolve_settings_placeholders(gauges, config),
                                  _resolve_settings_placeholders(names, config))


_GAUGE_LABEL = re.compile(r"^G\d+(?:_(.*))?$")


def parse_gauges_attribute(text):
    """The ``Gauges`` global attribute CWatM writes into its output NetCDFs
    (data_handling.py): ``"G1_outletMorava 48.1916 16.9750 26695.0; G2 48.9396
    16.8918 275.7"`` - entries joined by '; ', each ``<label> <lat> <lon> <upstream
    area km2>`` (y x on a projected grid); the label is G<n>, or G<n>_<name> with the
    settings' GaugesNames. Returns [(lon, lat, name, ups)] - name '' for a plain G<n>,
    ups None if missing; [] when the text is not in this form (an entry that cannot
    be read is skipped)."""
    out = []
    for entry in str(text or "").split(";"):
        parts = entry.split()
        if len(parts) < 3:
            continue
        try:
            lat, lon = float(parts[1]), float(parts[2])
        except ValueError:
            continue
        try:
            ups = float(parts[3]) if len(parts) > 3 else None
        except ValueError:
            ups = None
        m = _GAUGE_LABEL.match(parts[0])
        name = (m.group(1) or "") if m else parts[0]
        out.append((lon, lat, name, ups))
    return out


def gauge_name_at(names, lon, lat, tol=1e-3):
    """The name in ``names`` ({(lon, lat): name}) of the gauge at (lon, lat): exact at
    4 decimals, else the nearest one within ``tol`` degrees. '' if there is none."""
    if not names:
        return ""
    key = (round(float(lon), 4), round(float(lat), 4))
    if key in names:
        return names[key]
    best, dist = "", tol
    for (glon, glat), name in names.items():
        d = max(abs(glon - float(lon)), abs(glat - float(lat)))
        if d <= dist:
            best, dist = name, d
    return best


def ups_at_points(config_content, points, base_dir=""):
    """Upstream area (ups.nc next to the settings' Ldd map, as Show Basin reads it)
    at each (lon, lat) in ``points``: a list of floats, None where unknown. Reads
    only the nearest cells (xarray, lazily) - ups.nc may be a large grid."""
    out = [None] * len(points)
    if not points:
        return out
    try:
        viewer = BasinViewer(config_content)
        ups_path = viewer._find_ups_path()
        if not ups_path:
            return out
        path = viewer._resolve_placeholders(ups_path) or ups_path
        if not os.path.isabs(path) and base_dir:
            path = os.path.join(base_dir, path)
        if not os.path.exists(path):
            return out
        import xarray as xr                       # lazy - fast-startup rule
        with xr.open_dataset(path) as ds:
            var = next((v for v in ds.data_vars if ds[v].ndim >= 2), None)
            if var is None:
                return out
            da = ds[var]
            lon_name = next((d for d in da.dims if d.lower() in ("lon", "longitude", "x")), None)
            lat_name = next((d for d in da.dims if d.lower() in ("lat", "latitude", "y")), None)
            if lon_name is None or lat_name is None:
                return out
            for i, (lon, lat) in enumerate(points):
                val = float(da.sel({lon_name: float(lon), lat_name: float(lat)},
                                   method="nearest").values.squeeze())
                out[i] = val if np.isfinite(val) else None
    except Exception:
        log.debug("ups_at_points failed", exc_info=True)
    return out


def build_mask_context(settings_file: str, config_content: str):
    """Build an in-memory mask for gauge-in-basin checks.

    Handles both a file-based MaskMap (a raster path) and a coordinate-based
    MaskMap (a "lon lat" pair), for which a basin is generated with CWatM's mask
    routine (BasinViewer._load_mask_data / mainwarm). The result is a small binary
    mask kept in memory so the gauge check can run repeatedly without regenerating
    it. Rebuild this only when a settings file is loaded or the MaskMap changes.

    Returns a context dict, or None if it cannot be built:
      - {'type': 'raster', 'mask': uint8[H,W] (1=inside), 'transform', 'nrows', 'ncols'}
      - {'type': 'grid',   'mask': uint8[H,W] (1=inside), 'lats': 1D, 'lons': 1D}
    """
    try:
        viewer = BasinViewer(config_content)
        mask_path = viewer._find_mask_path()
        if not mask_path:
            return None

        if len(mask_path.split()) < 2:
            # --- File-based raster mask ---
            resolved = viewer._resolve_placeholders(mask_path)
            if not resolved or not os.path.exists(resolved):
                return None
            import rasterio  # lazy (§4.1) - not paid just for importing this module
            with rasterio.open(resolved) as src:
                band = src.read(1, masked=True)
                filled = np.ma.filled(band, 0)
                inside = (~np.ma.getmaskarray(band)) & (filled != 0)
                if src.nodata is not None:
                    inside &= (np.ma.filled(band, src.nodata) != src.nodata)
                return {
                    'type': 'raster',
                    'mask': inside.astype(np.uint8),
                    'transform': src.transform,
                    'nrows': band.shape[0],
                    'ncols': band.shape[1],
                }
        else:
            # --- Coordinate-based mask: generate a basin and align to the ups grid ---
            ups_path = viewer._find_ups_path()
            if not ups_path:
                print("Basin mask: no ups.nc entry in the settings (routing section)",
                      file=sys.stderr)
                return None
            resolved_ups = viewer._resolve_placeholders(ups_path)
            if not resolved_ups or not os.path.exists(resolved_ups):
                print(f"Basin mask: ups.nc not found: {resolved_ups}", file=sys.stderr)
                return None
            import time
            began = time.time()
            print(f"Basin mask: reading {os.path.basename(resolved_ups)} ...")
            basin_data, lats, lons = viewer._load_netcdf_data(resolved_ups)
            if basin_data is None:
                return None
            lats = np.asarray(lats)
            lons = np.asarray(lons)
            if lats.ndim != 1 or lons.ndim != 1:
                return None
            print(f"Basin mask: {os.path.basename(resolved_ups)} read in {time.time() - began:.1f} s;"
                  " generating the basin from the outlet ...")
            began = time.time()
            mask = viewer._load_mask_data(settings_file, basin_data.shape,
                                          lats, lons)
            if mask is None:
                print("Basin mask: the basin could not be generated from the outlet "
                      "(see the CWatM messages above)", file=sys.stderr)
                return None
            print(f"Basin mask: basin generated in {time.time() - began:.1f} s")
            return {
                'type': 'grid',
                'mask': (np.asarray(mask) == 1).astype(np.uint8),
                'lats': lats,
                'lons': lons,
                # kept so Show Basin need not read ups.nc and generate the mask a second
                # time (on a slow drive that is minutes)
                'basin_data': basin_data,
            }
    except Exception as e:
        print(f"Error building mask context: {e}", file=sys.stderr)
        return None


def _point_in_mask(context, lon, lat):
    """Return True if (lon, lat) falls on an inside (==1) cell of the mask context."""
    if context is None:
        return False
    if context['type'] == 'raster':
        from rasterio.transform import rowcol
        try:
            row, col = rowcol(context['transform'], lon, lat)
        except Exception:
            return False
        if 0 <= row < context['nrows'] and 0 <= col < context['ncols']:
            return context['mask'][row, col] == 1
        return False
    else:  # grid
        lats, lons, mask = context['lats'], context['lons'], context['mask']
        # Point must be within the grid extent
        if lat < lats.min() or lat > lats.max() or lon < lons.min() or lon > lons.max():
            return False
        row = int(np.abs(lats - lat).argmin())
        col = int(np.abs(lons - lon).argmin())
        if 0 <= row < mask.shape[0] and 0 <= col < mask.shape[1]:
            return mask[row, col] == 1
        return False


def gauges_inside(context, config_content):
    """Check the Gauges from config against a prebuilt mask context.

    Returns True if all gauges are inside, False if any is outside, or None if the
    check cannot be performed (no context or no gauges).
    """
    if context is None:
        return None
    gauges = _parse_gauges(config_content)
    if not gauges:
        return None
    for lon, lat in gauges:
        if not _point_in_mask(context, lon, lat):
            return False
    return True


def gauges_in_maskmap(settings_file: str, config_content: str):
    """Convenience: build the mask context and check the gauges in one call.
    (main_window caches the context and calls gauges_inside directly.)"""
    return gauges_inside(build_mask_context(settings_file, config_content), config_content)


# ------------------------------------------------------------------ small mask preview
def mask_preview_image(context, max_size=240, pad=0.08):
    """The basin of a mask context as a small boolean picture for the main window's
    preview: ``(img, box)`` with ``img`` a 2D bool array (north at the top, at most
    ``max_size`` px on the longer side, thin rivers kept by max pooling) and ``box`` the
    cropped source window ``(row0, row1, col0, col1)`` in the context's own row order.
    ``None`` when there is no mask or it has no inside cell. Pure numpy, no Qt."""
    if context is None:
        return None
    mask = np.asarray(context['mask']) == 1
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if rows.size == 0 or cols.size == 0:
        return None
    r0, r1, c0, c1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
    extra_r = max(int((r1 - r0) * pad), 1)
    extra_c = max(int((c1 - c0) * pad), 1)
    r0, r1 = max(r0 - extra_r, 0), min(r1 + extra_r, mask.shape[0])
    c0, c1 = max(c0 - extra_c, 0), min(c1 + extra_c, mask.shape[1])
    crop = mask[r0:r1, c0:c1]
    step = max(1, int(np.ceil(max(crop.shape) / float(max_size))))
    if step > 1:
        h = -(-crop.shape[0] // step) * step
        w = -(-crop.shape[1] // step) * step
        padded = np.zeros((h, w), dtype=bool)
        padded[:crop.shape[0], :crop.shape[1]] = crop
        crop = padded.reshape(h // step, step, w // step, step).any(axis=(1, 3))
    if context['type'] == 'grid' and np.asarray(context['lats'])[0] < np.asarray(context['lats'])[-1]:
        crop = crop[::-1]                      # ascending latitudes: south first -> flip
    return crop, (r0, r1, c0, c1)


def mask_preview_points(context, box, gauges):
    """Where the gauges lie in the preview: ``[(fx, fy, inside)]`` with ``fx``/``fy`` in
    0..1 of the cropped window (clamped, so a gauge outside the picture sits on its
    edge) and ``inside`` True when the gauge is on a basin cell."""
    out = []
    if context is None or box is None:
        return out
    r0, r1, c0, c1 = box
    for lon, lat in gauges:
        try:
            if context['type'] == 'raster':
                from rasterio.transform import rowcol
                row, col = rowcol(context['transform'], lon, lat)
            else:
                lats, lons = np.asarray(context['lats']), np.asarray(context['lons'])
                row = int(np.abs(lats - lat).argmin())
                col = int(np.abs(lons - lon).argmin())
        except Exception:
            continue
        fy = (row - r0 + 0.5) / max(r1 - r0, 1)
        fx = (col - c0 + 0.5) / max(c1 - c0, 1)
        if context['type'] == 'grid' and np.asarray(context['lats'])[0] < np.asarray(context['lats'])[-1]:
            fy = 1.0 - fy
        out.append((min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0),
                    bool(_point_in_mask(context, lon, lat))))
    return out


def mask_preview_layers(context, box, max_size=240, river_share=0.02):
    """The land around the basin for the preview, cut and pooled exactly like
    ``mask_preview_image`` (same ``box`` and ``max_size``): ``{'land': bool, 'river': bool}``
    2D arrays, or ``None`` when the context carries no ``'land'`` / ``'ups'`` (only the
    approximate Academy-grid context does). A river is a cell whose upstream area is at
    least ``river_share`` of the biggest one in the window."""
    if context is None or box is None or 'land' not in context:
        return None
    r0, r1, c0, c1 = box
    step = max(1, int(np.ceil(max(r1 - r0, c1 - c0) / float(max_size))))
    flip = context['type'] == 'grid' and np.asarray(context['lats'])[0] < np.asarray(context['lats'])[-1]

    def cut(arr):
        crop = np.asarray(arr)[r0:r1, c0:c1]
        if step > 1:
            h = -(-crop.shape[0] // step) * step
            w = -(-crop.shape[1] // step) * step
            padded = np.zeros((h, w), dtype=bool)
            padded[:crop.shape[0], :crop.shape[1]] = crop
            crop = padded.reshape(h // step, step, w // step, step).any(axis=(1, 3))
        return crop[::-1] if flip else crop

    land = cut(np.asarray(context['land'], dtype=bool))
    river = np.zeros_like(land)
    ups = context.get('ups')
    if ups is not None:
        full = np.asarray(ups, dtype=float)
        window = full[r0:r1, c0:c1]
        top = np.nanmax(window) if np.isfinite(window).any() else 0.0
        if top > 0:
            river = cut(np.nan_to_num(full, nan=0.0) >= river_share * top) & land
    return {'land': land, 'river': river}


# --------------------------------------------- optional terrain image behind the preview
PREVIEW_WMS_URL = "https://ows.terrestris.de/osm/service"
PREVIEW_WMS_LAYER = "SRTM30-Colored-Hillshade"       # the "Terrain" layer of Show Basin


def mask_preview_extent(context, box):
    """The lon/lat rectangle ``(west, south, east, north)`` of the cropped window ``box``
    (cell edges), or ``None`` when it cannot be told. Pure numpy."""
    if context is None or box is None:
        return None
    r0, r1, c0, c1 = box
    try:
        if context['type'] == 'raster':
            t = context['transform']
            west, north = t * (c0, r0)
            east, south = t * (c1, r1)
        else:
            lats, lons = np.asarray(context['lats'], float), np.asarray(context['lons'], float)
            dlat = abs(float(lats[1] - lats[0])) if lats.size > 1 else 0.0
            dlon = abs(float(lons[1] - lons[0])) if lons.size > 1 else 0.0
            west, east = float(lons[c0]) - dlon / 2, float(lons[c1 - 1]) + dlon / 2
            lat_a, lat_b = float(lats[r0]), float(lats[r1 - 1])
            south, north = min(lat_a, lat_b) - dlat / 2, max(lat_a, lat_b) + dlat / 2
    except Exception:
        return None
    west, east = sorted((west, east))
    south, north = sorted((south, north))
    if not (east - west > 0 and north - south > 0):
        return None
    return (max(west, -180.0), max(south, -90.0), min(east, 180.0), min(north, 90.0))


def mask_preview_stats(context):
    """``(area_km2, length_km)`` of the basin of a mask context, or ``None`` for a mask that
    is not geographic lon/lat or has no inside cell. Area = the sum of the inside cells'
    areas on a sphere; length = the longest distance across the basin (the farthest pair
    of cells, found with two farthest-point passes - exact enough for a number shown to
    three digits). Pure numpy, no Qt."""
    if context is None:
        return None
    try:
        mask = np.asarray(context['mask']) == 1
        rows, cols = np.nonzero(mask)
        if rows.size == 0:
            return None
        if context['type'] == 'raster':
            t = context['transform']
            xs, ys = t * (cols + 0.5, rows + 0.5)
            lon, lat = np.asarray(xs, float), np.asarray(ys, float)
            dlon, dlat = abs(float(t.a)), abs(float(t.e))
            if np.abs(lat).max() > 90 or np.abs(lon).max() > 360:
                return None
        else:
            lats = np.asarray(context['lats'], float)
            lons = np.asarray(context['lons'], float)
            if not grid_is_latlon(lats, lons):
                return None
            lat, lon = lats[rows], lons[cols]
            dlat = abs(float(lats[1] - lats[0])) if lats.size > 1 else 0.5
            dlon = abs(float(lons[1] - lons[0])) if lons.size > 1 else 0.5
        radius = 6371.0
        area = float((radius ** 2 * np.radians(dlon) * np.abs(
            np.sin(np.radians(lat + dlat / 2)) - np.sin(np.radians(lat - dlat / 2)))).sum())
        if lat.size > 40000:                                   # the farthest pair needs no more
            keep = np.linspace(0, lat.size - 1, 40000).astype(int)
            lat, lon = lat[keep], lon[keep]
        p1 = np.radians(lat)
        p2 = np.radians(lon)

        def far(i):
            a = np.sin((p1 - p1[i]) / 2) ** 2 + np.cos(p1[i]) * np.cos(p1) * np.sin((p2 - p2[i]) / 2) ** 2
            d = 2 * radius * np.arcsin(np.minimum(1.0, np.sqrt(a)))
            j = int(d.argmax())
            return j, float(d[j])
        j, _ = far(0)
        k, _ = far(j)
        j2, length = far(k)
        return area, length
    except Exception:
        log.debug("basin statistics not computed", exc_info=True)
        return None


def geographic_extent(context, box):
    """Like ``mask_preview_extent`` but ``None`` for a projected (x/y in metres) mask or
    grid, whose coordinates are no lon/lat - the small map's background picture is a lon/lat
    rectangle and makes no sense for those."""
    ext = mask_preview_extent(context, box)
    if ext is None:
        return None
    try:
        if context['type'] == 'raster':
            r0, r1, c0, c1 = box
            t = context['transform']
            xs = [t * (c0, r0), t * (c1, r1)]
            if any(abs(x) > 180.0 or abs(y) > 90.0 for x, y in xs):
                return None
        elif not grid_is_latlon(context['lats'], context['lons']):
            return None
    except Exception:
        return None
    return ext


def wms_picture(extent, long_side=480, layer=PREVIEW_WMS_LAYER):
    """One terrain image for ``extent`` from the OSM WMS server, as PNG bytes, or ``None``.
    Cached per request in the per-user WMS cache (the same one Show Basin uses). Runs
    in a worker thread. Sends only the layer name and the rectangle."""
    if extent is None:
        return None
    import hashlib
    layer = str(layer).split(":")[0]          # "<layer>:dark" is darkened by the caller
    west, south, east, north = extent
    ratio = (east - west) / max(north - south, 1e-9)
    width, height = (long_side, max(int(round(long_side / ratio)), 16)) if ratio >= 1 \
        else (max(int(round(long_side * ratio)), 16), long_side)
    query = (f"SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS={layer}&STYLES=&SRS=EPSG:4326"
             f"&BBOX={west:.5f},{south:.5f},{east:.5f},{north:.5f}&WIDTH={width}&HEIGHT={height}"
             f"&FORMAT=image/png")
    try:
        from src.gui.utils.web_assets import user_cache_dir
        cache = os.path.join(user_cache_dir('wms'),
                             hashlib.md5(query.encode("utf-8"), usedforsecurity=False)
                             .hexdigest() + ".png")
        if os.path.exists(cache):
            with open(cache, "rb") as f:
                return f.read()
        import requests
        r = requests.get(PREVIEW_WMS_URL + "?" + query, timeout=15,
                         headers={"User-Agent": "CWatM-GUI/1.0 (basin preview)"})
        if r.status_code != 200 or "image" not in r.headers.get("content-type", ""):
            return None
        with open(cache, "wb") as f:
            f.write(r.content)
        return r.content
    except Exception:
        log.debug("terrain picture not loaded", exc_info=True)
        return None


def find_largest_ups_gauge(settings_file: str, config_content: str, context=None):
    """Find the cell centre (lon, lat) with the largest upstream area (from ups.nc)
    that lies inside the mask map. Returns (lon, lat) or None.

    Works for both a file-based and a coordinate-based MaskMap: candidate cells are
    the ups grid cells, tested for membership against the (prebuilt) mask context.
    """
    try:
        viewer = BasinViewer(config_content)
        ups_path = viewer._find_ups_path()
        if not ups_path:
            return None
        resolved_ups = viewer._resolve_placeholders(ups_path)
        if not resolved_ups or not os.path.exists(resolved_ups):
            return None
        ups, lats, lons = viewer._load_netcdf_data(resolved_ups)
        if ups is None:
            return None
        ups = np.asarray(ups, dtype=float)
        lats = np.asarray(lats)
        lons = np.asarray(lons)
        if ups.ndim != 2 or lats.ndim != 1 or lons.ndim != 1:
            return None

        if context is None:
            context = build_mask_context(settings_file, config_content)
        if context is None:
            return None

        # Fast path: a grid mask already aligned to the ups grid
        if context.get('type') == 'grid' and context['mask'].shape == ups.shape:
            inside = context['mask'] == 1
            u = np.where(inside & ~np.isnan(ups), ups, -np.inf)
            if not np.isfinite(u).any():
                return None
            r, c = np.unravel_index(int(np.argmax(u)), u.shape)
            return float(lons[c]), float(lats[r])

        # General path: walk ups cells from largest to smallest, return the first
        # one that falls inside the mask.
        flat = ups.ravel()
        ncols = ups.shape[1]
        order = np.argsort(np.where(np.isnan(flat), -np.inf, flat))[::-1]
        for fi in order:
            val = flat[fi]
            if not np.isfinite(val):
                break
            r, c = divmod(int(fi), ncols)
            if _point_in_mask(context, float(lons[c]), float(lats[r])):
                return float(lons[c]), float(lats[r])
        return None
    except Exception as e:
        print(f"Error finding largest-ups gauge: {e}", file=sys.stderr)
        return None


def _find_setting_value(config, key_wanted):
    """Return the value of a key from any section (case-insensitive), or None."""
    for section in config.sections():
        for key, val in config.items(section):
            if key.lower() == key_wanted.lower():
                return val
    return None


def _resolve_settings_placeholders(value, config):
    """Resolve $(section:key) and $(key) placeholders in a settings value using the
    other entries of the settings file. Unresolvable placeholders are left as-is."""
    for _ in range(10):
        placeholders = re.findall(r'\$\(([^)]+)\)', value)
        if not placeholders:
            break
        replaced_any = False
        for ph in placeholders:
            parts = ph.split(':')
            repl = None
            if len(parts) >= 2:
                sec, k = parts[0], parts[1]
                if config.has_section(sec) and config.has_option(sec, k):
                    repl = config.get(sec, k)
            else:
                repl = _find_setting_value(config, parts[0])
            if repl is not None:
                value = value.replace(f'$({ph})', repl)
                replaced_any = True
        if not replaced_any:
            break
    return _local_drive_path(value)


def _content_for_local_read(content):
    """Settings text for a LOCAL read of the data (CWatM's mask routine on a temporary
    copy): ``/mnt/wdrv/...`` values (settings made for Accelerator) become the mounted drive
    ``W:\\...`` when it is there. The user's own text is never changed."""
    if not content or "/mnt/wdrv" not in content:
        return content
    try:
        from src.gui.utils import accelerator_mount, accelerator_run
        if accelerator_mount.is_mounted():
            return accelerator_run.to_drive_paths(content)[0]
    except Exception:
        log.debug("drive path conversion of the settings failed", exc_info=True)
    return content


def _local_drive_path(value):
    """``/mnt/wdrv/...`` (settings made for Accelerator) -> the mounted drive W: for a local
    read; unchanged when the drive is not there or the value is another path."""
    if not (isinstance(value, str) and value.startswith("/mnt/wdrv")):
        return value
    try:
        from src.gui.utils import accelerator_mount, accelerator_run
        return accelerator_run.drive_path(value, accelerator_mount.is_mounted())
    except Exception:
        log.debug("drive path conversion failed", exc_info=True)
        return value


def pathout_exists(config_content):
    """Check whether the PathOut folder from the settings exists.

    Placeholders such as $(PathRoot) / $(FILE_PATHS:PathRoot) are resolved from the
    other settings entries first.

    Returns
    -------
    (True,  resolved_path) - PathOut exists
    (False, resolved_path) - PathOut does not exist
    (None,  None)          - PathOut not found / could not be checked
    """
    try:
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(config_content)
        pathout = _find_setting_value(config, 'pathout')
        if pathout is None:
            return None, None
        resolved = _resolve_settings_placeholders(pathout.strip(), config)
        if not resolved:
            return None, None
        return os.path.exists(resolved), resolved
    except Exception as e:
        print(f"Error checking PathOut: {e}", file=sys.stderr)
        return None, None


# === Module Exports ===
__all__ = ['BasinViewer', 'BasinDataHelpers', 'gauges_in_maskmap',
           'build_mask_context', 'gauges_inside', 'pathout_exists',
           'find_largest_ups_gauge']