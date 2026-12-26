"""``AcceleratorAccountClient`` - the CWatM account over IIASA's Accelerator login.

The ``AccountWorker`` calls ``getattr(client, op)(*args)`` on one thread; each method
returns what the main window and the dialogs expect (the status dict, an answer) or raises
``AccountError``:

- **identity** - restore / login / logout: the Accelerator login (fast, no service call);
- **points and badges** - ``award_run`` / ``get_status`` / ``touch_activity`` call the
  CWatM points service (``accelerator_backend/``, an Accelerator interactive routine)
  with the user's access token. A sleeping service needs 1-2 minutes to wake, so the
  waits are long and an unreachable service is ``offline`` (the offline queue retries);
- the leaderboard, Shop, rewards, Academy progress, feature badges and the Field Test are
  routes of the same service;
- run locations (anonymous 0.5° cells, only with consent) and the public world-map data;
- ``export_data`` / ``delete_account`` act on the data the service stores (never on the
  Accelerator account); a ``not_available`` answer (service address unset) is treated by
  the UI like any other failed request.

Login is the device flow in ``accelerator_auth``: the user opens the Accelerator
login page in a browser, gets a short code and types it into the GUI.

Synchronous, network I/O - used from the ``AccountWorker`` thread only.
"""

from src.gui.utils import accelerator_auth as auth
from src.gui.utils import accelerator_config as config
from src.gui.utils.account_errors import MESSAGES, AccountError, shop_refusal
from src.gui.utils.gui_log import get_logger

log = get_logger("accelerator_account_client")

import re
import threading
import time

_STATUS_TIMEOUT_S = 30
# No request waits longer for its answer: the waiting for a sleeping service (1-2 minutes)
# is done by ``_wake_service``, and a request whose connection hangs is sent once more
# instead of holding every later one (a finished run stayed at "+1" for minutes).
_WAKE_TIMEOUT_S = 30
_CLAIM_TIMEOUT_S = 20          # the service answers within ~10 s (its identity check)
# An Accelerator app that slept (no visitor for IDLE_TIMEOUT_MINUTES of its job config) is
# not started by a plain request: the wkube gateway answers every path with an HTML 503
# "Starting your app" page, and only that page's script starts the app - it POSTs the
# page's one-time ``ticket`` to ``/_wkube/wake`` every few seconds and follows the
# ``state`` it gets back. ``_wake_service`` does the same, then waits for /health and the
# request repeats itself.
_WAKE_WAIT_S = 180
_WAKE_POLL_S = 3               # the start page asks again every 3 s while "starting"
_WAKE_RETRY_AFTER_S = 120      # after a wake that failed, later calls fail fast for this long
_WAKE_PATH = "/_wkube/wake"
_TICKET_RE = re.compile(r"""\bticket\s*=\s*["']([^"']+)["']""")
# A sleeping app always gets the start page (503 + ticket). 502 / 504 / Cloudflare's 52x
# come from the proxy in front of the gateway: the service is broken, not asleep, and no
# wake request helps - so a few such answers in a row end the wait at once.
_GATEWAY_DOWN = frozenset({502, 504}) | frozenset(range(520, 531))
_WAKE_DOWN_TRIES = 3
_wake_cancel = threading.Event()       # set by cancel_wake(): a running wait ends now


def cancel_wake():
    """End a wait for the service now (any thread) - e.g. the user logs out meanwhile."""
    _wake_cancel.set()
# Measured (job 27485): an app started by a plain request, which it answered 20 s later, was still
# stopped after 15 minutes as "no visitor", while a browser visit kept an app for 23 hours. The
# visit that wakes the app therefore looks like a browser's.
_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
}
_wake_failed_at = [float('-inf')]      # monotonic time of the last failed wake

_NOT_AVAILABLE = "The CWatM points service is not configured in this version."


