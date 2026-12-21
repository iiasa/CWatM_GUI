"""Claude control (control_tools / mcp_bridge / control_server / control_commands).

- the tool list and the GUI's handlers are the same set;
- the MCP bridge speaks the protocol (initialize, tools/list, tools/call, errors);
- the settings-text edits keep comments, refuse ambiguity, add to a section;
- on the REAL main window, through the REAL local pipe: a wrong token is refused,
  get_state / set_value / save_settings / undo do what the GUI would do."""

import io
import json
import threading

import pytest

from src.gui.utils import control_tools as ct
from src.gui.utils import mcp_bridge as mb


# ------------------------------------------------------------------ pure

def test_every_tool_has_exactly_one_handler():
    from src.gui.components.control_commands import ControlCommands
    handlers = {n[5:] for n in dir(ControlCommands) if n.startswith("tool_")}
    assert handlers == set(ct.TOOL_NAMES)
    assert len(ct.TOOL_NAMES) == len(set(ct.TOOL_NAMES))
    assert ct.CHANGING <= set(ct.TOOL_NAMES)


@pytest.mark.parametrize("tool", ct.TOOLS, ids=lambda t: t["name"])
def test_tool_schemas_are_objects_with_descriptions(tool):
    assert tool["description"].strip()
    schema = tool["inputSchema"]
    assert schema["type"] == "object"
    assert set(schema.get("required", [])) <= set(schema["properties"])


def test_bridge_command_uses_the_console_exe(tmp_path):
    exe = tmp_path / "CWatM_GUI.exe"
    exe.write_text("")
    model = tmp_path / "_internal" / ("CWatM_model.exe" if ct.os.name == "nt" else "CWatM_model")
    model.parent.mkdir()
    model.write_text("")
    program, args = ct.bridge_command(frozen=True, executable=str(exe))
    assert program == str(model) and args == ["--mcp"]
    py = tmp_path / "pythonw.exe"
    (tmp_path / "python.exe").write_text("")
    program, args = ct.bridge_command(frozen=False, executable=str(py), root="R")
    assert program.endswith("python.exe") and args[-1] == "--mcp"


def test_desktop_config_merge_keeps_other_servers():
    old = {"mcpServers": {"zotero": {"command": "z"}}, "other": 1}
    new = ct.merge_desktop_config(old, ("C:/x/CWatM_model.exe", ["--mcp"]))
    assert new["mcpServers"]["zotero"] == {"command": "z"} and new["other"] == 1
    assert new["mcpServers"]["cwatm"] == {"command": "C:/x/CWatM_model.exe",
                                          "args": ["--mcp"]}
    assert old["mcpServers"] == {"zotero": {"command": "z"}}     # not mutated
    assert ct.claude_code_args(("p", ["--mcp"]))[:5] == ["mcp", "add", "--scope",
                                                        "user", "cwatm"]


# ------------------------------------------------------------------ bridge

class FakeBridge:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def call(self, tool, args):
        self.calls.append((tool, args))
        if self.error:
            raise self.error
        return self.reply


def _rpc(method, params=None, msg_id=1):
    msg = {"jsonrpc": "2.0", "method": method}
    if msg_id is not None:
        msg["id"] = msg_id
    if params is not None:
        msg["params"] = params
    return msg


def test_initialize_and_tools_list():
    res = mb.handle(_rpc("initialize", {"protocolVersion": "2025-03-26"}), FakeBridge())
    assert res["result"]["protocolVersion"] == "2025-03-26"
    assert "tools" in res["result"]["capabilities"]
    res = mb.handle(_rpc("initialize", {"protocolVersion": "1999-01-01"}), FakeBridge())
    assert res["result"]["protocolVersion"] == mb.SUPPORTED_VERSIONS[0]
    tools = mb.handle(_rpc("tools/list"), FakeBridge())["result"]["tools"]
    assert [t["name"] for t in tools] == ct.TOOL_NAMES


