"""One command that says why points do not arrive.

    python tools/points_check.py

Run it from the repository folder with the same Python the GUI uses, while logged in to
the GUI's account (the login is read from the OS keyring). It asks the points service
three plain questions and prints the answers - no token, no password, nothing secret -
so the output can be pasted into a message:

1. ``/health``  - is the service up at all?
2. ``/me``      - does it accept your login, and how many points does it know for you?
3. the GUI's own waiting queue and the last "run not counted" lines of ``gui.log``.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _show(title, text):
    print(f"\n=== {title}")
    print(text)


def main():
    import requests
    from src.gui.utils import accelerator_auth, accelerator_config, account_runs, gui_log

    base = accelerator_config.points_service_url()
    print(f"points service: {base or '(switched off)'}")
    if not base:
        return 1

    # 1. is the service up?
    try:
        res = requests.get(base + "/health", timeout=60)
        _show("1. /health", f"HTTP {res.status_code}  {res.text[:200]!r}")
    except requests.RequestException as exc:
        _show("1. /health", f"NOT REACHABLE: {exc!r}")
        print("-> the service is not running or not reachable: check the job in Accelerator "
              "(python -m accli jobs cwatm-points-ledger) and its log.")
        return 2

    # 2. does it accept the login?
    try:
        token = accelerator_auth.get_access_token()
    except accelerator_auth.AcceleratorAuthError as exc:
        _show("2. /me", f"not logged in here: {exc}  (log in with the GUI's account button first)")
        token = None
    if token:
        try:
            res = requests.get(base + "/me", headers={"x-authorization": token}, timeout=150)
            try:
                data = res.json()
            except ValueError:
                data = None
            if isinstance(data, dict) and res.ok:
                prof = data.get("profile") or {}
                summary = {k: data.get(k) for k in ("earned_points", "balance")}
                summary["username"] = prof.get("username")
                summary["privacy_version"] = prof.get("privacy_version")
                _show("2. /me", f"HTTP {res.status_code}  {json.dumps(summary)}")
            else:
                _show("2. /me", f"HTTP {res.status_code}  {res.text[:300]!r}")
        except requests.RequestException as exc:
            _show("2. /me", f"NOT REACHABLE: {exc!r}")

    # 3. the GUI's own side
    pending = account_runs.load_pending()
    _show("3. waiting in the GUI", f"{len(pending)} run(s) in account_pending.json")
    path = gui_log.log_file_path()
    lines = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = [ln.rstrip() for ln in handle if "run not counted" in ln or "points" in ln.lower()]
    except OSError:
        pass
    _show(f"3. gui.log ({path})", "\n".join(lines[-12:]) or "(no matching lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
