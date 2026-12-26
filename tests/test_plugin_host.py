"""The GUI side of plugin messages (src/gui/plugin_api/host.py) on the real main window:
a real plugin thread talks to PluginHost, which answers through the shared command layer.
See plan_plugins.md, step 4."""

import textwrap
import time

import pytest

from src.gui.plugin_api import protocol as P
from test_gui_commands import SETTINGS, _wait_for_mask_builds, loaded, window  # noqa: F401


def pump(qapp, predicate, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


def plugin(tmp_path, code, permissions=(), pid="demo"):
    folder = tmp_path / "plugins" / pid
    folder.mkdir(parents=True)
    (folder / "main.py").write_text(textwrap.dedent(code), encoding="utf-8")
    manifest = P.check_manifest({"id": pid, "name": "Demo", "version": "1",
                                 "plugin_api": 1, "entry": "main.py",
                                 "permissions": list(permissions)})
    return manifest, str(folder)


@pytest.fixture
def host(qapp, window):
    from src.gui.plugin_api.host import PluginHost
    h = PluginHost(window)
    yield h
    h.shutdown()
    pump(qapp, lambda: all(s.runner.finished.is_set() for s in h.sessions.values()), 10)
    pump(qapp, lambda: all(s.status in ("stopped", "error") for s in h.sessions.values()), 5)


CAPTURE = """
    from cwatm_plugin import PluginError
    OUT = {}
    def start(api):
        api.add_menu_item("go", "Go", on_click=go)
    def go(api):
        try:
            OUT["result"] = BODY
        except PluginError as exc:
            OUT["code"] = exc.code
            OUT["message"] = exc.message
        OUT["done"] = True
"""


def click_and_wait(qapp, h, session, body_code=None):
    assert pump(qapp, lambda: h.items("demo"))
    h.click("demo", "go")
    assert pump(qapp, lambda: session.runner.module.OUT.get("done"))
    return session.runner.module.OUT


def settle(qapp, window):
    """Bring the window to where the real GUI is when it starts plugins: after the
    background warm-up. A fresh window's deferred startup check (first event-loop turn)
    and its first mask build import the map stack ON THE GUI THREAD - long enough (30+ s
    cold) for a plugin's first call to time out. So: warm those imports, let the deferred
    tasks run, wait for the mask build."""
    import src.gui.widgets.basin_viewer  # noqa: F401 - the warm-up's heavy imports
    import xarray  # noqa: F401
    import rasterio  # noqa: F401
    pump(qapp, lambda: False, 0.5)
    _wait_for_mask_builds(qapp, window)


def start(h, manifest, folder):
    """Start a plugin the way the GUI does: after the warm-up (``settle``)."""
    from PySide6.QtWidgets import QApplication
    settle(QApplication.instance(), h.mw)
    return h.start_plugin(manifest, folder)


def start_capture(h, tmp_path, body, permissions=()):
    manifest, folder = plugin(tmp_path, CAPTURE.replace("BODY", body), permissions)
    return start(h, manifest, folder)


# --------------------------------------------------------------------------- tests

@pytest.mark.qt
def test_a_plugin_starts_adds_its_item_and_stops(qapp, host, tmp_path):
    changed = []
    host.items_changed.connect(changed.append)
    s = start_capture(host, tmp_path, "1")
    assert pump(qapp, lambda: s.status == "running")
    assert pump(qapp, lambda: host.items("demo") == [("go", "Go", "")])
    assert changed == ["demo"]
    assert host.items("demo", kind="context") == []
    host.stop_plugin("demo")
    assert host.items("demo") == []
    assert pump(qapp, lambda: s.status == "stopped")
    assert s.runner.finished.wait(5)


@pytest.mark.qt
def test_reading_a_value_through_the_host(qapp, host, loaded, tmp_path):
    s = start_capture(host, tmp_path, 'api.get_value("StepEnd")["value"]',
                      permissions=["read_settings"])
    out = click_and_wait(qapp, host, s)
    assert out["result"] == "31/12/2000"


@pytest.mark.qt
def test_a_missing_permission_is_refused_by_the_host(qapp, host, loaded, tmp_path):
    s = start_capture(host, tmp_path, 'api.get_value("StepEnd")')        # no permission
    out = click_and_wait(qapp, host, s)
    assert out["code"] == "permission_denied"


@pytest.mark.qt
def test_a_plugin_edit_is_one_named_change_and_never_saved(qapp, host, loaded, tmp_path):
    window, settings, _out = loaded
    before = settings.read_text(encoding="utf-8")
    notes = []
    real = window.append_to_cwatminfo
    window.append_to_cwatminfo = lambda text, is_error=False: (notes.append(text),
                                                               real(text, is_error))
    s = start_capture(host, tmp_path, 'api.set_value("StepEnd", "31/12/2001")',
                      permissions=["read_settings", "write_settings"])
    out = click_and_wait(qapp, host, s)
    assert out["result"]["changed"] and not out["result"]["saved"]
    assert "StepEnd = 31/12/2001" in window.text_area.toPlainText()
    assert settings.read_text(encoding="utf-8") == before
    assert any(n.startswith("Plugin Demo: set_value(") for n in notes)
    assert window.status_bar.currentMessage().startswith("Plugin Demo: StepEnd")


@pytest.mark.qt
def test_a_plugin_run_with_unsaved_changes_is_refused(qapp, host, loaded, tmp_path):
    window, settings, _out = loaded
    s = start_capture(host, tmp_path,
                      '(api.set_value("StepEnd", "31/12/2001"), api.run_cwatm())',
                      permissions=["write_settings", "run"])
    out = click_and_wait(qapp, host, s)
    assert out["code"] == "failed" and "unsaved changes" in out["message"]
    assert not window.cwatm_running


@pytest.mark.qt
def test_a_command_error_and_a_plugin_error(qapp, host, window, tmp_path):
    s = start_capture(host, tmp_path, 'api.get_value("StepEnd")',
                      permissions=["read_settings"])
    out = click_and_wait(qapp, host, s)
    assert out["code"] == "failed" and out["message"] == "No settings file is loaded."


@pytest.mark.qt
def test_log_and_show_message_and_show_table(qapp, host, window, tmp_path):
    from PySide6.QtWidgets import QDialog, QMessageBox, QTableWidget
    notes = []
    real = window.append_to_cwatminfo
    window.append_to_cwatminfo = lambda text, is_error=False: (notes.append(text),
                                                               real(text, is_error))
    s = start_capture(host, tmp_path,
                      '(api.log("hello"), api.show_message("<b>bold?</b>"), '
                      'api.show_table("Stations", ["name", "km2"], [["Raabs", 1], ["B", None]]))')
    out = click_and_wait(qapp, host, s)
    assert out["result"][2] == {"shown": True, "rows": 2}
    assert "[Demo] hello" in notes
    assert pump(qapp, lambda: window.findChildren(QTableWidget))
    box = [b for b in window.findChildren(QMessageBox) if b.text() == "<b>bold?</b>"][0]
    from PySide6.QtCore import Qt
    assert box.textFormat() == Qt.PlainText and not box.isModal()
    table = window.findChildren(QTableWidget)[0]
    assert table.item(0, 0).text() == "Raabs" and table.item(1, 1).text() == ""
    for w in window.findChildren(QDialog):
        w.close()


@pytest.mark.qt
def test_show_text_renders_markdown_but_no_html(qapp, host, window, tmp_path):
    from PySide6.QtWidgets import QDialog, QTextBrowser
    s = start_capture(host, tmp_path,
                      'api.show_text("t", "### Head\\n**bold** <b>raw</b>", markdown=True)')
    out = click_and_wait(qapp, host, s)
    assert out["result"] == {"shown": True}
    assert pump(qapp, lambda: window.findChildren(QTextBrowser))
    browser = window.findChildren(QTextBrowser)[-1]
    html = browser.toHtml()
    assert "Head" in html and "font-weight" in html             # rendered Markdown
    assert "&lt;b&gt;raw&lt;/b&gt;" in html                       # raw HTML shown as text
    assert not browser.window().isModal()
    for w in window.findChildren(QDialog):
        w.close()


@pytest.mark.qt
def test_show_tip_shows_one_plain_text_bubble(qapp, host, window, tmp_path):
    from PySide6.QtWidgets import QLabel
    from src.gui.widgets.mascot_bubble import MascotBubble
    s = start_capture(host, tmp_path, 'api.show_tip("<b>first</b>")')
    assert click_and_wait(qapp, host, s)["result"] == {"shown": True}
    assert pump(qapp, lambda: window.findChildren(MascotBubble))
    bubble = window.findChildren(MascotBubble)[-1]
    texts = [label.text() for label in bubble.findChildren(QLabel)]
    assert "<b>first</b>" in texts                              # plain text, not rendered
    assert not bubble.isHidden() and bubble.parent() is window and not bubble.isWindow()
    second = host._show_tip("p", "second")                      # a new tip replaces it
    assert pump(qapp, lambda: [b for b in window.findChildren(MascotBubble)
                               if not b.isHidden()] == [second])
    second.close()


@pytest.mark.qt
def test_the_browser_viewer_opens_only_html_in_pathout(qapp, host, loaded, tmp_path,
                                                        monkeypatch):
    from src.gui.utils import open_path as op
    opened = []
    monkeypatch.setattr(op, "open_path", lambda p: opened.append(p) or True)
    _window, _settings, out = loaded
    (out / "page.html").write_text("<p>x</p>", encoding="utf-8")
    (out / "run.bat").write_text("echo x", encoding="utf-8")
    outside = tmp_path / "elsewhere.html"
    outside.write_text("<p>x</p>", encoding="utf-8")
    calls = {"ok": '"page.html"', "bat": '"run.bat"', "out": repr(str(outside)),
             "none": "None"}
    results = {}
    for n, (name, arg) in enumerate(calls.items()):
        s = start_capture(host, tmp_path / str(n), f'api.open_viewer("browser", {arg})',
                          permissions=("read_outputs",))
        results[name] = dict(click_and_wait(qapp, host, s))
        host.stop_plugin("demo")
        assert pump(qapp, lambda: s.status == "stopped")
    assert results["ok"]["result"]["opened"] == "browser"
    assert pump(qapp, lambda: opened) and opened[0].endswith("page.html")
    assert ".html files only" in results["bat"]["message"]
    assert "inside PathOut" in results["out"]["message"]
    assert "needs a path" in results["none"]["message"]
    assert len(opened) == 1


@pytest.mark.qt
def test_events_reach_the_plugin(qapp, host, tmp_path):
    manifest, folder = plugin(tmp_path, """
        SEEN = []
        def start(api):
            api.add_context_item("ctx", "Explain",
                                 on_click=lambda api, line, sec: SEEN.append((line, sec)))
            api.on("run_finished", lambda d: SEEN.append(d))
    """)
    s = start(host, manifest, folder)
    assert pump(qapp, lambda: host.items("demo", kind="context"))
    host.context_click("demo", "ctx", 12, "OPTIONS")
    host.context_click("demo", "nope", 1, "X")                 # not an item: dropped
    from src.gui.utils import run_ledger
    for fn in list(run_ledger._listeners):
        if getattr(fn, "__self__", None) is host:
            fn({"success": True, "pathout": "out"})
    assert pump(qapp, lambda: len(s.runner.module.SEEN) == 2)
    assert s.runner.module.SEEN == [(12, "OPTIONS"), {"success": True, "pathout": "out"}]


@pytest.mark.qt
def test_three_errors_in_a_row_disable_the_plugin(qapp, host, tmp_path):
    statuses = []
    host.status_changed.connect(lambda pid: statuses.append(host.sessions[pid].status))
    manifest, folder = plugin(tmp_path, """
        def start(api):
            api.add_menu_item("bad", "Bad", on_click=lambda api: 1 / 0)
    """)
    s = start(host, manifest, folder)
    assert pump(qapp, lambda: host.items("demo"))
    for _ in range(3):
        host.click("demo", "bad")
        pump(qapp, lambda: False, 0.2)
    assert pump(qapp, lambda: s.status == "error")
    assert s.errors == 3 and "ZeroDivisionError" in s.last_error
    assert host.items("demo") == []
    assert s.runner.finished.wait(5)
    host.click("demo", "bad")                                   # nothing happens


@pytest.mark.qt
def test_a_plugin_that_fails_to_start_ends(qapp, host, tmp_path):
    manifest, folder = plugin(tmp_path, "def start(api):\n    raise RuntimeError('no')\n")
    s = start(host, manifest, folder)
    assert pump(qapp, lambda: s.status == "stopped")
    assert "RuntimeError" in s.last_error


@pytest.mark.qt
def test_a_running_plugin_is_not_started_twice(qapp, host, tmp_path):
    manifest, folder = plugin(tmp_path, "def start(api):\n    pass\n")
    s = start(host, manifest, folder)
    assert pump(qapp, lambda: s.status == "running")
    with pytest.raises(RuntimeError, match="already running"):
        host.start_plugin(manifest, folder)


# ---- render_figure (answered later) and the document viewer ---------------------------

class _FakeRenderer:
    PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x01"
           b"\x08\x02\x00\x00\x00")

    def __init__(self):
        self.calls = []

    def render(self, figure, width, height, dpi, on_done):
        from PySide6.QtCore import QTimer
        self.calls.append((figure, width, height, dpi))
        if "boom" in figure:
            QTimer.singleShot(50, lambda: on_done(None, "plotly could not draw it"))
        else:
            QTimer.singleShot(50, lambda: on_done(self.PNG, None))   # later, like the page

    def close(self):
        pass