class _Asleep(AccountError):
    """The service did not answer in a way that means "up" (nothing, an empty 5xx or the
    gateway's "starting your app" page): it may be asleep and a visit can wake it."""


def _health(http, base):
    """``(up, ticket, status)``: ``up`` when ``/health`` answers ``{"ok": true}``; else
    the start page's wake ticket (None when the answer was not that page) and the HTTP
    status."""
    res = http.request("GET", base + "/health", timeout=15, headers=_BROWSER_HEADERS)
    if res.status_code == 200:
        try:
            data = res.json()
        except ValueError:
            data = None
        if isinstance(data, dict) and data.get("ok"):
            return True, None, res.status_code
    match = _TICKET_RE.search(getattr(res, "text", "") or "")
    return False, (match.group(1) if match else None), res.status_code


def _ask_to_start(http, base, ticket):
    """One ``POST /_wkube/wake`` as the start page sends it -> the gateway's JSON answer
    (``{"state": "starting" | "ready" | "cooling_down" | ..., "ticket": ...}``)."""
    headers = {"User-Agent": _BROWSER_HEADERS["User-Agent"],
               "Accept": "application/json",
               "Origin": base, "Referer": base + "/"}
    res = http.request("POST", base + _WAKE_PATH, data={"ticket": ticket}, timeout=15,
                       headers=headers)
    try:
        reply = res.json()
    except ValueError:
        reply = None
    return reply if isinstance(reply, dict) else {}


# The gateway's answers that mean "this start will not come up now": stop waiting.
_WAKE_GIVE_UP = {
    "cooling_down": "the app failed to start (the gateway retries later; see the job log)",
    "rate_limited": "too many apps were started from this network",
    "not_found": "the gateway does not know this app any more",
}


def _wake_service(base, requests):
    """Start a sleeping service the way the gateway's start page does, then wait until
    ``/health`` answers ``{"ok": true}``. True when the service is up. After a failed wake
    the next calls return False at once for ``_WAKE_RETRY_AFTER_S``, so a service that is
    really down does not hold every call. ``_WAKE_DOWN_TRIES`` answers in a row from the
    proxy in front of the gateway (``_GATEWAY_DOWN``) end the wait at once, and so does
    ``cancel_wake()``."""
    if _WAKE_WAIT_S <= 0 or time.monotonic() - _wake_failed_at[0] < _WAKE_RETRY_AFTER_S:
        return False
    log.info("the points service looks asleep - waiting for it to wake up")
    _wake_cancel.clear()
    # One session, so the gateway's cookies (if it sets any) go with the wake requests.
    session = getattr(requests, "Session", None)
    http = session() if session else requests
    deadline = time.monotonic() + _WAKE_WAIT_S
    ticket, stage, down = None, None, 0
    try:
        while True:
            try:
                if ticket is None:
                    up, ticket, status = _health(http, base)
                    if up:
                        log.info("the points service is awake")
                        return True
                    down = down + 1 if ticket is None and status in _GATEWAY_DOWN else 0
                    if down >= _WAKE_DOWN_TRIES:
                        log.warning("the points service is down, not asleep (HTTP %s from "
                                    "the proxy, no start page) - not waiting", status)
                        break
                if ticket is not None:
                    reply = _ask_to_start(http, base, ticket)
                    state = reply.get("state")
                    ticket = reply.get("ticket") or ticket
                    if state in ("ready", "bad_ticket"):
                        # ready: confirm on /health next round; bad_ticket: the page
                        # served then brings a new one
                        ticket = None
                    elif state in _WAKE_GIVE_UP:
                        log.warning("the points service cannot be started: %s (%s)",
                                    _WAKE_GIVE_UP[state], reply.get("retry_after", "?"))
                        break
                    elif state == "starting" and reply.get("stage") != stage:
                        stage = reply.get("stage")
                        log.info("the points service is starting (%s)", stage)
            except (requests.RequestException, ValueError):
                log.debug("wake: the gateway is not answering yet", exc_info=True)
            if time.monotonic() >= deadline:
                break
            if _wake_cancel.wait(_WAKE_POLL_S):
                # not a failed wake: the next call (e.g. after a new login) may wait again
                log.info("the wait for the points service was cancelled")
                return False
    finally:
        if http is not requests:
            http.close()
    _wake_failed_at[0] = time.monotonic()
    log.info("the points service did not wake up")
    return False


