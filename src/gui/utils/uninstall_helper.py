"""``CWatM_GUI.exe --forget-login``: what the uninstaller asks the program to do before
its files are removed (``installer/CWatM_GUI.iss``).

One thing lives outside the program folder and outside the user's own data folders, and
only the program knows how to remove it properly: the **Accelerator login token** in the
OS keyring (Windows Credential Manager).

The uninstaller itself then deletes ``%LOCALAPPDATA%\\CWatM_GUI`` and the registry key
``HKCU\\Software\\IIASA\\CWatM_GUI``. No Qt, nothing heavy at import time: it runs as a
child process dispatched before any Qt import (see ``cwatm_gui._CHILD_DISPATCH``), and a
failure never stops the uninstall (exit code 0 either way).
"""

import sys


def forget_login():
    """Remove the stored login. Returns a list of what could not be removed."""
    problems = []
    try:
        from src.gui.utils import accelerator_store
        accelerator_store.clear_refresh_token()          # never raises
    except Exception as e:  # noqa: BLE001 - uninstalling must go on
        problems.append(f"Accelerator login: {e}")
    return problems


def main(args=None):
    problems = forget_login()
    for line in problems:
        print(line, file=sys.stderr)
    return 0
