"""The interactive map of the main window (new design): the basin of the MaskMap and its
gauges on a Leaflet EPSG:4326 map with the WMS basemap, zoomable and movable like the
maps of Show Basin and the CWatM Academy; in *gauge mode* a click sets a gauge and a click
on a pin removes it.

It is a **lazy** widget: nothing of QtWebEngine is imported until ``MaskMapView`` is
constructed, which the main window does only after start-up (fast-startup rule). The page
holds no text - the pin tooltips come from Python - and talks back through
``document.title`` like the other map windows. The page is served by the shared
``osmtile://`` handler, so the basemap is fetched (and cached) by Python."""
import json

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from src.gui.utils import i18n, theme
from src.gui.utils.gui_log import get_logger

log = get_logger("mask_map_view")

PAGE_NAME = "mainmap"
DEFAULT_LAYER = "OSM-WMS"
LAYERS = ("OSM-WMS", "TOPO-OSM-WMS", "SRTM30-Colored-Hillshade", "Dark")   # as basin_viewer2


def basin_overlay_png(image, colour, alpha=170):
    """PNG bytes of a 2D bool array (north at the top): ``colour`` cells, the rest
    transparent. ``None`` for no picture. Needs numpy + Qt only."""
    if image is None:
        return None
    import numpy as np
    h, w = image.shape
    c = QColor(colour)
    argb = np.zeros((h, w, 4), dtype=np.uint8)
    argb[np.asarray(image, dtype=bool)] = (c.blue(), c.green(), c.red(), alpha)  # BGRA
    img = QImage(argb.tobytes(), w, h, 4 * w, QImage.Format_ARGB32).copy()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(QByteArray(buf.data()))


def build_page(basemap_layer, decimals=4):
    """The Leaflet page (no text of its own). Leaflet is the pinned local copy."""
    from src.gui.utils.web_assets import pinned_bytes
    base = "https://cdn.jsdelivr.net/npm/leaflet@1.9.3/dist/"
    css = pinned_bytes(base + "leaflet.css").decode("utf-8")
    js = pinned_bytes(base + "leaflet.js").decode("utf-8")
    window_bg, border = theme.c('surface_bg'), theme.c('border')
    return _PAGE.replace("__CSS__", css).replace("__JS__", js) \
        .replace("__BG__", window_bg).replace("__BORDER__", border) \
        .replace("__LAYER__", json.dumps(basemap_layer)) \
        .replace("__DEC__", str(int(decimals)))


class MaskMapView(QWidget):
    """The map. Signals: ``gaugeAdded(lon, lat)`` (a click in gauge mode),
    ``gaugeRemoved(index)`` (a click on a pin in gauge mode)."""

    gaugeAdded = Signal(float, float)
    gaugeRemoved = Signal(int)

    def __init__(self, basemap_layer=DEFAULT_LAYER, parent=None):
        super().__init__(parent)
        from PySide6.QtWebEngineWidgets import QWebEngineView
        self.setFixedHeight(232)
        self.setMinimumWidth(200)
        self.setMaximumWidth(560)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.web_view = QWebEngineView()
        self.web_view.setContextMenuPolicy(Qt.NoContextMenu)
        lay.addWidget(self.web_view)
        self._ready = False
        self._queue = []
        self._gauge_mode = False
        self._state = None          # (png, extent, points)
        self.web_view.titleChanged.connect(self._on_title)
        self.web_view.loadFinished.connect(self._on_loaded)
        from src.gui.widgets.basin_viewer import _get_tile_handler
        from src.gui.utils import display_format
        handler = _get_tile_handler()
        handler.set_page(PAGE_NAME, build_page(basemap_layer, display_format.get_decimals()))
        profile = self.web_view.page().profile()
        try:
            profile.removeUrlSchemeHandler(handler)
        except Exception:
            log.debug("MaskMapView: handler was not installed", exc_info=True)
        profile.installUrlSchemeHandler(b"osmtile", handler)
        self.web_view.load(QUrl("osmtile://%s/" % PAGE_NAME))

    # ------------------------------------------------------------- JS plumbing
    def _js(self, code):
        if not self._ready:
            self._queue.append(code)
            return
        try:
            self.web_view.page().runJavaScript(code)
        except Exception:
            log.debug("MaskMapView JS failed", exc_info=True)

    def _on_loaded(self, ok):
        if not ok:
            log.warning("main-window map page failed to load")
            return
        self._ready = True
        queued, self._queue = self._queue, []
        for code in queued:
            self._js(code)

    def _on_title(self, title):
        try:
            if title.startswith("MMADD "):
                lon, lat = title[6:].split(" ")[0].split("|")
                self.gaugeAdded.emit(float(lon), float(lat))
            elif title.startswith("MMDEL "):
                self.gaugeRemoved.emit(int(title.split()[1]))
            elif title.startswith("MMERR"):
                log.warning("main-window map: %s", title)
        except Exception:
            log.debug("MaskMapView: bad title %r", title, exc_info=True)

    # ---------------------------------------------------------------- public
    def set_gauge_mode(self, on):
        self._gauge_mode = bool(on)
        self._js("setGaugeMode(%s);" % ("true" if on else "false"))

    def set_basemap(self, layer):
        self._js("setBasemap(%s);" % json.dumps(layer))

    def set_basin(self, image, extent):
        """The basin picture (2D bool, north up) and its lon/lat rectangle
        ``(west, south, east, north)``; the map zooms to it when the area changed."""
        if image is None or extent is None:
            self._js("clearBasin();")
            return
        import base64
        png = basin_overlay_png(image, theme.c('accent'))
        uri = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        w, s, e, n = extent
        self._js("setBasin(%s,%r,%r,%r,%r);" % (json.dumps(uri), s, w, n, e))

    def set_gauges(self, gauges):
        """``[(lon, lat, inside)]`` -> numbered pins (green on the basin, orange off it)."""
        tip = i18n.tr("Gauge")
        rows = [[lat, lon, bool(inside)] for lon, lat, inside in gauges]
        self._js("setGauges(%s,%s);" % (json.dumps(rows), json.dumps(tip)))
        self._js("setGaugeColours(%s,%s);" % (json.dumps(theme.c('ok_color')),
                                              json.dumps(theme.c('warn_color'))))