def test_notifications_get_no_answer_and_unknown_methods_an_error():
    assert mb.handle(_rpc("notifications/initialized", msg_id=None), FakeBridge()) is None
    assert mb.handle(_rpc("resources/list"), FakeBridge())["error"]["code"] == -32601
    res = mb.handle(_rpc("tools/call", {"name": "nope"}), FakeBridge())
    assert res["error"]["code"] == -32602


def test_tools_call_results():
    fake = FakeBridge({"ok": True, "result": {"a": 1}})
    res = mb.handle(_rpc("tools/call", {"name": "get_state", "arguments": {}}), fake)
    assert res["result"]["isError"] is False
    assert json.loads(res["result"]["content"][0]["text"]) == {"a": 1}
    assert fake.calls == [("get_state", {})]
    img = mb.tool_result({"ok": True, "result": {"_image_png": "QUJD", "window": "W"}})
    assert img["content"][0] == {"type": "image", "data": "QUJD", "mimeType": "image/png"}
    err = mb.tool_result({"ok": False, "error": "nope"})
    assert err["isError"] and err["content"][0]["text"] == "nope"


def test_gui_not_running_is_explained():
    res = mb.handle(_rpc("tools/call", {"name": "get_state"}),
                    FakeBridge(error=mb.GuiNotRunning("x")))
    assert res["result"]["isError"]
    assert "not running" in res["result"]["content"][0]["text"]


def test_serve_reads_lines_and_answers_only_requests():
    lines = [json.dumps(_rpc("initialize", {}, 1)), "",
             json.dumps(_rpc("notifications/initialized", msg_id=None)),
             "not json", json.dumps(_rpc("ping", {}, 2))]
    out = io.BytesIO()
    mb.serve(io.BytesIO(("\n".join(lines) + "\n").encode()), out, FakeBridge())
    replies = [json.loads(x) for x in out.getvalue().decode().splitlines()]
    assert [r.get("id") for r in replies] == [1, None, 2]
    assert replies[1]["error"]["code"] == -32700


def test_the_bridge_imports_no_qt_and_no_numpy():
    """CWatM_model.exe (the frozen bridge) excludes PySide6 - an import of it there
    would kill `--mcp` at start, and numpy would make it slow."""
    import subprocess
    import sys
    root = __import__("os").path.dirname(__import__("os").path.dirname(
        __import__("os").path.abspath(__file__)))
    code = ("import sys; import src.gui.utils.mcp_bridge; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in "
            "('PySide6', 'shiboken6', 'numpy', 'pandas')))")
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True,
                         text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


