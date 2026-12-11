"""Mount an Accelerator project as a drive (``accli mount start <project> W:``).

No Qt. The mount itself is done by IIASA's ``accli`` tool (hf-mount underneath), which this
module starts **as a separate process** - an argument list, never a shell. ``accli`` keeps
its own login (``accli login``), apart from the GUI's account login; the GUI asks for the
code once and passes it to ``accli login`` on its standard input.

Works from a source run (where ``accli`` is installed next to the GUI). The frozen exe has no
Python to run it with: ``available()`` is False there and the window says so.
"""

import importlib.util
import os
import subprocess
import sys

DRIVE = "W:"                       # accli's own default drive letter on Windows
_TIMEOUT_S = 240


def available():
    """Can ``python -m accli`` be started? (not in the frozen exe)"""
    if getattr(sys, "frozen", False):
        return False
    return importlib.util.find_spec("accli") is not None


def mount_command(project, drive=DRIVE):
    return [sys.executable, "-m", "accli", "mount", "start", project, drive]


def unmount_command(drive=DRIVE):
    return [sys.executable, "-m", "accli", "mount", "stop", drive]


def login_command():
    return [sys.executable, "-m", "accli", "login"]


def is_mounted(drive=DRIVE):
    """Is the drive there? (Windows: the drive letter exists.)"""
    return os.path.isdir(drive + os.sep)


def needs_login(text):
    """Does ``accli``'s output say it is not logged in?"""
    low = (text or "").lower()
    return "accli login" in low or "no token" in low or "token does not exist" in low \
        or "please login" in low


def run(command, stdin_text=None, timeout=_TIMEOUT_S, runner=subprocess.run):
    """Run ``command``; returns ``(ok, text)`` - the last lines of its output on a
    failure, a short word on success. Never raises."""
    kwargs = {}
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
    return False, " ".join(lines[-3:])[:300] or f"exit code {done.returncode}"
