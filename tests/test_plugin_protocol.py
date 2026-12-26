"""The plugin protocol (src/gui/plugin_api/protocol.py) - pure, no Qt. See plan_plugins.md."""

import json

import pytest

from src.gui.plugin_api import protocol as P


def code_of(fn, *args, **kwargs):
    with pytest.raises(P.ProtocolError) as info:
        fn(*args, **kwargs)
    return info.value.code


# --------------------------------------------------------------------------- encoding
def test_roundtrip_keeps_a_request():
    msg = {"id": 7, "op": "get_value", "args": {"key": "StepStart", "section": "TIME"}}
    assert P.roundtrip(msg) == msg
    assert P.decode(P.encode(msg).encode("utf-8")) == msg          # bytes too


@pytest.mark.parametrize("value", [lambda: 1, object(), {1, 2}, float("nan"), b"raw"])
def test_what_json_cannot_carry_is_refused(value):
    assert code_of(P.encode, {"id": 1, "op": "log", "args": {"text": value}}) == "bad_message"


def test_a_numpy_array_is_refused():
    np = pytest.importorskip("numpy")
    assert code_of(P.encode, {"id": 1, "result": np.zeros(3)}) == "bad_message"


@pytest.mark.parametrize("text", ["not json", "[1, 2]", "42", b"\xff\xfe"])
def test_decode_wants_a_json_object(text):
    assert code_of(P.decode, text) == "bad_message"


def test_size_limit(monkeypatch):
    monkeypatch.setattr(P, "MAX_MESSAGE", 100)
    big = {"id": 1, "op": "log", "args": {"text": "x" * 200}}
    assert code_of(P.encode, big) == "too_large"
    assert code_of(P.decode, json.dumps(big)) == "too_large"


# --------------------------------------------------------------------------- requests
def test_a_valid_request_is_cleaned():
    req_id, op, args = P.check_request(
        {"id": "a1", "op": "set_value", "args": {"key": "StepStart", "value": ""}})
    assert (req_id, op, args) == ("a1", "set_value", {"key": "StepStart", "value": ""})


def test_args_may_be_left_out_or_null():
    assert P.check_request({"id": 1, "op": "get_state"})[2] == {}
    assert P.check_request({"id": 1, "op": "get_state", "args": None})[2] == {}
    assert P.check_request({"id": 1, "op": "get_value",
                            "args": {"key": "k", "section": None}})[2] == {"key": "k"}


@pytest.mark.parametrize("msg,code", [
    ({"id": 1, "op": "delete_everything"}, "unknown_op"),
    ({"id": 1, "op": 5}, "unknown_op"),
    ({"id": 1, "op": "get_value", "args": {}}, "bad_args"),                    # missing key
    ({"id": 1, "op": "get_value", "args": {"key": 3}}, "bad_args"),            # wrong type
    ({"id": 1, "op": "get_value", "args": {"key": "  "}}, "bad_args"),         # empty str
    ({"id": 1, "op": "get_value", "args": {"key": "k", "x": 1}}, "bad_args"),  # extra
    ({"id": 1, "op": "get_value", "args": ["k"]}, "bad_args"),
    ({"id": 1, "op": "read_output", "args": {"path": "a", "max_rows": True}}, "bad_args"),
    ({"id": 1, "op": "show_message", "args": {"text": "t", "level": "panic"}}, "bad_args"),
    ({"id": 1, "op": "open_viewer", "args": {"viewer": "shell"}}, "bad_args"),
    ({"id": 1, "op": "add_menu_item", "args": {"item_id": "a b", "text": "t"}}, "bad_args"),
    ({"id": 1, "op": "show_table", "args": {"title": "t", "columns": ["a"],
                                            "rows": [[{"x": 1}]]}}, "bad_args"),
    ({"op": "get_state"}, "bad_message"),                                       # no id
    ({"id": True, "op": "get_state"}, "bad_message"),
    ({"id": 1, "op": "get_state", "token": "x"}, "bad_message"),                # extra key
    ("get_state", "bad_message"),
])
def test_bad_requests(msg, code):
    assert code_of(P.check_request, msg) == code


def test_show_table_takes_rows_of_scalars():
    args = {"title": "Stations", "columns": ["name", "Q"], "rows": [["Raabs", 4.98], ["x", None]]}
    assert P.check_request({"id": 1, "op": "show_table", "args": args})[2] == args


# --------------------------------------------------------------------------- permissions
def test_permissions():
    P.check_permission("log", [])                                   # needs nothing
    P.check_permission("set_value", ["write_settings"])
    assert code_of(P.check_permission, "set_value", ["read_settings"]) == "permission_denied"
    assert code_of(P.check_permission, "run_cwatm", None) == "permission_denied"
    assert code_of(P.check_permission, "nope", ["run"]) == "unknown_op"


