"""The plugin side (src/gui/plugin_api: transport, api, runner) against a FAKE host -
no Qt, no window. See plan_plugins.md, step 3."""

import threading
import time
import textwrap

import pytest

from src.gui.plugin_api import protocol as P
from src.gui.plugin_api.api import PluginError
from src.gui.plugin_api.runner import PluginRunner
from src.gui.plugin_api.transport import InProcessTransport


class FakeHost:
    """Answers requests from ``handlers`` (op -> fn(args) -> result, may raise
    ProtocolError); ops in ``silent`` get no answer. Records every message."""

    def __init__(self, handlers=None, silent=(), before_answer=None):
        self.transport = InProcessTransport()
        self.end = self.transport.gui_end
        self.handlers = handlers or {}
        self.silent = set(silent)
        self.before_answer = before_answer or {}     # op -> fn(host) run before answering
        self.received = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            msg = self.end.receive(timeout=0.02)
            if msg is None:
                continue
            self.received.append(msg)
            if P.message_kind(msg) != "request":
                continue
            req_id, op, args = P.check_request(msg)
            if op in self.silent:
                continue
            if op in self.before_answer:
                self.before_answer[op](self)
            try:
                result = self.handlers.get(op, lambda a: {"echo": op, "args": a})(args)
                self.end.send(P.make_answer(req_id, result))
            except Exception as exc:
                self.end.send(P.error_from(req_id, exc))

    def event(self, name, data=None):
        self.end.send(P.make_event(name, data))

    def stop_plugin(self):
        self.end.send(P.make_internal("_stop"))

    def internals(self, name):
        return [m["data"] for m in self.received if m.get("internal") == name]

    def requests(self, op=None):
        return [m for m in self.received if "op" in m and (op is None or m["op"] == op)]

    def wait(self, predicate, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def close(self):
        self._stop.set()
        self._thread.join(2)


def make_plugin(tmp_path, code, pid="demo", entry="main.py", vendor=None):
    folder = tmp_path / pid
    folder.mkdir()
    (folder / entry).write_text(textwrap.dedent(code), encoding="utf-8")
    if vendor:
        (folder / "vendor").mkdir()
        for name, text in vendor.items():
            (folder / "vendor" / name).write_text(textwrap.dedent(text), encoding="utf-8")
    manifest = P.check_manifest({"id": pid, "name": pid.title(), "version": "1",
                                 "plugin_api": 1, "entry": entry})
    return manifest, str(folder)


@pytest.fixture
def host():
    hosts = []

    def make(**kwargs):
        h = FakeHost(**kwargs)
        hosts.append(h)
        return h
    yield make
    for h in hosts:
        h.close()


def run(manifest, folder, host, **kwargs):
    runner = PluginRunner(manifest, folder, host.transport.plugin_end, **kwargs)
    runner.start()
    return runner


def stop(runner, host, timeout=10):
    host.stop_plugin()
    assert runner.finished.wait(timeout), "the plugin thread did not end"


# --------------------------------------------------------------------------- calls

def test_a_call_round_trip(tmp_path, host):
    h = host(handlers={"get_value": lambda a: {"key": a["key"], "value": "01/01/2000"}})
    manifest, folder = make_plugin(tmp_path, """
        RESULT = {}
        def start(api):
            RESULT["v"] = api.get_value("StepStart", section="TIME")
    """)
    r = run(manifest, folder, h)
    assert h.wait(lambda: "v" in r.module.RESULT if r.module else False)
    assert r.module.RESULT["v"] == {"key": "StepStart", "value": "01/01/2000"}
    req = h.requests("get_value")[0]
    assert req["args"] == {"key": "StepStart", "section": "TIME"}
    assert h.internals("_hello") == [{"plugin_id": "demo", "plugin_api": 1}]
    stop(r, h)
    assert h.wait(lambda: h.internals("_stopped"))
    assert h.internals("_stopped") == [{"plugin_id": "demo"}]


def _start_and_capture(tmp_path, h, body):
    manifest, folder = make_plugin(tmp_path, """
        from cwatm_plugin import PluginError
        OUT = {}
        def start(api):
            try:
    """ + textwrap.indent(textwrap.dedent(body), " " * 16) + """
            except PluginError as exc:
                OUT["code"] = exc.code
                OUT["msg"] = exc.message
            OUT["done"] = True
    """)
    r = run(manifest, folder, h, call_timeout=0.5)
    assert h.wait(lambda: r.module is not None and r.module.OUT.get("done"))
    return r


def test_a_refused_call_raises_with_the_code(tmp_path, host):
    def refuse(_args):
        raise P.ProtocolError("permission_denied", "set_value needs write_settings")
    h = host(handlers={"set_value": refuse})
    r = _start_and_capture(tmp_path, h, 'api.set_value("StepEnd", "31/12/2001")')
    assert r.module.OUT["code"] == "permission_denied"
    stop(r, h)


def test_a_handler_failure_is_failed(tmp_path, host):
    h = host(handlers={"get_state": lambda a: 1 / 0})
    r = _start_and_capture(tmp_path, h, "api.get_state()")
    assert r.module.OUT["code"] == "failed" and "ZeroDivisionError" in r.module.OUT["msg"]
    stop(r, h)


def test_wrong_arguments_are_caught_before_sending(tmp_path, host):
    h = host()
    r = _start_and_capture(tmp_path, h, "api.call('get_value', key=5)")
    assert r.module.OUT["code"] == "bad_args"
    assert h.requests("get_value") == []                  # nothing reached the host
    stop(r, h)


def test_an_unknown_op_is_caught_before_sending(tmp_path, host):
    h = host()
    r = _start_and_capture(tmp_path, h, "api.call('format_disk')")
    assert r.module.OUT["code"] == "unknown_op"
    stop(r, h)


def test_what_json_cannot_carry_is_refused(tmp_path, host):
    h = host()
    r = _start_and_capture(tmp_path, h,
                           "api.show_table('t', ['a'], [[float('nan')]])")
    assert r.module.OUT["code"] == "bad_message"
    assert h.requests("show_table") == []
    stop(r, h)


def test_no_answer_is_a_timeout_and_a_late_answer_is_dropped(tmp_path, host):
    h = host(silent={"get_state"})
    r = _start_and_capture(tmp_path, h, "api.get_state()")
    assert r.module.OUT["code"] == "timeout"
    # the host answers the old request late; the next call must get ITS answer
    old = h.requests("get_state")[0]
    h.end.send(P.make_answer(old["id"], "stale"))
    h.silent.clear()
    stop(r, h)


# --------------------------------------------------------------------------- events

def test_menu_click_runs_the_items_callback_and_handlers_run_in_order(tmp_path, host):
    h = host()
    manifest, folder = make_plugin(tmp_path, """
        SEEN = []
        def start(api):
            api.add_menu_item("show", "Show it", on_click=lambda api: SEEN.append("click"))
            api.add_context_item("ctx", "Explain", on_click=lambda api, line, sec:
                                 SEEN.append(("ctx", line, sec)))
            api.on("run_finished", lambda d: SEEN.append(("first", d["success"])))
            api.on("run_finished", lambda d: SEEN.append(("second", d["pathout"])))
    """)
    r = run(manifest, folder, h)
    assert h.wait(lambda: len(h.requests("add_context_item")) == 1)
    assert h.requests("add_menu_item")[0]["args"] == {"item_id": "show", "text": "Show it"}
    h.event("menu_clicked", {"item_id": "show"})
    h.event("menu_clicked", {"item_id": "unknown"})       # ignored
    h.event("context_clicked", {"item_id": "ctx", "line": 12, "section": "OPTIONS"})
    h.event("run_finished", {"success": True, "pathout": "out"})
    assert h.wait(lambda: len(r.module.SEEN) == 4)
    assert r.module.SEEN == ["click", ("ctx", 12, "OPTIONS"), ("first", True),
                             ("second", "out")]
    stop(r, h)


def test_an_event_during_a_call_runs_after_it_never_nested(tmp_path, host):
    # the host announces an event BEFORE it answers the call made in the click callback
    h = host(before_answer={"get_value": lambda hh: hh.event(
        "settings_saved", {"path": "x.ini"})})
    manifest, folder = make_plugin(tmp_path, """
        ORDER = []
        def start(api):
            api.on("settings_saved", lambda d: ORDER.append("event"))
            api.add_menu_item("go", "Go", on_click=click)
        def click(api):
            ORDER.append("call starts")
            api.get_value("StepStart")
            ORDER.append("call done")
    """)
    r = run(manifest, folder, h)
    assert h.wait(lambda: len(h.requests("add_menu_item")) == 1)
    h.event("menu_clicked", {"item_id": "go"})
    assert h.wait(lambda: len(r.module.ORDER) == 3)
    assert r.module.ORDER == ["call starts", "call done", "event"]
    stop(r, h)


def test_on_rejects_an_unknown_event(tmp_path, host):
    h = host()
    r = _start_and_capture(tmp_path, h, """
        try:
            api.on("disk_full", print)
        except ValueError:
            OUT["value_error"] = True
    """)
    assert r.module.OUT.get("value_error")
    stop(r, h)


# --------------------------------------------------------------------------- errors

def test_a_failing_callback_is_reported_and_the_plugin_lives_on(tmp_path, host):
    h = host()
    manifest, folder = make_plugin(tmp_path, """
        SEEN = []
        def start(api):
            api.add_menu_item("bad", "Bad", on_click=lambda api: 1 / 0)
            api.add_menu_item("good", "Good", on_click=lambda api: SEEN.append("ok"))
    """)
    r = run(manifest, folder, h)
    assert h.wait(lambda: len(h.requests("add_menu_item")) == 2)
    h.event("menu_clicked", {"item_id": "bad"})
    h.event("menu_clicked", {"item_id": "good"})
    assert h.wait(lambda: r.module.SEEN == ["ok"])
    err = h.internals("_error")[0]
    assert err["where"] == "event menu_clicked" and "ZeroDivisionError" in err["message"]
    assert "Traceback" in err["traceback"]
    stop(r, h)


def test_a_failing_start_is_reported_and_the_thread_ends(tmp_path, host):
    h = host()
    manifest, folder = make_plugin(tmp_path, """
        def start(api):
            raise RuntimeError("no data")
    """)
    r = run(manifest, folder, h)
    assert r.finished.wait(10)
    assert h.wait(lambda: h.internals("_stopped"))
    assert h.internals("_error")[0]["where"] == "start"


@pytest.mark.parametrize("code,where", [
    ("def start(api) pass\n", "load"),                  # syntax error
    ("x = 1\n", "start"),                               # no start()
])
def test_a_plugin_that_cannot_start(tmp_path, host, code, where):
    h = host()
    manifest, folder = make_plugin(tmp_path, code)
    r = run(manifest, folder, h)
    assert r.finished.wait(10)
    assert h.wait(lambda: h.internals("_error"))
    assert h.internals("_error")[0]["where"] == where


# --------------------------------------------------------------------------- lifetime

def test_stop_runs_the_plugins_stop(tmp_path, host):
    h = host()
    manifest, folder = make_plugin(tmp_path, """
        STOPPED = []
        def start(api):
            pass
        def stop():
            STOPPED.append(True)
    """)
    r = run(manifest, folder, h)
    assert h.wait(lambda: h.internals("_hello"))
    stop(r, h)
    assert h.wait(lambda: h.internals("_stopped"))
    assert r.module.STOPPED == [True]
    assert h.internals("_error") == []


def test_a_hanging_stop_is_abandoned(tmp_path, host):
    h = host()
    manifest, folder = make_plugin(tmp_path, """
        import time
        def start(api):
            pass
        def stop():
            time.sleep(30)
    """)
    r = run(manifest, folder, h, stop_timeout=0.3)
    assert h.wait(lambda: h.internals("_hello"))
    began = time.time()
    stop(r, h)
    assert time.time() - began < 5
    assert h.wait(lambda: h.internals("_error"))
    assert "abandoned" in h.internals("_error")[0]["message"]


def test_two_plugins_do_not_mix_their_answers(tmp_path, host):
    h1 = host(handlers={"get_value": lambda a: "one"})
    h2 = host(handlers={"get_value": lambda a: "two"})
    code = """
        GOT = []
        def start(api):
            for _ in range(20):
                GOT.append(api.get_value("k"))
    """
    m1, f1 = make_plugin(tmp_path, code, pid="first")
    m2, f2 = make_plugin(tmp_path, code, pid="second")
    r1, r2 = run(m1, f1, h1), run(m2, f2, h2)
    assert h1.wait(lambda: r1.module is not None and len(r1.module.GOT) == 20)
    assert h2.wait(lambda: r2.module is not None and len(r2.module.GOT) == 20)
    assert set(r1.module.GOT) == {"one"} and set(r2.module.GOT) == {"two"}
    assert r1.module is not r2.module
    stop(r1, h1)
    stop(r2, h2)


def test_a_plugin_can_use_its_vendor_folder(tmp_path, host):
    h = host()
    manifest, folder = make_plugin(tmp_path, """
        import tinylib_for_test
        OUT = {}
        def start(api):
            OUT["v"] = tinylib_for_test.VALUE
    """, vendor={"tinylib_for_test.py": "VALUE = 42\n"})
    r = run(manifest, folder, h)
    assert h.wait(lambda: r.module is not None and r.module.OUT.get("v") == 42)
    stop(r, h)


def test_the_plugin_side_is_light():
    """Standard library only - it must run in a plugin process without Qt."""
    import ast
    import inspect
    from src.gui.plugin_api import api, runner, transport
    for mod in (api, runner, transport):
        tree = ast.parse(inspect.getsource(mod))
        names = {n.names[0].name.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.Import)}
        names |= {n.module.split(".")[0] for n in ast.walk(tree)
                  if isinstance(n, ast.ImportFrom) and n.module and n.level == 0}
        assert not names & {"PySide6", "src", "numpy"}, (mod.__name__, names)
