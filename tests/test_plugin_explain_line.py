"""The built-in plugin *Explain that line* (src/gui/plugins/explain_line): its pure parts,
and the click with a fake api and a fake claude (no real Claude call)."""

import importlib.util
import os
import sys

from src.gui.plugin_api import api as api_module

FOLDER = os.path.join(os.path.dirname(__file__), os.pardir, "src", "gui", "plugins",
                      "explain_line")


def plugin_module():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location("explain_line_under_test",
                                                  os.path.join(FOLDER, "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LINES = ["[FILE_PATHS]", "PathRoot = C:/data", "", "[MASK_OUTLET]",
         "MaskMap = $(FILE_PATHS:PathRoot)/mask.tif", "Gauges = 4.1918 52.3220"]


def test_split_key():
    m = plugin_module()
    assert m.split_key("Gauges = 4.1 52.3") == ("Gauges", "4.1 52.3")
    assert m.split_key("# a comment = x") == ("", "")
    assert m.split_key("[OPTIONS]") == ("", "")


def test_build_prompt_marks_the_line_and_keeps_context():
    m = plugin_module()
    p = m.build_prompt(LINES, 6, "MASK_OUTLET", context=2)
    assert "Section: [MASK_OUTLET]" in p
    assert "Line 6: Gauges = 4.1918 52.3220" in p
    assert ">>     6  Gauges" in p
    assert "     4  [MASK_OUTLET]" in p and "C:/data" not in p


def test_the_command_holds_no_settings_text():
    m = plugin_module()
    cmd = m.claude_command("claude")
    assert cmd[:2] == ["claude", "-p"] and "--strict-mcp-config" in cmd
    assert cmd[-2:] == ["--tools", ""]


def test_tidy_keeps_markdown_but_levels_headings():
    m = plugin_module()
    assert m.tidy("# Head\n**bold** `x`\n```\ncode\n```") == "### Head\n**bold** `x`\ncode"


def test_format_answer_has_a_header():
    m = plugin_module()
    doc = m.format_answer(5, "MASK_OUTLET", LINES[4], "C:/data/mask.tif", "### What it means")
    assert doc.startswith("## MaskMap\n")
    assert "section **[MASK_OUTLET]**" in doc and "~~~~\nMaskMap = $(" in doc
    assert "Resolved: `C:/data/mask.tif`" in doc and "### What it means" in doc


class FakeApi:
    def __init__(self):
        self.messages, self.logs, self.texts = [], [], []

    def show_text(self, title, text, markdown=False):
        self.texts.append((title, text, markdown))

    def get_settings(self, section=None):
        return "\n".join(LINES)

    def get_value(self, key, section=None):
        return {"key": key, "value": "", "line": 5, "resolved": "C:/data/mask.tif"}

    def show_message(self, text, title=None, level=None):
        self.messages.append((text, title, level))

    def log(self, text):
        self.logs.append(text)


def test_click_sends_the_resolved_value(monkeypatch):
    m = plugin_module()
    seen = {}
    monkeypatch.setattr(m, "find_claude", lambda: "claude")

    def fake_ask(claude, prompt):
        seen["prompt"] = prompt
        return True, "It is the mask."
    monkeypatch.setattr(m, "ask_claude", fake_ask)
    api = FakeApi()
    m.explain_line(api, 5, "MASK_OUTLET")
    assert "C:/data/mask.tif" in seen["prompt"]
    title, text, markdown = api.texts[-1]
    assert "It is the mask." in text and title == "line 5" and markdown is True
    assert not api.messages


def test_click_without_claude_explains_the_install(monkeypatch):
    m = plugin_module()
    monkeypatch.setattr(m, "find_claude", lambda: None)
    api = FakeApi()
    m.explain_line(api, 6, "MASK_OUTLET")
    assert "Claude Code was not found" in api.messages[-1][0]


def test_an_empty_line_is_not_sent(monkeypatch):
    m = plugin_module()
    monkeypatch.setattr(m, "ask_claude", lambda *a: (_ for _ in ()).throw(AssertionError))
    api = FakeApi()
    m.explain_line(api, 3, "FILE_PATHS")
    assert "empty" in api.messages[-1][0]


def test_a_failing_claude_is_reported(tmp_path):
    m = plugin_module()
    ok, text = m.ask_claude(sys.executable, "x", timeout=60)   # python -p: an error
    assert not ok and "did not give an answer" in text
