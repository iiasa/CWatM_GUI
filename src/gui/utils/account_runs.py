"""Which CWatM runs earn account points, what is sent for them, and the offline queue.

Pure logic + one small JSON file - no Qt, no network (``account_ui`` does the
sending through the worker). The server has the last word (``award_run`` checks
the minimum timesteps, the daily cap and duplicates); this module only decides what
is worth sending and remembers what could not be sent.

**A full run** = the Journal-of-Runs entry says ``success`` and it is a main run,
a Windowed Run or a Batch scenario (a stopped run is ``success=False``).

**Only what the points rules need leaves the machine** (``run_meta``): the one-way
fingerprint of the setup (``run_ledger.settings_fingerprint`` - the server awards one
point per distinct setup and stores only this fingerprint and the day) and the
number of timesteps (checked against the minimum run length, not stored). A run
whose settings could not be fingerprinted is not sent at all. Never paths, titles
or the settings themselves.

**Offline queue** (``account_pending.json`` next to ``run_ledger.json``): a full run
finished while the account could not be reached is kept, **tagged with the user it
belongs to**, and sent at that user's next login - never credited to someone else
who logs in on the same computer. Runs made while logged out are not queued (they
do not count). Capped at ``_MAX_PENDING`` entries and ``_MAX_AGE_DAYS`` days.
"""

import json
import os
import time

from src.gui.utils import run_ledger
from src.gui.utils.gui_log import get_logger

log = get_logger("account_runs")

_PENDING_NAME = "account_pending.json"
_MAX_PENDING = 100
MAX_PENDING = _MAX_PENDING          # public: the Journal re-send stops at this many
_MAX_AGE_DAYS = 30

COUNTED_KINDS = ("run", "hidden", "batch", "accelerator")


def qualifies(entry):
    """True when a Journal-of-Runs entry is a full run worth sending - it needs its
    settings fingerprint, which is the run's identity on the server."""
    return (bool(entry.get("success"))
            and entry.get("kind") in COUNTED_KINDS
            and bool(entry.get("uid"))
            and bool(entry.get("settings_hash")))


MIN_TIMESTEPS = 30          # the service never counts a shorter run (award_run.MIN_TIMESTEPS)


def long_enough(entry):
    """The service would not refuse this run as too short."""
    try:
        return int(entry.get("timesteps") or 0) >= MIN_TIMESTEPS
    except (TypeError, ValueError):
        return False


def run_meta(entry, gui_version=None):
    """What is sent with a run - only what the points rules need: the one-way
    fingerprint of the setup (stored: one point per setup) and the number of
    timesteps (checked against the minimum, not stored). ``gui_version`` is no
    longer sent; the argument is kept for the callers."""
    meta = {}
    if entry.get("timesteps"):
        meta["timesteps"] = int(entry["timesteps"])
    if entry.get("settings_hash"):
        meta["settings_hash"] = entry["settings_hash"]
    return meta


def location_of(entry):
    """The (lon, lat) to report for a qualifying run, or None (no/invalid gauge)."""
    gauge = entry.get("gauge")
    if not gauge or len(gauge) != 2:
        return None
    try:
        lon, lat = float(gauge[0]), float(gauge[1])
    except (TypeError, ValueError):
        return None
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return None
    return (lon, lat)


# ---- the durable list of counted setups ---------------------------------------------------
# The points service keeps its data in a container that Accelerator saves only when the app
# sleeps, so a restart can lose points. This list is the GUI's own memory of every setup the
# service confirmed for a user (the one-way fingerprint, the timesteps, the gauge - what was
# sent anyway), kept for good in the Run History folder: after a login, if the service shows
# fewer counted runs than this list, the list is sent again (account_ui._heal_lost_points).
_CONFIRMED_NAME = "account_points_log.json"
_CONFIRMED_MAX = 5000


def confirmed_path():
    return os.path.join(run_ledger.history_dir(), _CONFIRMED_NAME)


def load_confirmed():
    try:
        with open(confirmed_path(), encoding="utf-8") as f:
            data = json.load(f)
        return [i for i in data if isinstance(i, dict) and i.get("settings_hash")] \
            if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def record_confirmed(username, meta, gauge=None):
    """Remember that the service counted this setup for ``username`` (once per setup)."""
    key, h = user_key(username), (meta or {}).get("settings_hash")
    if not key or not h:
        return
    items = load_confirmed()
    if any(i.get("user") == key and i.get("settings_hash") == h for i in items):
        return
    item = {"user": key, "settings_hash": h, "ts": time.time()}
    if (meta or {}).get("timesteps"):
        item["timesteps"] = int(meta["timesteps"])
    if gauge:
        item["gauge"] = list(gauge)
    items.append(item)
    items = items[-_CONFIRMED_MAX:]
    try:
        os.makedirs(run_ledger.history_dir(), exist_ok=True)
        tmp = confirmed_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f)
        os.replace(tmp, confirmed_path())
    except OSError:
        log.warning("could not write the counted-runs list", exc_info=True)


def confirmed_for(username):
    key = user_key(username)
    return [i for i in load_confirmed() if i.get("user") == key]


def user_key(username):
    return (username or "").strip().lower()


# ---- offline queue ----------------------------------------------------------------

def pending_path():
    return os.path.join(run_ledger.history_dir(), _PENDING_NAME)


def load_pending():
    """All queued awards (list of {uid, meta, user, ts}); expired ones dropped."""
    try:
        with open(pending_path(), encoding="utf-8") as f:
            items = json.load(f)
    except FileNotFoundError:
        return []
    except Exception:
        log.warning("could not read the pending account awards", exc_info=True)
        return []
    if not isinstance(items, list):
        return []
    cutoff = time.time() - _MAX_AGE_DAYS * 86400
    return [i for i in items
            if isinstance(i, dict) and i.get("uid") and i.get("ts", 0) >= cutoff]


def _save_pending(items):
    try:
        os.makedirs(run_ledger.history_dir(), exist_ok=True)
        path = pending_path()
        if not items:
            if os.path.exists(path):
                os.remove(path)
            return
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items[-_MAX_PENDING:], f, indent=1)
        os.replace(tmp, path)
    except Exception:
        log.warning("could not write the pending account awards", exc_info=True)


def add_pending(uid, meta, username, gauge=None):
    """Keep a run for ``username`` to send later (idempotent per uid). ``gauge``
    stays local until the run is awarded (then it is reported, anonymously)."""
    if not uid or not user_key(username):
        return
    items = [i for i in load_pending() if i.get("uid") != uid]
    item = {"uid": uid, "meta": meta, "user": user_key(username), "ts": time.time()}
    if gauge:
        item["gauge"] = list(gauge)
    items.append(item)
    _save_pending(items)


def pending_for(username):
    """The queued runs of this user, oldest first."""
    key = user_key(username)
    return [i for i in load_pending() if i.get("user") == key]


def remove_pending(uid):
    items = load_pending()
    kept = [i for i in items if i.get("uid") != uid]
    if len(kept) != len(items):
        _save_pending(kept)
