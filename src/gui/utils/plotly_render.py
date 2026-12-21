"""Plotly figure -> PNG, with the GUI's own plotly.js (the plugin op ``render_figure``).

Plotly's Python ``to_image`` needs kaleido, which is not bundled. The GUI already has
plotly.js and QtWebEngine, so a figure is drawn the way Save PNG draws the Analyse windows
(``png_export``): one hidden page with plotly.js inlined, ``Plotly.toImage`` at
``scale = dpi / 96``, the data URL read back in 1 MB pieces.

``PlotlyRenderer`` is created on the first request (QtWebEngine is imported then, never
at start-up). The view hangs off its own never-shown top-level widget
(``WA_DontShowOnScreen``), like the start-up pre-warm view: embedding it anywhere else
would recreate a visible window's HWND. Jobs run one at a time, in order; each ends with
``on_done(png_bytes, error_text)`` - exactly one of the two set.

The page loads nothing from the network: plotly.js is inlined, and a figure is data
(JSON parsed by ``JSON.parse``), never code.
"""

import json
import os

from src.gui.utils.gui_log import get_logger

log = get_logger("plotly_render")

_POLL_MS = 120
_POLL_TRIES = 500            # 60 s
_CHUNK = 1_000_000           # characters of the data URL per runJavaScript answer
MAX_SIDE = 32000             # Chromium's canvas limit per side, with a margin


def check_size(width, height, dpi):
    """An error text for a size the page cannot draw, else ''."""
    if not (50 <= width <= 4000 and 50 <= height <= 4000):
        return "width and height must be between 50 and 4000 (CSS pixels)"
    if not 48 <= dpi <= 600:
        return "dpi must be between 48 and 600"
    scale = dpi / 96
    if width * scale > MAX_SIDE or height * scale > MAX_SIDE:
        return "the image would be too large - lower the dpi"
    return ""


def render_js(figure_json, width, height, dpi):
    """JavaScript that draws one figure into ``window.__cwatmPng`` ('ERR:…' on failure)."""
    return """
(function (spec, w, h, scale) {
  window.__cwatmPng = null;
  try {
    var fig = JSON.parse(spec);
    Plotly.toImage({data: fig.data || [], layout: fig.layout || {},
                    config: {staticPlot: true}},
                   {format: 'png', width: w, height: h, scale: scale})
      .then(function (url) { window.__cwatmPng = url; })
      .catch(function (e) { window.__cwatmPng = 'ERR:' + e; });
  } catch (e) { window.__cwatmPng = 'ERR:' + e; }
  return 'started';
})(%s, %d, %d, %r);
""" % (json.dumps(figure_json), int(width), int(height), float(dpi) / 96)


def _page_path():
    """The page with plotly.js inlined, written once per plotly version."""
    import plotly
    from plotly.offline import get_plotlyjs
    from src.gui.utils.web_assets import user_cache_dir
    folder = user_cache_dir("plotly_render")
    path = os.path.join(folder, f"render_{plotly.__version__}.html")
    if not os.path.isfile(path):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("<!doctype html><html><head><meta charset='utf-8'></head>"
                     "<body style='margin:0;background:#fff'><script>")
            fh.write(get_plotlyjs())
            fh.write("</script></body></html>")
        os.replace(tmp, path)
    return path


class PlotlyRenderer:
    def __init__(self):
        from PySide6.QtCore import QUrl, Qt
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWidgets import QWidget
        self._anchor = QWidget()
        self._anchor.setAttribute(Qt.WA_DontShowOnScreen, True)
        self._view = QWebEngineView(self._anchor)
        self._view.resize(800, 600)
        self._ready = False
        self._failed = ""
        self._jobs = []                  # (figure_json, width, height, dpi, on_done)
        self._busy = False
        self._job = None
        self._view.loadFinished.connect(self._loaded)
        self._anchor.show()
        try:
            self._view.load(QUrl.fromLocalFile(_page_path()))
        except OSError as exc:
            self._failed = f"the drawing page could not be written: {exc}"

    def close(self):
        for job in self._jobs:
            job[-1](None, "the GUI is closing")
        self._jobs.clear()
        try:
            self._anchor.deleteLater()
        except RuntimeError:
            log.debug("renderer already gone", exc_info=True)

    def render(self, figure_json, width, height, dpi, on_done):
        error = check_size(width, height, dpi) or self._failed
        if error:
            on_done(None, error)
            return
        self._jobs.append((figure_json, width, height, dpi, on_done))
        self._next()

    # ---- the queue
    def _loaded(self, ok):
        if not ok:
            self._failed = "the drawing page did not load"
            jobs, self._jobs = self._jobs, []
            for job in jobs:
                job[-1](None, self._failed)
            return
        self._ready = True
        self._next()

    def _next(self):
        if self._busy or not self._ready or not self._jobs:
            return
        self._busy = True
        figure_json, width, height, dpi, on_done = self._jobs.pop(0)
        # kept referenced: QTimer.singleShot does not keep a bound method's object alive
        self._job = _Job(self._view.page(), render_js(figure_json, width, height, dpi),
                         lambda png, err: self._finished(on_done, png, err))

    def _finished(self, on_done, png, err):
        self._busy = False
        self._job = None
        try:
            on_done(png, err)
        finally:
            self._next()


class _Job:
    """Start the drawing, poll until the data URL is there, read it in pieces."""

    def __init__(self, page, js, on_done):
        from PySide6.QtCore import QTimer
        self._timer = QTimer
        self.page, self.on_done = page, on_done
        self.tries, self.done, self.parts, self.total = 0, False, [], 0
        try:
            page.runJavaScript(js, 0, lambda _r: QTimer.singleShot(_POLL_MS, self.poll))
        except RuntimeError:
            self.finish(None, "the drawing page is gone")

    def finish(self, png, err):
        if not self.done:
            self.done = True
            self.on_done(png, err)

    def poll(self):
        try:
            self.page.runJavaScript(
                "(function (v) { return v === null || v === undefined ? null : "
                "(v.indexOf('ERR:') === 0 ? v : 'LEN:' + v.length); })"
                "(window.__cwatmPng)", 0, self.got)
        except RuntimeError:
            self.finish(None, "the drawing page is gone")

    def got(self, result):
        if self.done:
            return
        if result is None or result == "":        # JS null arrives as '' in some PySide
            self.tries += 1
            if self.tries > _POLL_TRIES:
                self.finish(None, "the figure took too long to draw")
            else:
                self._timer.singleShot(_POLL_MS, self.poll)
            return
        text = str(result)
        if text.startswith("ERR:"):
            self.finish(None, text[4:].strip() or "plotly could not draw the figure")
            return
        try:
            self.total = int(text[4:])
        except ValueError:
            self.finish(None, f"unexpected answer from the page: {text[:60]!r}")
            return
        self.fetch(0)

    def fetch(self, offset):
        if offset >= self.total:
            from src.gui.utils.png_export import decode_data_url
            try:
                self.finish(decode_data_url("".join(self.parts)), None)
            except ValueError as exc:
                self.finish(None, str(exc))
            return

        def piece(text):
            if self.done:
                return
            if not isinstance(text, str) or not text:
                self.finish(None, "the image could not be read from the page")
                return
            self.parts.append(text)
            self.fetch(offset + len(text))
        try:
            self.page.runJavaScript("window.__cwatmPng.substr(%d, %d)" % (offset, _CHUNK),
                                    0, piece)
        except RuntimeError:
            self.finish(None, "the drawing page is gone")
