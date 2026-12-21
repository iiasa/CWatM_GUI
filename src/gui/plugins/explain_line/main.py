"""Explain that line - a right-click item of the settings editor that asks Claude.

A click on **Explain that line** collects the line, its ``[SECTION]``, the lines around it
and (for a ``$(…)`` value) the resolved value, and hands them to **Claude Code** on this PC
in headless mode (``claude -p``). Claude Code uses the user's own Claude login, so a Pro
subscription is enough - no API key. Claude answers in Markdown with fixed headings, and
the answer is shown, rendered, in a text window (``api.show_text(..., markdown=True)``).

Only the permission ``read_settings`` is used. The prompt is passed on **stdin**, never on
the command line, so nothing in the settings text can reach a shell or the argument
parsing; the command line holds fixed flags only. Claude gets no tools and no MCP servers
(``--tools ""``, ``--strict-mcp-config``) and runs in an empty temporary folder: it only
reads the text it is given and answers.

``build_prompt``, ``find_claude`` and ``ask_claude`` are plain Python without the ``api``,
so they can be tested on their own.
"""

import os
import shutil
# B404 accepted: the plugin's purpose is to start the claude CLI (argument list, no shell)
import subprocess  # nosec B404
import tempfile

from cwatm_plugin import PluginError

CONTEXT = 6                 # lines above and below the clicked line sent along
TIMEOUT = 180               # seconds to wait for Claude
TITLE = "Explain that line"

INSTRUCTIONS = (
    "You are helping a user of the CWatM GUI (Community Water Model, IIASA). They "
    "right-clicked one line of a CWatM settings file (.ini) and want it explained.\n"
    "Explain what the line does in CWatM: what the key means, what the value says "
    "(units, format, coordinates as lon lat, file paths, True/False options), how it "
    "affects a model run, and anything that looks wrong or worth checking. If the line "
    "is a comment or a section header, explain that instead.\n\n"
    "Answer in Markdown, using exactly these level-3 headings in this order:\n"
    "### What it means\n### The value\n### Effect on the run\n### Worth checking\n"
    "Leave out 'Worth checking' when there is nothing to check. Under each heading write "
    "one or two short sentences or a few '-' bullets; put keys, values, file names and "
    "options in `backticks` and the most important words in **bold**. No other headings, "
    "no tables, no code blocks, no introduction or closing remark. The window already "
    "shows the line, so do not repeat it. At most about 250 words.\n"
)

INSTALL_HINT = (
    "Claude Code was not found on this PC.\n\n"
    "This item asks Claude through Claude Code, with your own Claude login "
    "(a Pro subscription is enough).\n"
    "Install Claude Code (Anthropic's installer for Windows, or 'npm install -g "
    "@anthropic-ai/claude-code'), run 'claude' once in a terminal to log in, then try "
    "again."
)


def start(api):
    api.add_context_item("explain", "Explain that line", on_click=explain_line)


def stop():
    pass


# --------------------------------------------------------------------------- the action

def explain_line(api, line, section):
    try:
        lines = api.get_settings().split("\n")
    except PluginError as exc:
        api.show_message(f"The settings could not be read: {exc.message or exc.code}",
                         title=TITLE, level="warning")
        return
    if not isinstance(line, int) or not 1 <= line <= len(lines):
        api.show_message("That line could not be found in the settings.", title=TITLE,
                         level="warning")
        return
    text = lines[line - 1]
    if not text.strip():
        api.show_message(f"Line {line} is empty - nothing to explain.", title=TITLE)
        return
    resolved = _resolved_value(api, text, section)
    claude = find_claude()
    if claude is None:
        api.show_message(INSTALL_HINT, title=TITLE, level="warning")
        return
    api.log(f"Asking Claude about line {line}: {text.strip()[:80]}")
    ok, answer = ask_claude(claude, build_prompt(lines, line, section, resolved))
    if not ok:
        api.show_message(f"Line {line}: {text.strip()}\n\n{answer}", title=TITLE,
                         level="warning")
        return
    document = format_answer(line, section, text, resolved, answer)
    try:
        api.show_text(f"line {line}", document, markdown=True)
    except PluginError:                       # a GUI without show_text: plain window
        api.show_message(document, title=f"{TITLE} - line {line}")


