"""Mount an Accelerator project as a drive (``accli mount start <project> W:``).

No Qt. The mount itself is done by IIASA's ``accli`` tool (hf-mount underneath), which this
module starts **as a separate process** - an argument list, never a shell. ``accli`` keeps
its own login (``accli login``), apart from the GUI's account login; the GUI asks for the
code once and passes it to ``accli login`` on its standard input.

Works from a source run (``accli`` installed next to the GUI) and with an ``accli`` program on
the PATH (also from the frozen exe, which has no Python to run the module with).
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys

from src.gui.utils.gui_log import get_logger

log = get_logger("accelerator_mount")

_REASON_RE = re.compile(r"error|failed|cannot|can't|denied|refused|timed out|ACTION REQUIRED|"
                        r"not accessible|in use|exited", re.I)
DRIVE = "W:"                       # accli's own default drive letter on Windows
_TIMEOUT_S = 240


def _base_command():
    """How ``accli`` is started: ``python -m accli`` when the module is installed next to the
    GUI (source run), else an ``accli`` program found on the PATH (e.g. installed on its own,
    which is also how a drive mounted in a terminal is stopped). ``None`` when there is neither."""
    if not getattr(sys, "frozen", False) and importlib.util.find_spec("accli") is not None:
        return [sys.executable, "-m", "accli"]
    program = shutil.which("accli")
    return [program] if program else None


def available():
    """Can ``accli`` be started at all? (module next to the GUI, or a program on the PATH)"""
    return _base_command() is not None


def _command(*args):
    # without any accli the commands are never run (available() is False); the module form
    # keeps their shape stable
    return (_base_command() or [sys.executable, "-m", "accli"]) + list(args)


def mount_command(project, drive=DRIVE):
    return _command("mount", "start", project, drive)


def unmount_command(drive=DRIVE):
    return _command("mount", "stop", drive)


def login_command():
    return _command("login")


def is_mounted(drive=DRIVE):
    """Is the drive there? (Windows: the drive letter exists.)"""
    return os.path.isdir(drive + os.sep)


def needs_login(text):
    """Does ``accli``'s output say it is not logged in?"""
    low = (text or "").lower()
    return "accli login" in low or "no token" in low or "token does not exist" in low \
        or "please login" in low


def needs_admin(text):
    """Does ``accli``'s output say its one-time Windows setup (NFS client, storage
    certificate) needs administrator rights that were not given (UAC prompt cancelled or
    refused, or the user is no administrator)?"""
    low = (text or "").lower()
    return ("administrative configuration" in low or "uac" in low
            or "canceled by the user" in low or "cancelled by the user" in low)


def run(command, stdin_text=None, timeout=_TIMEOUT_S, runner=subprocess.run):
    """Run ``command``; returns ``(ok, text)`` - the last lines of its output on a
    failure, a short word on success. Never raises."""
    # accli (2.3+) only opens its administrator / password dialog for the one-time mount setup
    # (NFS client, storage certificate) when a person can answer it. It has no terminal here
    # but a person sits at the GUI, so it is told so (ACCLI_GUI); without it the mount stops
    # with exit code 3 "ACTION REQUIRED".
    env = dict(os.environ)
    env["ACCLI_GUI"] = "1"
    env.pop("ACCLI_NO_PROMPT", None)
    # accli prints emoji / box drawing; into a pipe Windows Python would use cp1252 and stop
    # with "UnicodeEncodeError: 'charmap' codec can't encode character" - ask for UTF-8
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    kwargs = {"env": env}
    if os.name == "nt":                                   # no console window flashing up
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = runner(command, input=stdin_text, capture_output=True, text=True,
                      timeout=timeout, encoding="utf-8", errors="replace", **kwargs)
    except subprocess.TimeoutExpired:
        return False, "it took too long"
    except OSError as exc:
        return False, str(exc)
    text = ((done.stdout or "") + "\n" + (done.stderr or "")).strip()
    if done.returncode == 0:
        return True, "ok"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    log.warning("accli %s -> exit code %s:\n%s", " ".join(command[-4:]), done.returncode, text)
    # the reason is usually not in the last lines (accli ends with a tip): keep the lines that
    # name an error, then the last line
    hits = [i for i, ln in enumerate(lines) if _REASON_RE.search(ln)]
    if done.returncode == 3 or not hits:
        hits = [i for i, ln in enumerate(lines) if "ACTION REQUIRED" in ln] or hits
    # a line naming an error is often followed by the system's own reason (in the language of
    # Windows, so no keyword can match it): take the line after it too
    idx = sorted({j for i in hits[:3] for j in (i, i + 1) if j < len(lines)})
    if hits:
        picked = [lines[j] for j in idx[:6]] + [ln for ln in lines[-1:] if ln not in
                                                [lines[j] for j in idx[:6]]]
    else:
        picked = lines[-3:]
    return False, " ".join(picked)[:600] or f"exit code {done.returncode}"
