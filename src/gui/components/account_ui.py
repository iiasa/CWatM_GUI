"""The CWatM account in the main window - the menu-bar button and the login state.

``AccountMixin`` (mixed into ``CWatMMainWindow``) owns:

- the **account button** in the menu bar's right corner, left of the ⋮ button:
  "Log in" when logged out, "<username> · <points> pt" when logged in; a click opens
  the login dialog or the account window (``src/gui/widgets/account_dialogs.py``);
- the one ``AccountWorker`` (created lazily, so nothing network-related loads at
  startup) and the login state every window reads. Its client is the Accelerator
  login (``accelerator_account_client``); the operations that need the points ledger
  answer ``not_available`` until it is built;
- the automatic re-login at startup: only when the last session stored a login
  (``account/remembered``), started ``_RESTORE_DELAY_MS`` after construction so it
  never competes with the window coming up.

States: ``logged_out`` · ``restoring`` (re-login in flight) · ``logged_in`` ·
``offline`` (a login is stored but the server cannot be reached - kept, retried on
the next click). The account is optional: nothing else in the GUI depends on it.

QSettings keys: ``account/remember`` (Preferences: stay logged in, default on),
``account/remembered`` (a login token is stored in the keyring - avoids starting the
account worker at startup for users who never logged in), ``account/count_runs``
(Preferences: count my runs, used by the run hook).
"""

import hashlib
import hmac
import json
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QToolButton, QMessageBox

from src.gui import __version__ as GUI_VERSION
from src.gui.utils import (academy_progress, account_config, account_runs, i18n,
                           account_shop, run_ledger)
from src.gui.utils.gui_log import get_logger

log = get_logger("account_ui")

_RESTORE_DELAY_MS = 2500
# A run that could not be sent (service asleep / waking, no network) is tried again by
# itself: every _AWARD_RETRY_MS, at most _AWARD_RETRY_MAX times (~9 min), so a waking
# service never needs a new login from the user.
_AWARD_RETRY_MS = 45000
_AWARD_RETRY_MAX = 12
# After those quick tries a waiting run is still not given up: one more try every
# _AWARD_SLOW_RETRY_MS for as long as the GUI is open and logged in, so a service that
# comes back hours later (or is restarted by hand) is found without a new start.
_AWARD_SLOW_RETRY_MS = 5 * 60 * 1000

# Worker operations whose result is the full status dict of the logged-in user.
_STATUS_OPS = {"restore", "login", "get_status", "update_profile", "buy",
               "touch_activity", "reset_history"}
# ...of those, the ones that start a session: the offline queue is sent after them.
_LOGIN_OPS = {"restore", "login"}
# earlier runs' locations sent at one login: below the service's 20 a day per user
# (game.LOCATIONS_PER_DAY), so the runs of that day still have room
_LOCATIONS_PER_LOGIN = 15
# Interactive logins after which the one-time run-location question is asked.
_ASK_LOCATION_OPS = {"login"}
# award_run answers that settle a run for good (anything else = try again later).
_AWARD_FINAL = {"awarded", "duplicate", "too_short", "daily_limit", "invalid_run_uid",
                "same_settings", "no_settings_hash"}


def award_messages(result):
    """Output-box lines for an award_run answer (pure - tested). Empty = say nothing."""
    status = (result or {}).get("status")
    if status == "awarded":
        pts = result.get("points_awarded", 1)
        total = result.get("total_points", result.get("earned_points", "?"))
        lines = [f"CWatM account: points +{pts}, droplets +{pts} for this run "
                 f"(points in total: {total})."]
        for badge in result.get("new_badges") or []:
            lines.append(f"CWatM account: 🏅 new badge - {badge.get('name')}!")
        return lines
    if status == "too_short":
        return [f"CWatM account: this run is too short to earn a point (at least "
                f"{result.get('min_timesteps', '?')} timesteps)."]
    if status == "same_settings":
        return ["CWatM account: these settings already earned a point - change the "
                "model setup (not only Title, PathOut or the outputs) to earn another."]
    if status == "no_settings_hash":
        return ["CWatM account: the settings of this run could not be read - it earns "
                "no point."]
    if status == "daily_limit":
        return [f"CWatM account: daily limit reached ({result.get('daily_run_cap', '?')}"
                " counted runs per day) - this run earns no point."]
    return []


DECAY_RULE = ("Your droplets shrink while CWatM GUI is not used: -3 % after one week, "
              "then -5 % of what is left every further week - never below 5 droplets. "
              "Logging in keeps them; your points and badges never shrink.")


def decay_message(result):
    """Output-box line after a login whose touch_activity recorded a decay (pure -
    tested). Empty = nothing decayed."""
    pts = int((result or {}).get("decayed_points") or 0)
    if pts <= 0:
        return ""
    weeks = int(result.get("inactive_weeks") or 0)
    return (f"CWatM account: droplets -{pts} - weeks without using CWatM GUI: {weeks}. "
            "Log in at least once a week to keep your droplets.")


def account_button_text(state, status, waiting=0):
    """Label of the menu-bar account button (pure - tested). ``waiting`` = runs finished
    but not yet counted by the service (it may be waking up): shown as ``+n``, so nobody
    has to wait to see that a run is not lost."""
    if state == "logged_in" and status:
        name = (status.get("profile") or {}).get("username") or "Account"
        # the points earned (ranks, badges) and the droplets to spend
        more = f" (+{waiting})" if waiting else ""
        if status.get("identity_only") and "last_known" not in status:
            return f"{name} · …"                 # the points service has not answered yet
        return (f"{name} · {account_shop.earned(status)} pt{more} · "
                f"💧{account_shop.balance(status)}")
    if state == "restoring":
        return "Logging in…"
    if state == "offline":
        return "Account (offline)"
    return "Log in"


def account_button_tooltip(state, status):
    """Tooltip of the account button: badges and the next goal (pure - tested)."""
    if state == "logged_in" and status:
        badges = [b.get("name", "") for b in status.get("badges") or []]
        earned = account_shop.earned(status)
        lines = [i18n.tr(f"Logged in as {(status.get('profile') or {}).get('username', '')}"),
                 i18n.tr(f"Points: {earned}"),
                 i18n.tr(f"Droplets: {account_shop.balance(status)}")]
        lines.append(i18n.tr(f"Badges: {', '.join(badges)}" if badges else "Badges: none yet"))
        nxt = status.get("next_badge")
        if nxt:
            # badges follow the EARNED points - spending never moves the goal
            missing = max(0, nxt.get("points_required", 0) - earned)
            lines.append(i18n.tr(f"Next badge: {nxt.get('name')} "
                                 f"(points still needed: {missing})"))
        lines.append(i18n.tr("Click to open your account"))
        return "\n".join(lines)
    if state == "offline":
        return ("Your CWatM account could not be reached (no connection).\n"
                "Click to try again.")
    if state == "restoring":
        return "Logging in to your CWatM account…"
    return ("Log in to your CWatM account (optional) - full CWatM runs earn points "
            "and river badges")


def _field_test_signature(key, score, initials):
    """Signs a remembered Field Test score (``key`` names the user), so that a number typed
    into the registry is not sent to the service. It stops a simple edit only: whoever reads
    this code can sign a score too."""
    return hmac.new(b"CWatM Academy Field Test", f"{key}|{score}|{initials}".encode("utf-8"),
                    hashlib.sha256).hexdigest()