@pytest.mark.qt
def test_render_figure_answers_when_the_picture_is_ready(qapp, host, tmp_path):
    host._renderer = _FakeRenderer()
    s = start_capture(host, tmp_path, 'api.render_figure({"data": [], "layout": {}}, '
                                      'width=600, height=300, dpi=144)')
    out = click_and_wait(qapp, host, s)
    assert out["result"] == _FakeRenderer.PNG
    assert host._renderer.calls == [('{"data": [], "layout": {}}', 600, 300, 144)]


@pytest.mark.qt
def test_render_figure_error_reaches_the_plugin(qapp, host, tmp_path):
    host._renderer = _FakeRenderer()
    s = start_capture(host, tmp_path, 'api.render_figure("{\\"boom\\": 1}")')
    out = click_and_wait(qapp, host, s)
    assert out["code"] == "failed" and "could not draw" in out["message"]


def test_render_size_limits():
    from src.gui.utils.plotly_render import check_size, render_js
    assert check_size(800, 400, 192) == ""
    assert check_size(20, 400, 192) and check_size(800, 400, 1000)
    js = render_js('{"data": []}', 800, 400, 192)
    assert "JSON.parse" in js and '"{\\"data\\": []}"' in js and "2.0" in js


@pytest.mark.qt
def test_document_viewer_opens_only_documents_in_pathout(qapp, host, window, tmp_path,
                                                         monkeypatch):
    from src.gui.utils import open_path as op
    opened = []
    monkeypatch.setattr(op, "open_path", lambda p: opened.append(p) or True)
    out_dir = tmp_path / "pathout"
    out_dir.mkdir()
    (out_dir / "r.docx").write_bytes(b"x")
    (out_dir / "r.exe").write_bytes(b"x")
    from src.gui.components import gui_commands
    monkeypatch.setattr(gui_commands.GuiCommands, "_in_pathout",
                        lambda self, p: str(out_dir / p))
    s = start_capture(host, tmp_path, 'api.open_viewer("document", "r.docx")',
                      permissions=("read_outputs",))
    assert click_and_wait(qapp, host, s)["result"]["opened"] == "document"
    assert pump(qapp, lambda: opened)
    host.stop_plugin("demo")
    pump(qapp, lambda: s.runner.finished.is_set(), 10)
    s2 = start_capture(host, tmp_path / "b", 'api.open_viewer("document", "r.exe")',
                       permissions=("read_outputs",))
    out = click_and_wait(qapp, host, s2)
    assert out["code"] == "failed" and ".docx" in out["message"]


