"""Keep the CWatM points service awake - and start it again when it is down.

    python tools/points_watchdog.py            # check, and dispatch only if it is down
    python tools/points_watchdog.py --check    # only check (exit 0 = up, 1 = down)

Asks ``<points service>/health``. That request is a *visit*: Accelerator stops an app after
24 hours without a connection (and after 15 minutes if nobody visits it once it started), and
the data of a stopped app can be lost - so run this **hourly** and the service never sleeps.
Up -> nothing else happens. Down (no answer, 5xx, or no
``{"ok": true}``) -> ``python -m accli dispatch cwatm-points-ledger points_service`` in
``accelerator_backend/`` - the same command as by hand. If Accelerator answers that the
tunnel name is still in use, the old job is still running (just slow to answer): nothing
is started twice, the next run looks again.

After a start it waits up to 25 minutes for ``/health`` (a start took 11 minutes once) and then visits
it every minute for 17 minutes - Accelerator stops an app that gets no visitor in its first 15 minutes.

Meant for the Windows Task Scheduler on a computer that is logged in to ``accli``; the
service's job ends after 7 days at the latest (see ``accelerator_backend/README.md``).
Every run appends one line to ``points_watchdog.log`` next to this file.
"""

import datetime
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "points_watchdog.log")
PROJECT, ROUTINE = "cwatm-points-ledger", "points_service"
# Measured (job 27485): a plain python request at +20 s was answered, yet Accelerator stopped the
# app after 15 minutes ("no visitor within 15 minutes of starting"). A browser visit counted
# (job 27373 lived 23 h), so the visits here look like a browser's.
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
}


def is_up(url, get=None, timeout=90):
    """True when ``url/health`` answers ``{"ok": true}``."""
    if get is None:
        import requests
        get = requests.get
    try:
        res = get(url.rstrip("/") + "/health", timeout=timeout, headers=BROWSER_HEADERS)
        return res.status_code == 200 and bool(res.json().get("ok"))
    except Exception:                       # unreachable, not JSON, ... = down
        return False


def keep_visiting(url, minutes=17, every=60, get=None, sleep=None, clock=None):
    """Visit ``/health`` every ``every`` seconds for ``minutes`` - the first 15 minutes after
    the app started are the ones in which Accelerator wants a visitor. Returns how many
    visits were answered."""
    import time
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    deadline = clock() + minutes * 60
    answered = 0
    while clock() < deadline:
        if is_up(url, get=get, timeout=30):
            answered += 1
        sleep(every)
    return answered


def wait_until_up(url, minutes=25, get=None, sleep=None, clock=None):
    """Keep visiting ``/health`` until it answers (or ``minutes`` have passed)."""
    import time
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    deadline = clock() + minutes * 60
    while True:
        if is_up(url, get=get, timeout=30):
            return True
        if clock() >= deadline:
            return False
        sleep(20)


def dispatch(run=subprocess.run):
    """Start the service; returns (started, text)."""
    done = run([sys.executable, "-m", "accli", "dispatch", PROJECT, ROUTINE],
               cwd=os.path.join(ROOT, "accelerator_backend"),
               capture_output=True, text=True, timeout=600)
    text = ((done.stdout or "") + (done.stderr or "")).strip()
    if done.returncode == 0:
        return True, "dispatched"
    if "is in use by your job" in text:
        return False, "the old job still runs (slow to answer) - not started twice"
    return False, "dispatch failed: " + text[-300:].replace("\n", " ")


def log(message):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {message}"
    print(line)
    try:
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        print("(could not write the log file)")


def main(argv=None):
    from src.gui.utils import accelerator_config
    argv = sys.argv[1:] if argv is None else argv
    url = accelerator_config.points_service_url()
    if not url:
        log("points service switched off (no address)")
        return 0
    if is_up(url):
        log("up")
        return 0
    if "--check" in argv:
        log("DOWN")
        return 1
    started, text = dispatch()
    log("DOWN - " + text)
    if started:
        # a start can take over 10 minutes (job 27639: pod Pending for 11 min) - wait long
        if wait_until_up(url):
            log("up after the start - visiting it for the first 17 minutes")
            n = keep_visiting(url)
            log(f"visited {n} times; check that the job is still PROCESSING")
        else:
            log("still not answering after 25 minutes")
    return 0 if started else 1


if __name__ == "__main__":
    sys.exit(main())