def test_the_op_list_is_consistent():
    kinds = {"str", "text", "int", "bool", "str_list", "rows"}
    for name, op in P.OPS.items():
        assert set(op) == {"args", "permission", "changes"}, name
        assert op["permission"] is None or op["permission"] in P.PERMISSIONS, name
        assert all(kind in kinds for kind in op["args"].values()), name
    for (op, arg) in P.ARG_CHOICES:
        assert op in P.OPS and (arg in P.OPS[op]["args"] or arg + "?" in P.OPS[op]["args"])
    # every op that changes something needs a permission
    assert all(op["permission"] for op in P.OPS.values() if op["changes"])


# --------------------------------------------------------------------------- answers, events
def test_answers_and_errors():
    assert P.make_answer(3, {"v": 1}) == {"id": 3, "ok": True, "result": {"v": 1}}
    err = P.make_error(3, "failed", "boom")
    assert err == {"id": 3, "ok": False, "error": {"code": "failed", "message": "boom"}}
    assert P.error_from(4, P.ProtocolError("bad_args", "x"))["error"]["code"] == "bad_args"
    assert P.error_from(4, KeyError("k"))["error"] == {"code": "failed", "message": "KeyError: 'k'"}
    with pytest.raises(ValueError):
        P.make_error(1, "whatever")
    with pytest.raises(ValueError):
        P.ProtocolError("whatever")


def test_events_carry_exactly_their_data():
    ev = P.make_event("context_clicked", {"item_id": "a", "line": 12, "section": "OPTIONS"})
    assert P.roundtrip(ev) == ev
    assert P.make_event("gui_closing") == {"event": "gui_closing", "data": {}}
    with pytest.raises(ValueError):
        P.make_event("run_finished", {"success": True})               # pathout missing
    with pytest.raises(ValueError):
        P.make_event("menu_clicked", {"item_id": "a", "x": 1})        # unknown key
    with pytest.raises(ValueError):
        P.make_event("anything")


def test_message_kind():
    assert P.message_kind({"id": 1, "op": "log"}) == "request"
    assert P.message_kind(P.make_answer(1)) == "answer"
    assert P.message_kind(P.make_event("gui_closing")) == "event"
    assert code_of(P.message_kind, {"id": 1}) == "bad_message"


# --------------------------------------------------------------------------- manifests
GOOD = {"id": "station_discharge", "name": "Discharge at a station", "version": "0.1",
        "author": "IIASA", "plugin_api": 1, "min_gui": "1.16", "entry": "main.py",
        "permissions": ["read_outputs", "read_settings", "read_outputs"]}


def test_a_good_manifest_is_cleaned():
    m = P.check_manifest(GOOD, gui_version="1.16.a")
    assert m["permissions"] == ["read_outputs", "read_settings"]          # sorted, unique
    assert m["description"] == "" and m["entry"] == "main.py"
    minimal = {k: GOOD[k] for k in ("id", "name", "version", "plugin_api", "entry")}
    assert P.check_manifest(minimal)["permissions"] == []


@pytest.mark.parametrize("change,code", [
    ({"id": "../x"}, "bad_manifest"),
    ({"id": "Station"}, "bad_manifest"),
    ({"id": "my plugin"}, "bad_manifest"),
    ({"id": "x"}, "bad_manifest"),
    ({"name": ""}, "bad_manifest"),
    ({"entry": "../main.py"}, "bad_manifest"),
    ({"entry": "sub\\main.py"}, "bad_manifest"),
    ({"entry": "main.exe"}, "bad_manifest"),
    ({"permissions": ["everything"]}, "bad_manifest"),
    ({"permissions": "run"}, "bad_manifest"),
    ({"plugin_api": "1"}, "bad_manifest"),
    ({"plugin_api": True}, "bad_manifest"),
    ({"plugin_api": 2}, "incompatible"),
    ({"min_gui": "soon"}, "bad_manifest"),
    ({"min_gui": "1.17"}, "incompatible"),                  # GUI below is 1.16
    ({"homepage": "x"}, "bad_manifest"),
])
def test_bad_manifests(change, code):
    assert code_of(P.check_manifest, {**GOOD, **change}, gui_version="1.16") == code


@pytest.mark.parametrize("key", ["id", "name", "version", "plugin_api", "entry"])
def test_required_manifest_keys(key):
    data = {k: v for k, v in GOOD.items() if k != key}
    assert code_of(P.check_manifest, data) == "bad_manifest"


def test_version_tuple():
    assert P.version_tuple("1.15.c") == (1, 15)
    assert P.version_tuple("1.16") == (1, 16)
    assert P.version_tuple("2") == (2,)
    assert P.version_tuple("1.9") < P.version_tuple("1.10")
    with pytest.raises(ValueError):
        P.version_tuple("x")


def test_protocol_is_light():
    """Standard library only - a plugin process without Qt must import it."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(P))
    mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    mods |= {n.module.split(".")[0] for n in ast.walk(tree)
             if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= {"json", "re", "datetime"}, mods