def _resolved_value(api, text, section):
    """The value with its ``$(…)`` placeholders resolved, or None."""
    key, value = split_key(text)
    if not key or "$(" not in value:
        return None
    try:
        found = api.get_value(key, section)
    except PluginError:        # a failed lookup only means no resolved value is sent
        return None
    if isinstance(found, list):
        found = found[-1] if found else {}
    return found.get("resolved") if isinstance(found, dict) else None


# --------------------------------------------------------------------------- pure

def split_key(text):
    """``(key, value)`` of a ``key = value`` line, else ``("", "")``."""
    stripped = text.strip()
    if not stripped or stripped[0] in "#;[" or "=" not in stripped:
        return "", ""
    key, value = stripped.split("=", 1)
    return key.strip(), value.strip()


def build_prompt(lines, line, section, resolved=None, context=CONTEXT):
    """The text sent to Claude for the 1-based `line` of `lines`."""
    first = max(1, line - context)
    last = min(len(lines), line + context)
    around = "\n".join(f"{'>>' if n == line else '  '} {n:5d}  {lines[n - 1]}"
                       for n in range(first, last + 1))
    parts = [INSTRUCTIONS,
             f"Section: [{section}]" if section else "Section: (before the first section)",
             f"Line {line}: {lines[line - 1].strip()}"]
    if resolved:
        parts.append(f"The value with its placeholders resolved: {resolved}")
    parts.append(f"The lines around it (>> marks the line):\n{around}")
    return "\n".join(parts) + "\n"


def find_claude():
    """The path of the claude CLI, or None."""
    found = shutil.which("claude")
    if found:
        return found
    home = os.path.expanduser("~")
    candidates = [os.path.join(home, ".local", "bin", "claude.exe"),
                  os.path.join(home, ".local", "bin", "claude"),
                  os.path.join(home, ".claude", "local", "claude")]
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(os.path.join(appdata, "npm", "claude.cmd"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def claude_command(claude):
    """Fixed flags only - the prompt goes on stdin."""
    return [claude, "-p", "--strict-mcp-config", "--no-session-persistence",
            "--output-format", "text", "--tools", ""]


def ask_claude(claude, prompt, timeout=TIMEOUT):
    """``(True, answer)`` or ``(False, what went wrong)``."""
    try:
        with tempfile.TemporaryDirectory(prefix="cwatm_explain_") as folder:
            # B603 accepted: an argument list of fixed flags, the prompt on stdin
            result = subprocess.run(  # nosec B603
                claude_command(claude), input=prompt, capture_output=True,
                encoding="utf-8", errors="replace", timeout=timeout, cwd=folder,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return False, f"Claude did not answer within {timeout} s. Please try again."
    except OSError as exc:
        return False, f"Claude Code could not be started: {exc}"
    answer = (result.stdout or "").strip()
    if result.returncode != 0 or not answer:
        detail = (result.stderr or result.stdout or "").strip()[-600:]
        return False, ("Claude Code did not give an answer"
                       + (f" (exit code {result.returncode})" if result.returncode else "")
                       + ".\nIf you are not logged in, run 'claude' once in a terminal.\n\n"
                       + detail)
    return True, tidy(answer)


def tidy(answer):
    """Keep Claude's Markdown inside the layout of the window: every heading becomes a
    level-3 heading (the window's own title is the only big one), code fences go."""
    out = []
    for row in answer.split("\n"):
        stripped = row.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            continue
        if stripped.startswith("#"):
            row = "### " + stripped.lstrip("#").strip()
        out.append(row)
    return "\n".join(out).strip()


def format_answer(line, section, text, resolved, answer):
    """The Markdown document shown in the window: a header with the line, then Claude's
    sections."""
    key, value = split_key(text)
    title = key.replace("*", "").replace("_", "\\_") if key else f"Line {line}"
    where = f"line {line}" + (f" · section **[{section}]**" if section else "")
    parts = [f"## {title}", where, "~~~~\n" + text.strip() + "\n~~~~"]
    if resolved and resolved != value:
        parts.append(f"Resolved: `{resolved}`")
    parts += ["---", answer, "---", "*Explained by Claude through Claude Code - check "
                                    "important points against the CWatM documentation.*"]
    return "\n\n".join(parts) + "\n"