def _translate(exc):
    """``AcceleratorAuthError`` -> ``AccountError`` (same codes the UI branches on)."""
    code = getattr(exc, "code", "server_error")
    if code not in ("offline", "invalid_code", "not_logged_in", "session_expired"):
        code = "server_error"
    return AccountError(code, str(exc), detail=repr(exc))


def _profile_forgotten(me):
    """The service has no profile for this user: new to it, or lost when it restarted. A
    profile somebody saved holds the agreed privacy version, also with every tick off."""
    profile = me.get("profile")
    return (isinstance(profile, dict) and "privacy_version" in profile
            and not any(profile.get(k) for k in ("privacy_version", "display_name", "country",
                                                 "show_on_leaderboard", "share_locations")))


class AcceleratorAccountClient:
    def __init__(self, remember=True):
        self._remember = bool(remember)

    # ---- settings ------------------------------------------------------------------
    _me = None                              # who is logged in (Accelerator's answer)

    def set_remember(self, remember):
        """Stay logged in across GUI restarts - or forget the stored token now."""
        self._remember = bool(remember)
        if not self._remember:
            auth.logout()

    # ---- identity ------------------------------------------------------------------
    def _status(self):
        """The logged-in user as the status dict the UI reads (no points yet:
        ``identity_only`` until the points service has answered)."""
        me = self._me                       # asked once per login: saves a request each time
        if me is None:
            try:
                me = self._me = auth.who_am_i()
            except auth.AcceleratorAuthError as exc:
                raise _translate(exc) from exc
        name = (me.get("full_name") or me.get("email") or "").strip() or "Account"
        return {
            "profile": {"username": name, "full_name": me.get("full_name") or "",
                        "uid": me.get("uid")},
            "email": me.get("email") or "",
            "uid": me.get("uid"),
            "roles": me.get("roles") or [],
            "earned_points": 0, "balance": 0,
            "badges": [], "purchases": [], "next_badge": None,
            "identity_only": True,
        }

    def restore(self):
        """Log in again from the stored login - ``None`` when none is stored."""
        self._me = None
        if not auth.is_logged_in():
            return None
        return self._status()

    def login(self, code):
        """Redeem the code from the Accelerator login page and return the status."""
        self._me = None
        try:
            auth.redeem_device_code((code or "").strip())
        except auth.AcceleratorAuthError as exc:
            raise _translate(exc) from exc
        return self._status()

    def logout(self):
        self._me = None
        auth.logout()

    def get_status(self):
        return self._with_points(self._status(), _STATUS_TIMEOUT_S)

    def touch_activity(self, privacy_version=None):
        """A login = the GUI is in use: the service settles the point decay due and
        restarts the clock (waits for a sleeping service). ``privacy_version`` = the
        privacy notice the user agreed to at the login (kept as the proof of consent).
        The status, plus ``decayed_points`` / ``inactive_weeks``."""
        body = {"privacy_version": privacy_version} if privacy_version else {}
        # /touch writes the agreed version into the profile, so whether the service lost
        # the profile can only be seen before it
        forgotten = _profile_forgotten(self._call("GET", "/me", timeout=_WAKE_TIMEOUT_S))
        status = self._merged(self._call("POST", "/touch", body, _WAKE_TIMEOUT_S))
        status["profile_forgotten"] = forgotten
        return status

    # ---- the points service --------------------------------------------------------
    def _call(self, method, path, body=None, timeout=_STATUS_TIMEOUT_S, public=False):
        """One request to the points service -> the JSON answer, or ``AccountError``.
        ``public``: anonymous totals the service answers without a login (world map,
        Field Test record) - the token is sent when there is one, never required.
        A service that looks asleep is started the way the gateway's start page does it
        (``_wake_service``) and the request is sent once more when it is up."""
        base = config.points_service_url()
        if not base:
            raise AccountError("not_available", _NOT_AVAILABLE)
        import requests
        try:
            return self._call_once(base, requests, method, path, body, timeout, public)
        except _Asleep:
            if not _wake_service(base, requests):
                raise
        return self._call_once(base, requests, method, path, body, timeout, public)

    def _call_once(self, base, requests, method, path, body, timeout, public):
        token = None
        try:
            token = auth.get_access_token()
        except auth.AcceleratorAuthError as exc:
            if not public:
                raise _translate(exc) from exc
        try:
            res = requests.request(method, base + path, json=body, timeout=timeout,
                                   headers={"x-authorization": token} if token else {})
        except requests.RequestException as exc:           # unreachable / still waking up
            raise _Asleep("offline", detail=repr(exc)) from exc
        try:
            data = res.json()
        except ValueError:
            data = None                 # e.g. the "starting your app" page, not an answer
        if res.status_code == 401:
            raise AccountError("session_expired")
        if res.status_code == 429:
            raise AccountError("rate_limited")
        if isinstance(data, dict) and data.get("error") in ("identity_unavailable", "internal"):
            # the service answered: say what it says instead of "waking up"
            reason = str(data.get("reason") or "?")[:120]
            code = "offline" if data["error"] == "identity_unavailable" else "server_error"
            raise AccountError(code, MESSAGES[data["error"]].format(reason=reason),
                               detail=f"HTTP {res.status_code} {data['error']}: {reason}")
        if res.status_code >= 500 and res.status_code != 500:
            raise _Asleep("offline", MESSAGES["waking"], detail=f"HTTP {res.status_code}")
        if data is None:
            raise _Asleep("offline", MESSAGES["waking"], detail="not a JSON answer")
        if not res.ok or not isinstance(data, dict):
            raise AccountError("server_error", detail=f"HTTP {res.status_code}")
        return data

    @staticmethod
    def _apply_points(status, me):
        """Merge the service's view (points, badges, purchases, profile settings)."""
        status.pop("identity_only", None)
        status["profile_forgotten"] = _profile_forgotten(me)
        for key in ("earned_points", "counted_runs", "balance", "badges", "next_badge",
                    "ladder", "purchases", "last_decay"):
            if key in me:
                status[key] = me[key]
        if isinstance(me.get("profile"), dict):           # opt-in, name, country, academy
            status["profile"] = {**status["profile"], **me["profile"]}
        return status

    def _with_points(self, status, timeout):
        return self._apply_points(status, self._call("GET", "/me", timeout=timeout))

    def _merged(self, answer):
        """A service answer that carries the status (buy, rewards): the identity part
        plus the answer - its own keys (``status``, ``item``, ...) are kept."""
        status = self._apply_points(self._status(), answer)
        return {**status, **{k: v for k, v in answer.items() if k not in status}}

    def update_profile(self, show_on_leaderboard=None, display_name=None, country=None,
                       share_locations=None, **_ignored):
        """Leaderboard opt-in, the name and country shown there, the run-location
        consent: only what is given changes. Answers the status."""
        body = {k: v for k, v in (("show_on_leaderboard", show_on_leaderboard),
                                  ("display_name", display_name), ("country", country),
                                  ("share_locations", share_locations)) if v is not None}
        self._call("POST", "/profile", body, _STATUS_TIMEOUT_S)
        return self.get_status()

    # ---- run locations (anonymous, ~50 km cells; consent is checked by the service) -----
    def record_location(self, lon, lat):
        return self._call("POST", "/location", {"lon": lon, "lat": lat})

    def get_run_locations(self):
        rows = self._call("GET", "/run_locations", timeout=_WAKE_TIMEOUT_S,
                          public=True).get("rows") or []
        return [{"lon": float(r["lon"]), "lat": float(r["lat"]), "runs": int(r["runs"])}
                for r in rows]

    def get_user_locations(self):
        """The 'where users are' layer is not offered - nobody's own location is kept."""
        return []

    def get_leaderboard(self, limit=100):
        """The users who opted in, best first (``is_me`` marks the caller's row)."""
        rows = self._call("GET", "/leaderboard", timeout=_STATUS_TIMEOUT_S).get("rows")
        return rows[:limit] if isinstance(rows, list) else []

    def get_badges(self):
        """The whole river-badge ladder."""
        return self._call("GET", "/me", timeout=_STATUS_TIMEOUT_S).get("ladder") or []

    def award_run(self, _uid, meta):
        """A finished full run: one point per distinct setup (the service decides)."""
        meta = meta or {}
        return self._call("POST", "/claim",
                          {"settings_hash": meta.get("settings_hash"),
                           "timesteps": meta.get("timesteps")}, _CLAIM_TIMEOUT_S)

    # ---- the user's data: export and deletion ---------------------------------------------
    def export_data(self):
        """Everything the points service stores for this user (one JSON document)."""
        return self._call("GET", "/export")

    def reset_history(self):
        """Reset the CWatM history: everything the points service stores for this user is
        deleted; the user stays logged in, with no points. The Accelerator account itself
        is Accelerator's and is not touched."""
        self._call("POST", "/delete", {"confirm": True})
        return self.get_status()

    def delete_account(self, *_ignored):
        """Delete everything the points service stores for this user, then log out. The
        Accelerator account itself is Accelerator's and is not touched."""
        self._call("POST", "/delete", {"confirm": True})
        auth.logout()
        return {"status": "deleted"}

    # ---- the Shop and rewards --------------------------------------------------------
    def get_shop_items(self):
        return self._call("GET", "/shop").get("items") or []

    def buy(self, item_code):
        """A refusal (not enough points, no Breg badge yet, ...) raises with its message."""
        code = (item_code or "").strip().lower()
        if not code:
            raise AccountError("invalid_input", "No item chosen.")
        answer = self._call("POST", "/buy", {"item": code})
        refusal = shop_refusal(answer)
        if refusal is not None:
            raise refusal
        return self._merged(answer)

    def claim_reward(self, reward):
        return self._merged(self._call("POST", "/reward", {"reward": str(reward)}))

    def reset_reward(self, reward):
        return self._merged(self._call("POST", "/reward/reset", {"reward": str(reward)}))

    # ---- the Academy ------------------------------------------------------------------
    def academy_complete_level(self, level):
        return self._call("POST", "/academy", {"level": int(level)})

    def academy_reset(self):
        return self._call("POST", "/academy/reset", {})

    # ---- feature badges ---------------------------------------------------------------
    def get_feature_badges(self):
        return self._call("GET", "/feature_badges")

    def record_feature_run(self, feature, meta):
        meta = meta or {}
        return self._call("POST", "/feature", {
            "feature": str(feature), "settings_hash": meta.get("settings_hash"),
            "timesteps": meta.get("timesteps")}, _WAKE_TIMEOUT_S)

    # ---- the Field Test ---------------------------------------------------------------
    def get_field_test_record(self):
        return self._call("GET", "/field_test/record", timeout=_WAKE_TIMEOUT_S, public=True)

    def get_field_test_highscore(self):
        return self._call("GET", "/field_test")

    def field_test_submit_score(self, score, initials=None):
        return self._call("POST", "/field_test",
                          {"score": int(score), "initials": initials or None})

    def close(self):
        """GUI is closing: without "stay logged in" the stored login goes with it."""
        if not self._remember:
            auth.logout()