# ---- choose_file (answered when the dialog closes) -------------------------------------

@pytest.mark.qt
@pytest.mark.parametrize("accept", [True, False])
def test_choose_file_answers_when_the_dialog_closes(qapp, host, tmp_path, monkeypatch, accept):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QFileDialog
    wanted = tmp_path / "rain.nc"
    wanted.write_bytes(b"x")
    monkeypatch.setattr(QFileDialog, "selectedFiles", lambda self: [str(wanted)])
    monkeypatch.setattr(QFileDialog, "open",
                        lambda self: QTimer.singleShot(50, lambda: self.done(int(accept))))
    s = start_capture(host, tmp_path, 'api.choose_file("Rain", "NetCDF files (*.nc)")',
                      permissions=("read_outputs",))
    assert click_and_wait(qapp, host, s)["result"] == (str(wanted) if accept else "")
    # a page next to the chosen file may be opened, any other outside PathOut may not
    from src.gui.components.gui_commands import CommandError
    from src.gui.utils import open_path as op
    opened = []
    monkeypatch.setattr(op, "open_path", lambda p: opened.append(p) or True)
    (tmp_path / "page.html").write_text("x")
    page = str(tmp_path / "page.html")
    if accept:
        host._op_open_viewer(s, "browser", page)
        assert pump(qapp, lambda: opened == [page])
        with pytest.raises(CommandError):
            host._op_open_viewer(s, "document", str(wanted))
        page = str(tmp_path / "plugins" / "page.html")
    with pytest.raises(CommandError):
        host._op_open_viewer(s, "browser", page)