class AccountMixin:
    """Menu-bar account button + login state for CWatMMainWindow."""

    # ---- construction ------------------------------------------------------------
    def _create_account_button(self):
        """The account button for the menu bar's corner (menu_builder places it)."""
        btn = QToolButton()
        btn.setObjectName("accountButton")
        btn.setAutoRaise(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self.open_account())
        self._account_button = btn
        return btn

    def _create_shop_button(self):
        """The Shop button, left of the account button (menu_builder places it).
        Hidden until a logged-in user holds the Breg badge (shop_visible)."""
        btn = QToolButton()
        btn.setObjectName("shopButton")
        btn.setText("Shop")
        btn.setToolTip("Spend the droplets of your CWatM account - skill levels and "
                       "animals for the live discharge plot")
        btn.setAutoRaise(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self.open_shop())
        btn.setVisible(False)
        self._shop_button = btn
        return btn

    def shop_visible(self):
        """The Shop is there only while logged in AND holding the Breg badge."""
        return (account_config.is_configured()
                and getattr(self, "_account_state", None) == "logged_in"
                and account_shop.has_shop_badge(self._account_status))

    def open_shop(self):
        if not self.shop_visible():
            return
        try:
            from src.gui.widgets import shop_window
            shop_window.open_shop(self)
        except Exception:
            log.warning("could not open the shop", exc_info=True)

    def _init_account(self):
        """Called once at the end of __init__: set the initial state and, when the
        last session stored a login, schedule the background re-login."""
        self._account_state = "logged_out"
        self._account_status = None
        self._account_worker_obj = None
        # award_run requests in flight, in submit order: (uid, meta, user). The worker
        # answers strictly in order, and only this mixin submits award_run, so the
        # oldest entry is always the one an answer belongs to.
        self._award_fifo = []
        self._award_noted = set()        # runs whose "could not be counted" was said already
        self._award_retry_left = _AWARD_RETRY_MAX
        if not account_config.is_configured():
            self._update_account_button()
            self._account_button.setVisible(False)
            wm = getattr(self, "_world_map_action", None)
            if wm is not None:
                wm.setVisible(False)        # no server - nothing to show
            return
        # Every recorded run (main / Windowed / Batch) reaches _on_run_recorded.
        run_ledger.add_listener(self._on_run_recorded)
        # CWatM Academy keeps its progress in the profile while linked + logged in
        academy_progress.set_remote(self)
        if self._stored_login():
            self._account_state = "restoring"
            QTimer.singleShot(_RESTORE_DELAY_MS, self._account_restore)
        self._update_account_button()

    def _stored_login(self):
        return self.account_remember() and self._settings.value(
            "account/remembered", False, type=bool)

    def levels_unlocked(self):
        """Is a CWatM account login in place (the CWatM Academy's rule from Level 4
        on)? A stored login still being restored (or unreachable offline) counts as
        logged in, so a network hiccup does not lock anything. Without an account
        server (no key configured) nobody could log in, so it is always true.
        Which skill LEVELS may be used is ``level_allowed`` - they are bought."""
        if not account_config.is_configured():
            return True
        state = getattr(self, "_account_state", None)
        if state is None:                  # before _init_account: the restore to come
            return self._stored_login()
        return state != "logged_out"

    # ---- Shop entitlements (what the user owns) -------------------------------------
    def owned_items(self):
        """The Shop item codes this user may use, or None = everything (no account
        server configured). Logged in: from the status. A stored login being
        restored / offline: the copy cached at the last successful status, so a
        network hiccup does not demote anyone. Logged out: nothing."""
        if not account_config.is_configured():
            return None
        state = getattr(self, "_account_state", None)
        if state == "logged_in" and self._account_status is not None:
            if "purchases" not in self._account_status:
                return None                # a server without the Shop: as before
            if self._account_status.get("identity_only"):
                return self._cached_owned()       # not answered yet: nobody is demoted
            return account_shop.owned(self._account_status)
        if state in ("offline", "restoring") or (state is None and self._stored_login()):
            return self._cached_owned()
        return set()

    def _owned_cache_key(self, user):
        return f"account/owned/{account_runs.user_key(user)}"

    def _cached_owned(self):
        """The purchases cached for the stored login - None (= unknown, nothing
        locked) when no status has been cached yet, e.g. the first start after the
        Shop arrived: a logged-in Expert must not flash to Beginner while the
        re-login runs. The cache is a convenience; the server decides purchases."""
        user = self._settings.value("account/last_user", "")
        if not user:
            return set()
        key = self._owned_cache_key(user)
        if not self._settings.contains(key):
            return None
        cached = self._settings.value(key, [])
        if isinstance(cached, str):
            cached = [cached] if cached else []
        return {str(c) for c in cached or []}

    # What the points service said last, shown at the next login until it answers again
    # (a second or two; 1-2 minutes when it sleeps). Only for display: it decides nothing.
    _POINT_KEYS = ("earned_points", "balance", "badges", "next_badge", "ladder",
                   "purchases", "last_decay")

    def _last_points(self, status):
        """Remember the points of a service answer; fill a login answer (which only names
        the user) with the remembered ones."""
        name = (status.get("profile") or {}).get("username")
        if not name:
            return
        key = f"account/last_points/{account_runs.user_key(name)}"
        if not status.get("identity_only"):
            self._settings.setValue(key, json.dumps(
                {k: status[k] for k in self._POINT_KEYS if k in status}))
            return
        try:
            known = json.loads(self._settings.value(key, "") or "{}")
        except (TypeError, ValueError):
            known = {}
        if isinstance(known, dict) and known:
            status.update({k: known[k] for k in self._POINT_KEYS if k in known},
                          last_known=True)

    def _cache_owned(self, status):
        name = (status.get("profile") or {}).get("username")
        if name and "purchases" in status and not status.get("identity_only"):
            self._settings.setValue(self._owned_cache_key(name),
                                    sorted(account_shop.owned(status)))

    def cheat_levels(self):
        """Preferences ▸ Account ▸ Cheat: every level open for THIS session only."""
        return bool(getattr(self, "_cheat_levels", False))

    def _set_cheat_levels(self, value):
        """Session-only by design: kept in memory, never written to QSettings, so
        every start of the GUI begins with it off (shop.md decision 10)."""
        self._cheat_levels = bool(value)
        refresh = getattr(self, "_refresh_experience_level", None)
        if refresh is not None:
            refresh()

    def level_allowed(self, level):
        """May this skill level be used? Beginner always; Advanced / Expert when
        bought (or granted), when the Cheat tick is on, or without an account
        server."""
        if level == "Beginner" or self.cheat_levels():
            return True
        owned = self.owned_items()
        if owned is None:
            return True
        return account_shop.LEVEL_CODES.get(level) in owned

    def cheat_animals(self):
        """Preferences ▸ Account ▸ Cheat (animals): every animal usable, this session."""
        return bool(getattr(self, "_cheat_animals", False))

    def _set_cheat_animals(self, value):
        """Session-only like the level Cheat: never written to QSettings."""
        self._cheat_animals = bool(value)
        refresh = getattr(self, "_refresh_animal", None)
        if refresh is not None:
            refresh()

    def owned_animals(self):
        """The sparkline animals (discharge_sparkline.animal_names()) this user may
        show - all of them without an account server or with the Cheat tick; none
        logged out. An animal with no Shop item (e.g. an image-only one) is never
        owned - only the Cheat opens it."""
        from src.gui.widgets.discharge_sparkline import animal_names, shop_name
        names = animal_names()
        if self.cheat_animals():
            return names
        owned = self.owned_items()
        return [name for name in names if owned is None
                or account_shop.ANIMAL_CODES.get(shop_name(name)) in owned]

    # ---- worker ------------------------------------------------------------------
    def account_worker(self):
        """The one AccountWorker (started on first use)."""
        if self._account_worker_obj is None:
            from src.gui.utils.account_worker import AccountWorker
            worker = AccountWorker(remember=self.account_remember(), parent=self)
            worker.succeeded.connect(self._on_account_succeeded)
            worker.failed.connect(self._on_account_failed)
            worker.start()
            self._account_worker_obj = worker
        return self._account_worker_obj

    def _stop_account_worker(self):
        run_ledger.remove_listener(self._on_run_recorded)
        retry = getattr(self, "_award_retry_timer", None)
        if retry is not None:
            retry.stop()
        academy_progress.set_remote(None)
        worker = getattr(self, "_account_worker_obj", None)
        if worker is None:
            return
        try:
            worker.stop()
            if not worker.wait(3000):
                # Still inside a request (the first one may wait for a sleeping points
                # service, 1-2 minutes). The app is exiting and the thread
                # is a child of this window: destroyed while running, Qt aborts the
                # process - so end it here. Nothing it holds needs a clean close.
                log.info("account worker still busy at exit - terminating it")
                worker.terminate()
                worker.wait(1000)
        except RuntimeError:
            log.debug("account worker already gone", exc_info=True)

    def _account_restore(self):
        self.account_worker().submit("restore")

    # ---- state -------------------------------------------------------------------
    def account_status(self):
        """The logged-in user's status dict, or None."""
        return self._account_status if self._account_state == "logged_in" else None

    def account_remember(self):
        return self._settings.value("account/remember", True, type=bool)

    def account_count_runs(self):
        return self._settings.value("account/count_runs", True, type=bool)

    def _set_account_remember(self, value):
        """Preferences ▸ Account ▸ Stay logged in (and the login dialog's tick)."""
        value = bool(value)
        self._settings.setValue("account/remember", value)
        if value:
            # A worker not yet created picks the setting up when it is created.
            if self._account_worker_obj is not None:
                self.account_worker().submit("set_remember", True)
                if self._account_state == "logged_in":
                    self._settings.setValue("account/remembered", True)
        else:
            # Forgetting also drops a token stored by an earlier session.
            self._settings.setValue("account/remembered", False)
            self.account_worker().submit("set_remember", False)

    def _set_account_count_runs(self, value):
        self._settings.setValue("account/count_runs", bool(value))

    def _set_account_status(self, status):
        self._last_points(status)
        self._account_status = status
        self._account_state = "logged_in"
        if self.account_remember():
            self._settings.setValue("account/remembered", True)
        # Who the stored login belongs to - the offline queue is tagged with it while
        # the server cannot be reached (and nobody is logged in this session yet).
        name = (status.get("profile") or {}).get("username")
        if name:
            self._settings.setValue("account/last_user", name)
        self._cache_owned(status)          # used while offline / restoring
        self._update_account_button()

    def _account_username(self):
        return ((self._account_status or {}).get("profile") or {}).get("username")

    # ---- points for runs (S5) ------------------------------------------------------
    def _on_run_recorded(self, entry):
        """run_ledger listener: a run was recorded in the Journal of Runs."""
        self._check_modflow_reward(entry)
        self._check_feature_runs(entry)
        if not account_runs.qualifies(entry):
            self._note_unqualified(entry)
            return
        if not self.account_count_runs():
            return
        meta = account_runs.run_meta(entry, GUI_VERSION)
        # The gauge stays LOCAL with the request: it is reported (anonymously, on
        # its own) only once the server has answered this run with "awarded" - so
        # the run-location map holds only runs that earned a badge point.
        gauge = account_runs.location_of(entry)
        state = self._account_state
        if state == "logged_in":
            self._submit_award(entry["uid"], meta, self._account_username(), gauge)
        elif state in ("offline", "restoring"):
            # A login is stored but not (yet) reachable: keep the run for that user.
            user = self._settings.value("account/last_user", "")
            if user:
                account_runs.add_pending(entry["uid"], meta, user, gauge)
                log.info("run kept for the CWatM account (offline)")
        # logged out: runs do not count

    def _note_unqualified(self, entry):
        """A successful full run of a logged-in user that cannot be counted at all says
        so - a missing point must never be a silent one."""
        if (entry.get("success") and entry.get("kind") in account_runs.COUNTED_KINDS
                and not entry.get("settings_hash") and self.account_count_runs()
                and self._account_state == "logged_in"):
            self._account_note("CWatM account: this run is not counted - its settings "
                               "could not be read.")

    # ---- the mole: reward for the first successful run with coupled MODFLOW ----------
    _REWARD_PENDING_KEY = "account/reward_pending/" + account_shop.MODFLOW_REWARD
    _REWARD_HINT_KEY = "account/reward_hint_shown/" + account_shop.MODFLOW_REWARD

    def _check_modflow_reward(self, entry):
        """A successful coupled-MODFLOW run (main, Windowed or Batch) earns the mole,
        once per account (the server's claim_reward decides). Logged out / offline:
        kept on this computer and claimed at the next login."""
        if not (entry.get("success") and entry.get("modflow")):
            return
        if entry.get("kind") not in account_runs.COUNTED_KINDS:
            return
        if not account_config.is_configured():
            return                              # no account server: every animal open
        owned = self.owned_items()
        if owned and account_shop.ANIMAL_CODES[account_shop.MODFLOW_REWARD_ANIMAL] in owned:
            return                              # already has the mole
        if self._account_state == "logged_in":
            self.account_worker().submit("claim_reward", account_shop.MODFLOW_REWARD)
            return
        first = not self._settings.value(self._REWARD_PENDING_KEY, False, type=bool)
        self._settings.setValue(self._REWARD_PENDING_KEY, True)
        if first and not self._settings.value(self._REWARD_HINT_KEY, False, type=bool):
            self._settings.setValue(self._REWARD_HINT_KEY, True)
            QTimer.singleShot(300, self._show_reward_waiting)

    def _claim_pending_reward(self):
        """After a login: claim a reward earned while logged out / offline, and send
        the feature runs counted meanwhile."""
        if self._settings.value(self._REWARD_PENDING_KEY, False, type=bool):
            self.account_worker().submit("claim_reward", account_shop.MODFLOW_REWARD)
        self._send_pending_feature_runs()

    # ---- the feature badges: MoleFlow (coupled MODFLOW - bronze comes with the
    # mole), pySnowClim, Glacier OGGM. Bronze at the first counted run with the
    # feature on, silver at account_shop.MOLEFLOW_SILVER, gold at MOLEFLOW_GOLD - each
    # tier replaces the one before. A run counts under the SAME rules as a point for
    # a run (the server's record_feature_run): it qualifies like one (account_runs),
    # carries its settings fingerprint and enough timesteps, a setup counts once per
    # feature, and there is a daily cap. -------------------------------------------
    _FEATURE_QUEUE_KEY = "account/feature_runs_queue"     # [[feature, meta], ...]
    _OLD_PENDING_KEYS = ("account/modflow_runs_pending",  # counts without a fingerprint
                         "account/feature_runs_pending/")
    _FEATURE_QUEUE_MAX = 200

    def _check_feature_runs(self, entry):
        """A run with a feature on: sent like a run for points - only a qualifying
        one, only while "Count my full CWatM runs" is on; logged out / offline it is
        kept here (with its fingerprint) for the next login."""
        if not account_config.is_configured() or not account_runs.qualifies(entry):
            return
        if not self.account_count_runs():
            return
        meta = account_runs.run_meta(entry, GUI_VERSION)
        for feature in account_shop.FEATURE_BADGES:
            if not entry.get(feature):
                continue
            if self._account_state == "logged_in":
                self._submit_feature_run(feature, meta)
            else:
                self._queue_feature_runs([(feature, meta)])

    def _feature_queue(self):
        try:
            data = json.loads(self._settings.value(self._FEATURE_QUEUE_KEY, "[]") or "[]")
        except (TypeError, ValueError):
            data = []
        return [(f, m) for f, m in data
                if f in account_shop.FEATURE_BADGES and isinstance(m, dict)]

    def _queue_feature_runs(self, items):
        queue = (self._feature_queue() + list(items))[-self._FEATURE_QUEUE_MAX:]
        self._settings.setValue(self._FEATURE_QUEUE_KEY,
                                json.dumps([[f, m] for f, m in queue]))

    def _submit_feature_run(self, feature, meta):
        # the worker answers in submit order: the first in flight is the next answer
        if not hasattr(self, "_feature_in_flight"):
            self._feature_in_flight = []
        self._feature_in_flight.append((feature, meta))
        self.account_worker().submit("record_feature_run", feature, meta)

    def _recover_old_pending(self):
        """Runs kept as bare counts (before the fingerprint rule) are looked up in the
        Journal of Runs - the newest qualifying runs with that feature - and queued
        with their fingerprints; the server then applies the rules to them."""
        counts = {}
        old = self._settings.value(self._OLD_PENDING_KEYS[0], 0, type=int)
        if old > 0:
            counts["modflow"] = old
        self._settings.remove(self._OLD_PENDING_KEYS[0])
        for feature in account_shop.FEATURE_BADGES:
            key = self._OLD_PENDING_KEYS[1] + feature
            n = self._settings.value(key, 0, type=int)
            if n > 0:
                counts[feature] = counts.get(feature, 0) + n
            self._settings.remove(key)
        if not counts:
            return
        entries = run_ledger.load_entries()            # newest first
        items = []
        for feature, n in counts.items():
            runs = [e for e in entries if e.get(feature) and account_runs.qualifies(e)]
            items += [(feature, account_runs.run_meta(e, GUI_VERSION)) for e in runs[:n]]
        log.info("feature runs from the old pending counts: %s -> %d queued",
                 counts, len(items))
        if items:
            self._queue_feature_runs(items)

    def _send_pending_feature_runs(self):
        self._recover_old_pending()
        queue = self._feature_queue()
        self._settings.remove(self._FEATURE_QUEUE_KEY)
        for feature, meta in queue:
            self._submit_feature_run(feature, meta)

    # why a run did not count - the same reasons as for a point
    _FEATURE_NOT_COUNTED = {
        "same_settings": "these settings were counted for it already - change "
                         "something in the setup to count a run again",
        "too_short": "the run was too short",
        "daily_limit": "the daily limit of counted runs is reached",
        "no_settings_hash": "the run has no settings fingerprint",
    }

    def _on_feature_run_answer(self, result):
        if getattr(self, "_feature_in_flight", None):
            self._feature_in_flight.pop(0)
        result = result or {}
        feature, tier = result.get("feature"), result.get("tier")
        if feature not in account_shop.FEATURE_BADGES:
            return
        name, _prefix, needs = account_shop.FEATURE_BADGES[feature]
        reason = self._FEATURE_NOT_COUNTED.get(result.get("status"))
        if reason:
            self._account_note(f"CWatM account: this run with {needs} did not count "
                               f"for the {name} badge - {reason}.")
            return
        if not (result.get("new_tier") and tier):
            return
        runs = result.get("runs")
        self._account_note(f"CWatM account: the {tier} {name} badge is yours "
                           f"({runs} runs with {needs})!")
        # the MoleFlow bronze is announced together with the mole
        if not (feature == "modflow" and tier == "bronze"):
            QTimer.singleShot(300, lambda f=feature, t=tier, n=runs:
                              self._show_feature_badge(f, t, n))

    def _on_feature_run_failed(self, code):
        # not counted: kept on this computer, sent again at the next login - unless
        # the account cannot count it at all (not built for the Accelerator login yet)
        in_flight = getattr(self, "_feature_in_flight", None)
        if in_flight:
            run = in_flight.pop(0)
            if code != "not_available":
                self._queue_feature_runs([run])
        log.info("feature run not recorded: %s", code)

    def _show_feature_badge(self, feature, tier, runs):
        from src.gui.utils.badge_images import badge_pixmap
        name, _prefix, needs = account_shop.FEATURE_BADGES[feature]
        if tier == "bronze":
            text = (f"Congratulations on your first successful run with {needs}!\n\n"
                    f"You earned the bronze {name} badge. With "
                    f"{account_shop.MOLEFLOW_SILVER} such runs it turns silver, with "
                    f"{account_shop.MOLEFLOW_GOLD} gold.")
        else:
            text = (f"Congratulations - {runs} successful runs with {needs}!\n\n"
                    f"You earned the {tier} {name} badge. It replaces your "
                    f"{'bronze' if tier == 'silver' else 'silver'} one"
                    + (f" - the gold badge comes at {account_shop.MOLEFLOW_GOLD} runs."
                       if tier == "silver" else f" - the highest {name} badge."))
        box = QMessageBox(self)
        box.setWindowTitle(f"{name} badge: {tier.capitalize()}")
        box.setText(text + "\n\nSee it in the account window ▸ Addition.")
        pm = badge_pixmap(account_shop.feature_badge_image(feature, tier), 128,
                          dpr=self.devicePixelRatioF())
        if pm is not None:
            box.setIconPixmap(pm)
        else:
            box.setIcon(QMessageBox.Information)
        box.exec()

    def _on_reward_answer(self, result):
        result = result or {}
        if isinstance(result, dict) and "profile" in result:
            self._set_account_status(result)    # owns the mole now
        status = result.get("status")
        if status in ("granted", "already_owned", "unknown_reward"):
            self._settings.remove(self._REWARD_PENDING_KEY)
        if status == "granted":
            animal = account_shop.MODFLOW_REWARD_ANIMAL
            setter = getattr(self, "_set_animal", None)
            if setter is not None:
                try:
                    setter(animal)              # the reward goes straight on the plot
                except Exception:
                    log.debug("could not select the reward animal", exc_info=True)
            self._account_note(f"CWatM account: reward - the {animal} is yours!")
            QTimer.singleShot(300, self._show_mole_reward)

    def resend_journal_runs(self):
        """Preferences ▸ Account ▸ Re-send my runs from the Journal: every full run of the
        Journal of Runs (newest first, at most ``account_runs.MAX_PENDING``) goes to the
        account again - to get back points lost on the server, e.g. when the points
        service was restarted before it saved. Safe to repeat: the service counts one
        point per model setup and at most a few runs a day, so nothing counts twice; a
        run the daily limit stops is sent again by pressing the button tomorrow. Returns a
        short text for the caller."""
        user = self._account_username()
        if self._account_state != "logged_in" or not user:
            return "Log in first - then the runs of the Journal can be sent again."
        queued = 0
        seen = set()
        for entry in run_ledger.load_entries():          # newest first
            if queued >= account_runs.MAX_PENDING:
                break
            if not account_runs.qualifies(entry):
                continue
            meta = account_runs.run_meta(entry, GUI_VERSION)
            if meta.get("settings_hash") in seen:         # the service counts a setup once
                continue
            seen.add(meta.get("settings_hash"))
            account_runs.add_pending(entry["uid"], meta, user, account_runs.location_of(entry))
            queued += 1
        self._send_pending_awards()
        text = f"CWatM account: runs sent again from the Journal: {queued}."
        self._account_note(text)
        return text

    def reset_modflow_reward(self):
        """Preferences ▸ Account ▸ Reset MODFLOW reward: forget the mole, so the next
        successful coupled-MODFLOW run earns it again (with its popup). Clears the
        local notes at once; the mole itself is removed on the server (needs a login).
        Returns a short text for the caller to show."""
        self._settings.remove(self._REWARD_PENDING_KEY)
        self._settings.remove(self._REWARD_HINT_KEY)
        if self._account_state == "logged_in":
            self.account_worker().submit("reset_reward", account_shop.MODFLOW_REWARD)
            return "Resetting the MODFLOW reward - the mole is being taken back."
        return ("The local reward notes are cleared. Log in to take the mole back "
                "from your account as well.")

    def _on_reward_reset(self, result):
        result = result or {}
        if isinstance(result, dict) and "profile" in result:
            self._set_account_status(result)    # the mole is gone -> animal refresh
        if result.get("status") == "reset":
            self._account_note("CWatM account: MODFLOW reward reset - the next "
                               "coupled-MODFLOW run earns the mole again.")
        else:
            self._account_note("CWatM account: MODFLOW reward reset - you did not "
                               "own the mole; the next coupled-MODFLOW run earns it.")

    def _reward_box(self, title, text):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        from src.gui.widgets.discharge_sparkline import animal_pixmap
        pm = animal_pixmap(account_shop.MODFLOW_REWARD_ANIMAL)
        if pm is not None:
            box.setIconPixmap(pm.scaled(96, 96, Qt.KeepAspectRatio,
                                        Qt.SmoothTransformation))
        else:
            box.setIcon(QMessageBox.Information)
        box.exec()

    def _show_mole_reward(self):
        self._reward_box(
            "Your reward: the Mole",
            "Congratulations on your first CWatM run with coupled MODFLOW!\n\n"
            "As a reward you get the Mole. Like MODFLOW, it lives below the surface "
            "and knows every groundwater layer - it cannot be bought in the Shop, "
            "only this run earns it.\n\n"
            f"You also get the bronze MoleFlow badge. With "
            f"{account_shop.MOLEFLOW_SILVER} runs with coupled MODFLOW it turns "
            f"silver, with {account_shop.MOLEFLOW_GOLD} gold (account window ▸ "
            "Addition).\n\n"
            "The Mole now runs along your live discharge plot. You can change the "
            "animal in Preferences ▸ Display ▸ Select animal.")

    def _show_reward_waiting(self):
        self._reward_box(
            "A reward is waiting: the Mole",
            "Congratulations on your first CWatM run with coupled MODFLOW!\n\n"
            "This run earns you the Mole - a special animal for your live discharge "
            "plot that cannot be bought in the Shop.\n\n"
            "Log in to your CWatM account (the account button in the menu bar) to "
            "collect it.")

    # ---- consent to the privacy notice (given in the login dialog) ----------------------
    _PRIVACY_KEY = "account/privacy_agreed"

    def privacy_agreed_version(self):
        """The version of the privacy notice the user agreed to on this computer."""
        return str(self._settings.value(self._PRIVACY_KEY, "") or "")

    def account_agree_privacy(self):
        """The login dialog's tick: remember the notice version that was agreed to."""
        self._settings.setValue(self._PRIVACY_KEY, account_config.PRIVACY_VERSION)

    def _shares_locations(self):
        profile = (self.account_status() or {}).get("profile") or {}
        return bool(profile.get("share_locations"))

    def account_share_locations(self):
        """For Preferences ▸ Account: the stored choice when logged in, else the
        default (no - consent is opt-in)."""
        if self.account_status() is None:
            return False
        return self._shares_locations()

    def _set_share_locations(self, value):
        """Preferences ▸ Account ▸ Record the location of my runs - saved on the
        server (the profile), so it needs a login."""
        if self._account_state == "logged_in" and \
                bool(value) != self._shares_locations():
            self._submit_profile(share_locations=bool(value))

    # ---- the saved profile choices, remembered on this computer --------------------------
    # The points service can lose a profile when it restarts, and a login shows the windows
    # before the service has answered. Only what the user saved is kept, per user.
    _CHOICE_KEYS = {"show_on_leaderboard": False, "share_locations": False,
                    "display_name": "", "country": ""}

    def _choice_key(self, user):
        return f"account/profile_choice/{account_runs.user_key(user)}"

    def _saved_choice(self, user):
        """``(choices, pending)`` - pending: saved here, not yet confirmed by the service."""
        try:
            data = json.loads(self._settings.value(self._choice_key(user), "") or "{}")
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        return ({k: data[k] for k in self._CHOICE_KEYS if k in data},
                bool(data.get("pending")))

    def _store_choice(self, user, profile, pending=False):
        choice = {k: profile.get(k) or empty for k, empty in self._CHOICE_KEYS.items()}
        self._settings.setValue(self._choice_key(user),
                                json.dumps({**choice, "pending": pending}))

    def account_remember_choice(self, **changes):
        """The user saves profile settings: remember them before the request is sent, so
        an older remembered choice can never win over this one."""
        user = self._account_username()
        if user:
            self._store_choice(user, {**self._saved_choice(user)[0], **changes}, pending=True)

    def _submit_profile(self, **changes):
        self.account_remember_choice(**changes)
        self.account_worker().submit("update_profile", **changes)

    def _apply_saved_choice(self, op, status):
        """Bring a status and the remembered choices together. The service's profile wins
        (another computer may have changed it) unless it lost the profile or never got the
        last change - then the remembered choices are sent again."""
        profile = status["profile"]
        user = profile.get("username")
        if not user:
            return
        if op == "reset_history":                     # deleted on purpose: forget it here too
            if self._field_test_key():
                self._settings.remove(self._field_test_key())
            self._settings.remove(self._choice_key(user))
            return
        saved, pending = self._saved_choice(user)
        if op == "update_profile":
            self._store_choice(user, profile)
        elif status.get("identity_only"):             # the service has not answered yet
            profile.update(saved)
        elif any(saved.values()) and status.get("profile_forgotten") or pending:
            profile.update(saved)
            self._store_choice(user, saved, pending=True)
            self.account_worker().submit("update_profile", **saved)
        else:
            self._store_choice(user, profile)

    # ---- the leaderboard opt-in: one setting, two faces ---------------------------------
    # Preferences ▸ Account and the account window (menu-bar account button) both show and
    # change the profile's show_on_leaderboard through these methods, so they always agree.
    def _leaderboard_decided_key(self):
        return f"account/leaderboard_decided/{account_runs.user_key(self._account_username())}"

    def account_leaderboard_decided(self):
        """The user has saved a leaderboard choice once on this computer; until then the
        tick is shown ticked (the default) in both windows."""
        return bool(self._settings.value(self._leaderboard_decided_key(), False, type=bool))

    def account_mark_leaderboard_decided(self):
        if self._account_username():
            self._settings.setValue(self._leaderboard_decided_key(), True)

    def account_leaderboard_saved(self):
        """The choice the points service has (False while logged out)."""
        profile = (self.account_status() or {}).get("profile") or {}
        return bool(profile.get("show_on_leaderboard"))

    def account_show_on_leaderboard(self):
        """What the leaderboard tick shows: the saved choice, else ticked (the default).
        False while logged out."""
        profile = (self.account_status() or {}).get("profile")
        if profile is None:
            return False
        return bool(profile.get("show_on_leaderboard")) or not self.account_leaderboard_decided()

    def _set_show_on_leaderboard(self, value):
        """Preferences ▸ Account ▸ Show me on the leaderboard. Opting in needs a display
        name: the one saved, else the full name, else the user name."""
        if self._account_state != "logged_in":
            return
        self.account_mark_leaderboard_decided()
        profile = (self.account_status() or {}).get("profile") or {}
        if bool(value) == bool(profile.get("show_on_leaderboard")):
            return
        kwargs = {"show_on_leaderboard": bool(value)}
        if value and not (profile.get("display_name") or "").strip():
            kwargs["display_name"] = (profile.get("full_name") or profile.get("username")
                                      or "CWatM user").strip()[:40]
        self._submit_profile(**kwargs)

    def _refresh_account_window(self, status):
        """An open account window follows a profile change made in Preferences."""
        win = getattr(self, "_account_window", None)
        try:
            if win is not None and win.isVisible() and isinstance(status, dict):
                win._fill(status)
        except RuntimeError:
            log.debug("account window already gone", exc_info=True)

    def _report_location(self, gauge, settings_hash=None):
        """An AWARDED run's first gauge -> the anonymous run-location count (consent
        only). Sent as its own request, never inside award_run: the server stores it
        without any user, and the two must not be joinable."""
        if self._account_state != "logged_in" or not self._shares_locations():
            return
        loc = account_runs.location_of({"gauge": gauge}) if gauge else None
        if loc is not None and not self._locations_full_today():
            self._submit_location(loc, settings_hash)

    # the setups whose location this computer already sent, per user - so the catch-up
    # below sends each counted setup once (the server stores no user, it cannot tell)
    def _locations_sent_key(self):
        return f"account/locations_sent/{account_runs.user_key(self._account_username())}"

    def _locations_sent(self):
        value = self._settings.value(self._locations_sent_key(), []) or []
        return set([value] if isinstance(value, str) else value)

    def _location_requests(self):
        """The ``(user's list, setup)`` of every location under way, oldest first - the
        worker answers in the order of the requests."""
        fifo = getattr(self, "_location_fifo", None)
        if fifo is None:
            fifo = self._location_fifo = []
        return fifo

    def _submit_location(self, loc, settings_hash):
        self._location_requests().append((self._locations_sent_key(), settings_hash))
        self.account_worker().submit("record_location", loc[0], loc[1])

    def _on_location_answer(self, status):
        """Only a location the service took (or can never take) is done; one it refused -
        daily limit, no answer - is sent again at a later login."""
        fifo = self._location_requests()
        if not fifo:
            return
        key, settings_hash = fifo.pop(0)
        if status == "daily_limit":             # no more today: each would only be refused
            self._settings.setValue(self._LOCATIONS_FULL_KEY, self._utc_day())
        if settings_hash and status in ("recorded", "invalid_location"):
            value = self._settings.value(key, []) or []
            sent = set([value] if isinstance(value, str) else value)
            self._settings.setValue(key, sorted(sent | {settings_hash}))

    _LOCATIONS_FULL_KEY = "account/locations_full_day"

    @staticmethod
    def _utc_day():
        return time.strftime("%Y-%m-%d", time.gmtime())       # the service counts UTC days

    def _locations_full_today(self):
        return self._settings.value(self._LOCATIONS_FULL_KEY, "") == self._utc_day()

    def _send_earlier_locations(self):
        """With location sharing on: the locations of this user's runs that earned a point
        BEFORE (counted while sharing was off, or lost by a restart of the service), each
        setup once - so Info ▸ World Map shows where CWatM has been used. The service
        takes at most LOCATIONS_PER_DAY a day per user; the rest follows at a later login."""
        if self._account_state != "logged_in" or not self._shares_locations() \
                or self._locations_full_today():
            return
        key = self._locations_sent_key()
        sent = self._locations_sent() | {h for k, h in self._location_requests() if k == key}
        budget = _LOCATIONS_PER_LOGIN
        for item in reversed(account_runs.confirmed_for(self._account_username())):
            h = item.get("settings_hash")
            loc = account_runs.location_of(item)
            if not h or h in sent or loc is None:
                continue
            if budget <= 0:
                break
            budget -= 1
            self._submit_location(loc, h)
            sent.add(h)

    def _ask_location_consent(self):
        """Once per user and computer, at an interactive login: may the first gauge
        of each run that earns a point be recorded (anonymously)? Accounts registered with
        the tick already agreed; the answer can be changed in the account window."""
        status = self.account_status()
        if not status or self._shares_locations():
            return
        user = account_runs.user_key(self._account_username())
        key = f"account/location_asked/{user}"
        if not user or self._settings.value(key, False, type=bool):
            return
        self._settings.setValue(key, True)
        answer = QMessageBox.question(
            self, "CWatM run locations",
            "May CWatM record where it is run?\n\n"
            "For every run that earns a badge point, the location of the FIRST gauge is "
            "counted - rounded to a 0.5 degree cell (about 50 km) and anonymously: it is "
            "stored without your name or account or a date, only as 'one more run in "
            "this area'. This helps IIASA see where CWatM is used.\n\n"
            "You can change this at any time in your account window. Details: "
            "Help ▸ Privacy policy.",
            # no preselected Yes: consent must be an active choice (security.md #4)
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self._submit_profile(share_locations=True)

    # ---- CWatM Academy progress in the profile ---------------------------------------
    # academy_progress calls these while "Link CWatM Academy to your login" is on.
    def academy_remote_active(self):
        return self.account_status() is not None

    def academy_remote_levels(self):
        profile = (self.account_status() or {}).get("profile") or {}
        return {int(x) for x in profile.get("academy_completed") or []
                if str(x).isdigit()}

    def academy_remote_complete(self, level):
        # shown at once; the server's answer replaces it with the stored list
        self._set_academy_levels(self.academy_remote_levels() | {int(level)})
        self.account_worker().submit("academy_complete_level", int(level))

    def academy_remote_reset(self):
        self._set_academy_levels(set())
        self.account_worker().submit("academy_reset")

    def _set_academy_levels(self, levels):
        profile = (self._account_status or {}).get("profile")
        if profile is not None:
            profile["academy_completed"] = sorted(int(x) for x in levels)

    def _set_academy_link(self, value):
        """Preferences ▸ CWatM Academy ▸ Link CWatM Academy to your login."""
        academy_progress.set_linked(value)
        self._refresh_academy_window()

    def _refresh_academy_window(self):
        """An open Academy window re-reads the progress (login, logout, link)."""
        win = getattr(self, "_academy_window", None)
        if win is None:
            return
        try:
            if win.isVisible():
                win.refresh_progress()
        except RuntimeError:
            log.debug("academy window already gone", exc_info=True)

    def _on_academy_answer(self, op, result):
        result = result or {}
        if "academy_completed" in result:
            self._set_academy_levels(result.get("academy_completed") or [])
        if op != "academy_complete_level":
            return
        if self._account_status is not None:
            for key in ("total_points", "earned_points", "balance"):
                if key in result:
                    self._account_status[key] = result[key]
        status = result.get("status")
        if status == "awarded":
            pts = result.get("points_awarded", 0)
            total = result.get("balance", result.get("total_points", "?"))
            self._account_note(
                f"CWatM Academy: +{pts} points and +{pts} droplets for level "
                f"{result.get('level')} (droplets in total: {total}).")
            for badge in result.get("new_badges") or []:
                self._account_note(f"CWatM account: 🏅 new badge - {badge.get('name')}!")
            # badges / next badge changed: refresh the button
            self.account_worker().submit("get_status")
        elif status == "email_not_confirmed":
            self._account_note("CWatM Academy: progress saved - confirm your email "
                               "address to earn points for it.")
        self._update_account_button()

    def _submit_award(self, uid, meta, user, gauge=None):
        # the gauge is NOT sent - it waits here for the "awarded" answer. The run is on disk
        # until it is answered, so closing the GUI meanwhile does not lose it.
        if all(i["uid"] != uid for i in account_runs.pending_for(user)):
            account_runs.add_pending(uid, meta, user, gauge)
            self._kept_in_flight().add(uid)
        self._award_fifo.append((uid, meta, user, gauge))
        self.account_worker().submit("award_run", uid, meta)
        self._refresh_waiting()

    def _kept_in_flight(self):
        """Runs that are on disk only because their request is under way."""
        kept = getattr(self, "_in_flight_set", None)
        if kept is None:
            kept = self._in_flight_set = set()
        return kept

    def _send_pending_awards(self):
        """After a login: send the runs this user finished while offline."""
        user = self._account_username()
        queued = {item[0] for item in self._award_fifo}
        for item in account_runs.pending_for(user):
            if item["uid"] not in queued:
                self._submit_award(item["uid"], item.get("meta") or {}, user,
                                   item.get("gauge"))

    def _refresh_waiting(self):
        """The ``+n`` on the account button follows the runs waiting to be counted."""
        btn = getattr(self, "_account_button", None)
        if btn is None or self._account_state != "logged_in":
            return
        try:
            btn.setText(account_button_text(self._account_state, self._account_status,
                                            self._waiting_runs()))
            btn.setToolTip(self._button_tooltip())
            self._resize_menu_corner()
        except RuntimeError:
            log.debug("account button already gone", exc_info=True)

    def _button_tooltip(self):
        """The account button's tooltip; while runs wait it also says why."""
        tip = account_button_tooltip(self._account_state, self._account_status)
        problem = getattr(self, "_award_problem", "")
        if problem and self._waiting_runs():
            tip += "\n" + i18n.tr(f"Runs are waiting: {problem}")
        return tip

    def _resize_menu_corner(self):
        """QMenuBar sizes its corner widget only when it is set or shown/hidden (its
        event filter reacts to Show/HideToParent, not to a new size hint) - without
        this the label stays as wide as the first text and is elided ("Mikh...pt")."""
        corner = getattr(self, "_menu_corner", None)
        if corner is not None and corner.isVisible():
            corner.hide()
            corner.show()

    def _waiting_runs(self):
        """Setups finished but not yet counted by the service (queued or in flight). The
        service counts one point per distinct setup, so the number is of setups: ten runs of
        one file wait as one."""
        user = self._account_username()
        if not user:
            return 0
        # runs re-sent in the background after a login (_heal_lost_points) are left out:
        # they are not new, and counting them made the button count down from e.g. 45
        quiet = self._quiet_uids()
        waiting = set()
        for item in account_runs.pending_for(user):
            if item["uid"] not in quiet and not str(item["uid"]).startswith("restore-"):
                waiting.add((item.get("meta") or {}).get("settings_hash") or item["uid"])
        for uid, meta, _user, _gauge in self._award_fifo:
            if uid not in quiet:
                waiting.add((meta or {}).get("settings_hash") or uid)
        return len(waiting)

    def _heal_lost_points(self, status):
        """After a login: if the points service shows FEWER counted runs than this
        computer remembers (it was restarted before it saved), send the remembered
        setups again - the service counts each once. Once per start, and only when the
        service really answered with its points. The Journal of Runs counts as memory too,
        so the older runs come back without pressing Preferences ▸ Account ▸ Re-send."""
        user = self._account_username()
        if not user or not isinstance(status, dict) or status.get("identity_only") \
                or getattr(self, "_healed_for", None) == user:
            return
        if "counted_runs" in status:
            server_runs = max(0, int(status.get("counted_runs") or 0))
        elif "earned_points" in status:
            # an older service: estimate. A completed Academy level is always a paid one,
            # so this can only show too MANY runs - it never resends what the service has
            academy = len((status.get("profile") or {}).get("academy_completed") or [])
            server_runs = max(0, int(status.get("earned_points") or 0) - 5 * academy)
        else:
            return
        self._healed_for = user
        known = account_runs.confirmed_for(user)
        # the Journal of Runs knows the older runs, from before the durable list existed
        journal = []
        for entry in run_ledger.load_entries():          # newest first
            # a run too short to ever count is not a missing one (it was sent again at
            # every start, with all the others)
            if account_runs.qualifies(entry) and account_runs.long_enough(entry):
                journal.append(entry)
        hashes = {i["settings_hash"] for i in known}
        for entry in journal:
            hashes.add(account_runs.run_meta(entry, GUI_VERSION).get("settings_hash"))
        hashes.discard(None)
        if len(hashes) <= server_runs:
            return
        queued_hashes = set()
        if server_runs >= len(known):        # nothing lost: only the journal's extra runs
            queued_hashes = {i["settings_hash"] for i in known}
            known = []
        for item in known[-account_runs.MAX_PENDING:]:
            meta = {"settings_hash": item["settings_hash"]}
            if item.get("timesteps"):
                meta["timesteps"] = item["timesteps"]
            uid = "restore-" + item["settings_hash"][:32]
            account_runs.add_pending(uid, meta, user, item.get("gauge"))
            self._quiet_uids().add(uid)
            queued_hashes.add(item["settings_hash"])
        for entry in journal[:account_runs.MAX_PENDING]:      # one per distinct setup
            meta = account_runs.run_meta(entry, GUI_VERSION)
            if meta.get("settings_hash") in queued_hashes:
                continue
            queued_hashes.add(meta.get("settings_hash"))
            account_runs.add_pending(entry["uid"], meta, user, account_runs.location_of(entry))
            self._quiet_uids().add(entry["uid"])
        # quiet on purpose: the start of the GUI stays clean; only recovered points are said
        log.info("the service shows %d counted runs, this computer remembers %d - "
                 "sending them again", server_runs, len(hashes))

    def _schedule_award_retry(self):
        """Try the kept runs again in a while (a waking service needs no new login)."""
        left = getattr(self, "_award_retry_left", _AWARD_RETRY_MAX)
        timer = getattr(self, "_award_retry_timer", None)
        if timer is None:
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(self._retry_awards)
            self._award_retry_timer = timer
        if not timer.isActive():
            timer.start(_AWARD_RETRY_MS if left > 0 else _AWARD_SLOW_RETRY_MS)

    def _retry_awards(self):
        user = self._account_username()
        if not user or not account_runs.pending_for(user):
            return
        self._award_retry_left = max(
            0, getattr(self, "_award_retry_left", _AWARD_RETRY_MAX) - 1)
        if self._account_state == "logged_in":
            self._send_pending_awards()
        elif self._account_state == "offline":
            self.account_worker().submit("restore")      # the login is re-checked first
        self._schedule_award_retry()

    def _quiet_uids(self):
        """Runs sent again in the background (a lost-points recovery): they are answered
        without one output-box line each - only a summary of the recovered points."""
        quiet = getattr(self, "_quiet_set", None)
        if quiet is None:
            quiet = self._quiet_set = set()
        return quiet

    def _note_recovered(self):
        self._recovered_points = getattr(self, "_recovered_points", 0) + 1
        timer = getattr(self, "_recovered_timer", None)
        if timer is None:
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(self._say_recovered)
            self._recovered_timer = timer
        timer.start(2500)                       # one line once the answers have come in

    def _say_recovered(self):
        n, self._recovered_points = getattr(self, "_recovered_points", 0), 0
        if n:
            self._account_note(f"CWatM account: points recovered from earlier runs: {n}.")

    def _on_award_answer(self, result, code=None, message=""):
        """An award_run answer (result) or failure (code) for the oldest request."""
        if not self._award_fifo:
            return
        uid, meta, user, gauge = self._award_fifo.pop(0)
        quiet = uid in self._quiet_uids()
        only_in_flight = uid in self._kept_in_flight()
        self._kept_in_flight().discard(uid)
        if code is not None:                       # failed - keep it for later
            kept = code in ("offline", "server_error", "session_expired",
                            "not_logged_in", "rate_limited")
            if kept:
                account_runs.add_pending(uid, meta, user, gauge)
            elif only_in_flight:
                account_runs.remove_pending(uid)
            log.info("run not counted: %s %s", code, message)
            self._award_problem = i18n.tr(message) if message else str(code)
            if quiet and not getattr(self, "_quiet_failure_said", False):
                # a recovery stays quiet per run, but a failure is said ONCE - with its reason
                self._quiet_failure_said = True
                reason = i18n.tr(message) if message else code
                self._account_note(
                    f"CWatM account: runs are waiting, the service did not count them yet "
                    f"({reason}) - they are kept and sent again.")
            if uid not in self._award_noted and not quiet:   # said once, not at every retry
                self._award_noted.add(uid)
                reason = i18n.tr(message) if message else code
                self._account_note(
                    f"CWatM account: this run could not be counted yet ({reason}) - it is "
                    f"kept and sent at the next login." if kept else
                    f"CWatM account: this run could not be counted ({reason}).")
            if kept:
                self._schedule_award_retry()
            self._refresh_waiting()
            return
        status = (result or {}).get("status")
        self._quiet_failure_said = False                  # the service answers again
        self._award_problem = ""
        if status in ("awarded", "same_settings"):
            account_runs.record_confirmed(user, meta, gauge)   # the durable memory
        if status in _AWARD_FINAL:
            self._quiet_uids().discard(uid)
            self._award_noted.discard(uid)
            self._award_retry_left = _AWARD_RETRY_MAX     # the service answers again
            account_runs.remove_pending(uid)
            self._refresh_waiting()
            # The server answers again: send what an earlier outage left queued
            # (requests already in flight are skipped, so nothing goes twice).
            if self._account_state == "logged_in":
                self._send_pending_awards()
        else:                                      # e.g. email_not_confirmed
            account_runs.add_pending(uid, meta, user, gauge)
        if quiet:
            if status == "awarded":
                self._note_recovered()
        else:
            for line in award_messages(result):
                self._account_note(line)
        if status == "awarded":
            # only a run that earned a point goes on the run-location map
            self._report_location(gauge, (meta or {}).get("settings_hash"))
        if self._account_state == "logged_in" and (
                status == "awarded" or status == "same_settings" and not quiet):
            # points + badges changed: refresh the button (next badge included). Also for
            # same_settings: the point may come from a first request whose answer got lost
            self.account_worker().submit("get_status")

    def _account_note(self, text):
        try:
            self.append_to_cwatminfo(i18n.tr(text) + "\n")
        except Exception:
            log.debug("output box note failed", exc_info=True)
        try:
            self.status_bar.showMessage(text, 8000)
        except Exception:
            log.debug("status bar message failed", exc_info=True)

    def _clear_account(self, remembered=False):
        self._account_status = None
        self._account_state = "logged_out"
        self._settings.setValue("account/remembered", bool(remembered))
        self._update_account_button()

    def _update_account_button(self):
        # Advanced / Expert and the sparkline animal follow what is owned (every
        # login-state and status change passes here)
        for name in ("_refresh_experience_level", "_refresh_animal"):
            refresh = getattr(self, name, None)
            if refresh is not None:
                try:
                    refresh()
                except RuntimeError:
                    log.debug("%s: widget already gone", name, exc_info=True)
        # the Academy's progress follows the login too (while linked)
        self._refresh_academy_window()
        # Info ▸ Leaderboard exists only for a logged-in user
        action = getattr(self, "_leaderboard_action", None)
        if action is not None:
            try:
                action.setVisible(self._account_state == "logged_in")
            except RuntimeError:
                log.debug("leaderboard action already gone", exc_info=True)
        shop = getattr(self, "_shop_button", None)
        if shop is not None:
            try:
                shop.setVisible(self.shop_visible())
            except RuntimeError:
                log.debug("shop button already gone", exc_info=True)
        btn = getattr(self, "_account_button", None)
        if btn is None:
            return
        try:
            btn.setText(account_button_text(self._account_state, self._account_status,
                                             self._waiting_runs()))
            btn.setToolTip(self._button_tooltip())
            self._resize_menu_corner()
        except RuntimeError:
            log.debug("account button already gone", exc_info=True)

    # ---- worker answers (GUI thread, queued) ---------------------------------------
    # ---- Field Test: the own best, remembered in case the service forgets it ----------
    def _field_test_key(self):
        user = account_runs.user_key(self._account_username())
        return f"account/field_test/{user}" if user else None

    def field_test_remembered(self):
        """``(score, initials)`` of the logged-in user's best Field Test on this computer."""
        key = self._field_test_key()
        try:
            known = json.loads(self._settings.value(key, "") or "{}") if key else {}
            score, initials = int(known.get("score") or 0), str(known.get("initials") or "")
            if not hmac.compare_digest(str(known.get("sig") or ""),
                                       _field_test_signature(key, score, initials)):
                if score:
                    log.info("the remembered Field Test score has no valid signature - ignored")
                return 0, ""
            return max(0, score), initials
        except (TypeError, ValueError, AttributeError):
            return 0, ""

    def remember_field_test(self, score, initials=None):
        """Keep the greater score (called before it is sent and with every answer)."""
        key = self._field_test_key()
        best, known = self.field_test_remembered()
        if key and (int(score or 0) > best or (int(score or 0) == best and initials
                                               and initials != known)):
            initials = initials or known
            self._settings.setValue(key, json.dumps(
                {"score": int(score), "initials": initials,
                 "sig": _field_test_signature(key, int(score), initials)}))

    def _heal_field_test(self, result=None):
        """The service lost its files at a restart: send the remembered best again. It keeps
        the greater score, so this never lowers anything; it sets the record of all users
        only when that is lower too. ``result``: an answer with the service's own best;
        without one (after a login) it is asked first."""
        best, initials = self.field_test_remembered()
        if result is None:
            if best:
                self.account_worker().submit("get_field_test_highscore")
            return
        server = int(result.get("highscore") or 0)
        if server >= best:
            if server:
                self.remember_field_test(server, result.get("initials"))
        elif getattr(self, "_field_test_healed", None) != best:       # once per score
            self._field_test_healed = best
            log.info("the service shows a lower Field Test score - sending it again")
            self.account_worker().submit("field_test_submit_score", best, initials or None)

    def _on_account_succeeded(self, op, result):
        if op in ("get_field_test_highscore", "field_test_submit_score"):
            if isinstance(result, dict) and "highscore" in result:
                self._heal_field_test(result)
            return
        if op == "award_run":
            self._on_award_answer(result)
        elif op in ("academy_complete_level", "academy_reset"):
            self._on_academy_answer(op, result)
        elif op == "record_location":
            log.debug("run location: %s", (result or {}).get("status"))
            self._on_location_answer((result or {}).get("status"))
        elif op == "claim_reward":
            self._on_reward_answer(result)
        elif op == "reset_reward":
            self._on_reward_reset(result)
        elif op == "record_feature_run":
            self._on_feature_run_answer(result)
        elif op in _STATUS_OPS and isinstance(result, dict) and "profile" in result:
            self._apply_saved_choice(op, result)
            self._set_account_status(result)
            if op in _LOGIN_OPS:
                agreed = self.privacy_agreed_version()
                if op == "restore" and agreed != account_config.PRIVACY_VERSION:
                    # a login from before the notice existed / changed: agree again
                    self._account_note("CWatM account: the privacy notice has changed - "
                                       "please log in again to agree to it.")
                    self.account_worker().submit("logout")
                    return
                self._heal_lost_points(result)
                self._send_pending_awards()
                self._claim_pending_reward()
                if not result.get("identity_only"):
                    self._send_earlier_locations()
                # a login = CWatM GUI is used: record the point decay due, restart the
                # clock (the answer is a status - handled just above) and send the
                # privacy notice the user agreed to (the proof of consent)
                if agreed:
                    self.account_worker().submit("touch_activity", agreed)
                else:
                    self.account_worker().submit("touch_activity")
            if op == "touch_activity":
                # the login itself only names the user: this is the service's first answer
                self._heal_lost_points(result)
                self._send_pending_awards()
                self._send_earlier_locations()
                self._heal_field_test()
                self._refresh_account_window(result)
                note = decay_message(result)
                if note:
                    self._account_note(note)
            if op == "update_profile":
                # sharing just switched on (account window / Preferences / the question):
                # the earlier runs follow at once
                self._send_earlier_locations()
                self._refresh_account_window(result)
            if op in _ASK_LOCATION_OPS:
                # after the login dialog has closed
                QTimer.singleShot(400, self._ask_location_consent)
        elif op == "restore" and result is None:
            self._clear_account()               # nothing stored after all
        elif op in ("logout", "delete_account"):
            self._clear_account()
            try:
                self.status_bar.showMessage(
                    "Logged out" if op == "logout" else "Account deleted", 5000)
            except Exception:
                log.debug("status bar message failed", exc_info=True)

    def _on_account_failed(self, op, code, message):
        if op == "reset_reward":
            self._account_note(f"CWatM account: the MODFLOW reward could not be reset "
                               f"({message or code}).")
            if code in ("session_expired", "not_logged_in"):
                self._clear_account()
            return
        if op == "claim_reward":
            # kept: claimed again at the next login
            self._settings.setValue(self._REWARD_PENDING_KEY, True)
            log.info("reward not claimed: %s", code)
            if code in ("session_expired", "not_logged_in"):
                self._clear_account()
            return
        if op == "record_location":
            log.info("run location not recorded: %s", code)   # again at a later login
            self._on_location_answer(None)
            return
        if op == "record_feature_run":
            self._on_feature_run_failed(code)
            if code in ("session_expired", "not_logged_in"):
                self._clear_account()
            return
        if op in ("academy_complete_level", "academy_reset"):
            self._account_note(f"CWatM Academy: the progress could not be saved to "
                               f"your account ({message or code}).")
            if code in ("session_expired", "not_logged_in"):
                self._clear_account()
            return
        if op == "award_run":
            self._on_award_answer(None, code, message)
            if code in ("session_expired", "not_logged_in"):
                self._clear_account()
            return
        if op == "restore":
            if code == "offline":
                self._account_state = "offline"       # keep the stored login
                self._update_account_button()
            elif code == "not_installed":
                # This Python lacks the libraries - the stored login is still fine
                # (e.g. the venv's GUI can use it), so do not forget it.
                self._account_state = "logged_out"
                self._update_account_button()
            else:
                self._clear_account()
            log.info("automatic re-login failed: %s", code)
        elif code in ("session_expired", "not_logged_in"):
            self._clear_account()

    # ---- UI entry points -----------------------------------------------------------
    def open_world_map(self):
        """Info ▸ World Map - where users applied CWatM (public, no login needed)."""
        if not account_config.is_configured():
            return
        try:
            from src.gui.widgets.world_map_window import open_world_map
            open_world_map(self)
        except Exception as e:
            log.warning("could not open the world map", exc_info=True)
            QMessageBox.warning(self, "World Map",
                                f"The world map could not be opened:\n{e}")

    def open_leaderboard(self):
        """Info ▸ Leaderboard (visible only while logged in)."""
        if self._account_state != "logged_in":
            return
        try:
            from src.gui.widgets import account_dialogs
            account_dialogs.open_leaderboard(self)
        except Exception:
            log.warning("could not open the leaderboard", exc_info=True)

    def open_account(self):
        """The account button: log in, retry an offline re-login, or show the
        account window."""
        if not account_config.is_configured():
            QMessageBox.information(self, "CWatM account",
                                    "The CWatM account is not available in this "
                                    "version.")
            return
        if self._account_state == "offline":
            self._account_state = "restoring"
            self._update_account_button()
            self._account_restore()
            return
        if self._account_state == "restoring":
            return                                   # answer is on its way
        try:
            from src.gui.widgets import account_dialogs
            if self._account_state == "logged_in":
                account_dialogs.open_account_window(self)
            else:
                account_dialogs.open_login_dialog(self)
        except Exception:
            log.warning("could not open the account window", exc_info=True)