def test_bridge_without_gui_and_without_autostart(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with pytest.raises(mb.GuiNotRunning):
        mb.Bridge().call("get_state", {})


# ------------------------------------------------------------------ text edits

TEXT = """[FILE_PATHS]
PathRoot = C:/data
[OPTIONS]
includeGlaciers = False   # no OGGM data
[OUTPUT]
OUT_Dir = x

[OTHER]
StepStart = 1/1/2000
"""


def test_set_key_keeps_the_comment():
    from src.gui.components.control_commands import set_key_in_text
    text, line = set_key_in_text(TEXT, "includeglaciers", "True", "OPTIONS")
    assert "includeGlaciers = True   # no OGGM data" in text and line == 4


def test_set_key_adds_to_the_section_and_refuses_ambiguity():
    from src.gui.components.control_commands import CommandError, set_key_in_text
    text, line = set_key_in_text(TEXT, "NewKey", "5", "OUTPUT")
    assert text.split("\n")[line - 1] == "NewKey = 5" and line == 7
    with pytest.raises(CommandError):
        set_key_in_text(TEXT, "Missing", "1")
    with pytest.raises(CommandError):
        set_key_in_text(TEXT, "Missing", "1", "NOSECTION")
    doubled = TEXT + "[MORE]\nPathRoot = D:/\n"
    with pytest.raises(CommandError):
        set_key_in_text(doubled, "PathRoot", "E:/")
    text, _ = set_key_in_text(doubled, "PathRoot", "E:/", "MORE")
    assert "PathRoot = C:/data" in text and "PathRoot = E:/" in text


# ------------------------------------------------------------------ the real window

SETTINGS = """[FILE_PATHS]
PathRoot = {root}
PathOut = $(FILE_PATHS:PathRoot)/out
[OPTIONS]
includeGlaciers = False   # no data
[TIME-RELATED_CONSTANTS]
StepStart = 1/1/2000
SpinUp = 1/1/2000
StepEnd = 31/12/2000
[MASK_OUTLET]
MaskMap = $(FILE_PATHS:PathRoot)/mask.map
Gauges = 16.9 48.2
[OUTPUT]
OUT_Dir = $(FILE_PATHS:PathOut)
"""


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    from qt_dispose import dispose
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QMessageBox
    from src.gui.components import main_window as M
    ini = str(tmp_path / "cwatm_gui.ini")
    monkeypatch.setattr(M, "QSettings", lambda *a, **k: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(ct, "pipe_name", lambda: f"CWatM_GUI_control_test_{id(tmp_path)}")
    for name in ("question", "information", "warning"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.No))
    monkeypatch.chdir(tmp_path)
    w = M.CWatMMainWindow()
    yield w
    w._stop_claude_control()
    dispose(qapp, w)


def _call(qapp, info, tool, args=None):
    # 120 s: the first call of a fresh window waits for its gauge check, whose first
    # import of the map stack (folium, xarray) from a venv on a network drive takes ~30 s
    box = {}
    t = threading.Thread(target=lambda: box.update(r=mb._exchange(info, tool, args, 120)))
    t.start()
    while t.is_alive():
        qapp.processEvents()
        t.join(0.01)
    return box["r"]


@pytest.mark.qt
def test_a_second_gui_leaves_claude_with_the_first(qapp, window):
    """A second GUI with control on must not take the pipe name or the token over: on
    Windows a second listen on the same pipe name succeeds, and the second GUI's
    token in control.json then locked Claude out of the first one."""
    from src.gui.components.control_server import ControlServer
    assert window._start_claude_control()
    first = ct.read_json(ct.control_path())
    second = ControlServer(window)
    try:
        assert not second.start()
        assert not second.is_serving()
    finally:
        second.stop()
    assert ct.read_json(ct.control_path()) == first      # token untouched, file kept
    # at once, while the first GUI has not taken the probe's connection in yet: the
    # bridge tries a request that never went out once more
    res = _call(qapp, first, "get_state")
    assert res["ok"], res


@pytest.mark.qt
def test_through_the_pipe(qapp, window, tmp_path):
    settings = tmp_path / "run.ini"
    settings.write_text(SETTINGS.format(root=str(tmp_path).replace("\\", "/")),
                        encoding="utf-8")
    assert window._start_claude_control()
    info = ct.read_json(ct.control_path())
    assert info and info["token"] and info["server"]

    bad = _call(qapp, dict(info, token="wrong"), "get_state")
    assert bad == {"id": 1, "ok": False, "error": "wrong token"}

    res = _call(qapp, info, "load_settings", {"path": str(settings)})
    assert res["ok"], res
    state = _call(qapp, info, "get_state")["result"]
    assert state["StepStart"] == "1/1/2000" and not state["unsaved_changes"]

    res = _call(qapp, info, "set_value", {"key": "StepEnd", "value": "31/12/2001"})
    assert res["ok"] and res["result"]["changed"]
    state = _call(qapp, info, "get_state")["result"]
    assert state["StepEnd"] == "31/12/2001" and state["unsaved_changes"]
    assert window.date_manager.get_current_dates()[2]           # the box followed

    res = _call(qapp, info, "set_option", {"option": "includeGlaciers", "enabled": True})
    assert "includeGlaciers = True   # no data" in window.text_area.toPlainText()

    assert _call(qapp, info, "undo", {"steps": 1})["result"]["undone"] == 1
    assert "includeGlaciers = False" in window.text_area.toPlainText()

    # a key outside [OPTIONS] is refused, never appended to [OPTIONS]
    before = window.text_area.toPlainText()
    res = _call(qapp, info, "set_option", {"option": "PathOut", "enabled": True})
    assert not res["ok"] and "[FILE_PATHS]" in res["error"]
    res = _call(qapp, info, "set_option", {"option": "noSuchSwitch", "enabled": True})
    assert not res["ok"] and "add=true" in res["error"]
    assert window.text_area.toPlainText() == before
    res = _call(qapp, info, "set_option",
                {"option": "noSuchSwitch", "enabled": True, "add": True})
    assert res["ok"] and "noSuchSwitch = True" in window.text_area.toPlainText()
    assert _call(qapp, info, "undo", {"steps": 1})["result"]["undone"] == 1

    assert _call(qapp, info, "save_settings")["ok"]
    assert "StepEnd = 31/12/2001" in settings.read_text(encoding="utf-8")
    assert not _call(qapp, info, "get_state")["result"]["unsaved_changes"]

    other = tmp_path / "copy.ini"
    assert _call(qapp, info, "save_settings", {"path": str(other)})["ok"]
    assert other.exists()
    assert not _call(qapp, info, "save_settings", {"path": str(other)})["ok"]  # exists

    res = _call(qapp, info, "get_value", {"key": "pathout"})["result"]
    assert res["value"] == "$(FILE_PATHS:PathRoot)/out" and res["resolved"].endswith("/out")
    shot = _call(qapp, info, "screenshot")["result"]
    assert shot["_image_png"]
    assert not _call(qapp, info, "set_value", {"key": "Nope", "value": "1"})["ok"]
    assert "Claude: set_value" in window.cwatminfo_box.toPlainText() or \
        any("Claude: set_value" in str(p) for p in window._pending_output)

    window._stop_claude_control()
    assert ct.read_json(ct.control_path()) is None


@pytest.mark.qt
def test_get_cursor_line(qapp, window, tmp_path):
    """Claude reads the line under the user's text cursor ("explain this line")."""
    from PySide6.QtGui import QTextCursor
    settings = tmp_path / "run.ini"
    settings.write_text(SETTINGS.format(root=str(tmp_path).replace("\\", "/")),
                        encoding="utf-8")
    assert window._start_claude_control()
    info = ct.read_json(ct.control_path())
    assert not _call(qapp, info, "get_cursor_line")["ok"]           # nothing loaded
    assert _call(qapp, info, "load_settings", {"path": str(settings)})["ok"]

    def put_cursor(line, select=None):
        cursor = window.text_area.textCursor()
        cursor.movePosition(QTextCursor.Start)
        cursor.movePosition(QTextCursor.Down, QTextCursor.MoveAnchor, line - 1)
        if select:
            cursor.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor, select)
        window.text_area.setTextCursor(cursor)

    put_cursor(3, select=7)                                       # PathOut = ...
    res = _call(qapp, info, "get_cursor_line")["result"]
    assert res["line"] == 3 and res["section"] == "FILE_PATHS"
    assert res["key"] == "PathOut" and res["value"] == "$(FILE_PATHS:PathRoot)/out"
    assert res["resolved"].endswith("/out") and "$(" not in res["resolved"]
    assert res["selected_text"] == "PathOut"
    assert "    3  PathOut" in res["context"] and "    6  [TIME-RELATED_CONSTANTS]" in res["context"]

    put_cursor(5)                                                 # an inline comment
    res = _call(qapp, info, "get_cursor_line", {"context": 0})["result"]
    assert res["key"] == "includeGlaciers" and res["value"] == "False"
    assert res["section"] == "OPTIONS" and "context" not in res
    assert "selected_text" not in res

    put_cursor(4)
    assert "section header" in _call(qapp, info, "get_cursor_line")["result"]["note"]
    window._stop_claude_control()