class MaskMapPanel(QWidget):
    """What the main window puts beside the date card: a header (the **Set gauge** switch
    and the fold arrow) over either the small static picture (folded, always available) or
    the interactive ``MaskMapView`` (unfolded). The view is created **lazily**, a moment
    after the first unfolded request, so start-up never pays for QtWebEngine; when it
    cannot be created the static picture stays. Unfolded state: ``display/map_expanded``
    (default folded - the map asks a map server for the basin's area)."""

    CREATE_DELAY_MS = 1200

    expandedChanged = Signal(bool)
    gaugeAdded = Signal(float, float)
    gaugeRemoved = Signal(int)

    def __init__(self, preview, expanded=False, basemap=DEFAULT_LAYER, parent=None):
        super().__init__(parent)
        self.preview = preview
        self._expanded = bool(expanded)
        self._basemap = basemap
        self.view = None
        self._view_failed = False
        self._creating = False
        self._pending = None            # (image, extent, gauges)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.gauge_button = QToolButton()
        self.gauge_button.setText("Set gauge")
        self.gauge_button.setCheckable(True)
        self.gauge_button.setToolTip(
            "Click on the map sets a gauge, a click on a gauge pin removes it")
        self.gauge_button.toggled.connect(self._on_gauge_mode)
        self.fold_button = QToolButton()
        self.fold_button.setAutoRaise(True)
        self.fold_button.setToolTip("Show or hide the interactive map")
        self.fold_button.clicked.connect(lambda: self.set_expanded(not self._expanded))
        head.addWidget(self.fold_button)         # above the picture, so it sits at its corner
        head.addWidget(self.gauge_button)
        head.addStretch(1)
        self._head = QWidget()
        self._head.setLayout(head)
        lay.addWidget(self._head)
        lay.addWidget(preview, 0, Qt.AlignTop | Qt.AlignLeft)
        self._body = QVBoxLayout()
        self._body.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self._body)
        self.retheme()
        self.refresh_layout()

    def retheme(self):
        pt = "font-size: 10pt;"          # a QToolButton sizes its font in pt, not px
        self.fold_button.setStyleSheet(
            f"QToolButton {{ color: {theme.c('text')}; border: none; font-size: 13pt; }}"
            f"QToolButton:hover {{ color: {theme.c('text')}; }}")
        self.gauge_button.setStyleSheet(
            f"QToolButton {{ color: {theme.c('text')}; border: 1px solid {theme.c('border')};"
            f" border-radius: 8px; padding: 1px 8px; {pt} }}"
            f"QToolButton:checked {{ background: {theme.c('accent')}; color: #ffffff;"
            f" border-color: {theme.c('accent')}; }}")

    # ------------------------------------------------------------------ state
    def is_expanded(self):
        return self._expanded

    def set_expanded(self, on):
        on = bool(on)
        if on == self._expanded:
            return
        self._expanded = on
        if not on:
            self.gauge_button.setChecked(False)
        self.expandedChanged.emit(on)
        self._request_view()
        self.refresh_layout()

    def set_basemap(self, layer):
        self._basemap = layer
        if self.view is not None:
            self.view.set_basemap(layer)

    def update_map(self, image, extent, gauges):
        """Hand over the basin picture, its lon/lat rectangle and the gauges
        ``[(lon, lat, inside)]``; ``image`` None = no map."""
        self._pending = (image, extent, list(gauges or []))
        self._request_view()
        self._push()
        self.refresh_layout()

    # ------------------------------------------------------------- view plumbing
    def _wanted(self):
        return (self._expanded and not self._view_failed and self._pending is not None
                and self._pending[0] is not None and self._pending[1] is not None)

    def _request_view(self):
        if self.view is not None or self._creating or not self._wanted():
            return
        self._creating = True
        QTimer.singleShot(self.CREATE_DELAY_MS, self._create_view)

    def _create_view(self):
        self._creating = False
        if self.view is not None or not self._wanted():
            return
        try:
            view = MaskMapView(self._basemap, self)
        except Exception:
            log.warning("interactive map unavailable", exc_info=True)
            self._view_failed = True
            self.refresh_layout()
            return
        view.gaugeAdded.connect(self.gaugeAdded)
        view.gaugeRemoved.connect(self.gaugeRemoved)
        self.view = view
        self._body.addWidget(view)
        self._push()
        self.refresh_layout()

    def _push(self):
        if self.view is None or self._pending is None:
            return
        image, extent, gauges = self._pending
        self.view.set_basin(image, extent)
        self.view.set_gauges(gauges)

    def _on_gauge_mode(self, on):
        if self.view is not None:
            self.view.set_gauge_mode(on)

    def map_shown(self):
        return self.view is not None and self._wanted() and self.preview.has_data()

    def refresh_layout(self):
        """Who is visible: nothing outside the new design; the header once there is a
        basin; the interactive map when unfolded and ready, else the static picture."""
        new = theme.new_design()
        self.setVisible(new)
        has = self.preview.has_data()
        shown = new and self.map_shown()
        can_fold = new and has and not self._view_failed
        self._head.setVisible(can_fold)
        self.gauge_button.setVisible(shown)
        self.fold_button.setText("\u25be" if self._expanded else "\u25b8")
        if self.view is not None:
            self.view.setVisible(shown)
        self.preview.setVisible(new and not shown)


_PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8">
<style>__CSS__</style>
<style>
html,body{margin:0;padding:0;width:100%;height:100%;background:__BG__;}
#map{position:absolute;top:0;left:0;right:0;bottom:0;background:__BG__;
  border:1px solid __BORDER__;border-radius:10px;box-sizing:border-box;}
.leaflet-image-layer{image-rendering:pixelated;image-rendering:crisp-edges;}
.leaflet-container{cursor:grab;}
.gauge-mode .leaflet-container,.gauge-mode .leaflet-grab{cursor:crosshair!important;}
.mm-pin{border-radius:50%;border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,.5);
  color:#fff;font:bold 11px sans-serif;text-align:center;box-sizing:border-box;}
</style></head><body><div id="map"></div>
<script>__JS__</script>
<script>
(function(){
  var map=L.map('map',{crs:L.CRS.EPSG4326,zoomSnap:0.25,attributionControl:false,
                       center:[20,0],zoom:1});
  var tile=null, basin=null, pins=L.layerGroup().addTo(map), lastKey=null;
  var okc='#2e9e5b', warnc='#e08a1e', mode=false, DEC=__DEC__;
  window.setGaugeMode=function(on){mode=on;
    document.body.classList.toggle('gauge-mode',on);};
  window.setBasemap=function(layer){
    if(tile){map.removeLayer(tile);}
    tile=L.tileLayer.wms('osmtile://wms/service',{layers:layer,format:'image/png',
      version:'1.1.1',transparent:false,maxZoom:19}).addTo(map);
    tile.bringToBack();};
  window.setBasin=function(uri,s,w,n,e){
    var b=[[s,w],[n,e]];
    if(basin){map.removeLayer(basin);}
    basin=L.imageOverlay(uri,b,{opacity:1,className:'leaflet-image-layer',
                                interactive:false}).addTo(map);
    var key=[s,w,n,e].join(',');
    if(key!==lastKey){lastKey=key;
      map.invalidateSize();map.fitBounds(b,{padding:[6,6]});}};
  window.clearBasin=function(){if(basin){map.removeLayer(basin);basin=null;}
    lastKey=null;};
  window.setGaugeColours=function(a,b){okc=a;warnc=b;};
  window.setGauges=function(rows,label){
    pins.clearLayers();
    rows.forEach(function(g,i){
      var icon=L.divIcon({className:'',iconSize:[20,20],iconAnchor:[10,10],
        html:'<div class="mm-pin" style="width:20px;height:20px;line-height:16px;'
             +'background:'+(g[2]?okc:warnc)+'">'+(i+1)+'</div>'});
      var mk=L.marker([g[0],g[1]],{icon:icon}).addTo(pins);
      mk.bindTooltip(label+' '+(i+1)+': '+g[1].toFixed(DEC)+' '+g[0].toFixed(DEC));
      mk.on('click',function(ev){L.DomEvent.stopPropagation(ev);
        if(mode){document.title='MMDEL '+i+' '+Date.now();}});
    });};
  map.on('click',function(e){
    if(mode){document.title='MMADD '+e.latlng.lng.toFixed(5)+'|'
                            +e.latlng.lat.toFixed(5)+' '+Date.now();}});
  window.onerror=function(m){document.title='MMERR '+m;return false;};
  setBasemap(__LAYER__);
  new ResizeObserver(function(){map.invalidateSize();}).observe(document.body);
})();
</script></body></html>"""
