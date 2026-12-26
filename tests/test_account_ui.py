"""CWatM account UI (`account_ui.py`, `account_dialogs.py`) against a fake worker.

No network and no supabase: the dialogs and the menu-bar state machine only ever
talk to ``mw.account_worker()``, so a fake worker with the same signals drives them.
Checked: nothing is sent when local validation fails, answers for other operations
are ignored, the register -> code step, profile edits send only what changed, and
the login-state transitions of the menu-bar button.
"""

import pytest

pytestmark = pytest.mark.qt

from PySide6.QtCore import QObject, QSettings, Signal  # noqa: E402
from PySide6.QtWidgets import QStatusBar, QWidget  # noqa: E402

from src.gui.components import account_ui  # noqa: E402
from src.gui.components.account_ui import (AccountMixin,  # noqa: E402
                                           account_button_text,
                                           account_button_tooltip)

STATUS = {"profile": {"username": "Blabla", "full_name": None, "country": "Austria",
                      "institute": "IIASA", "show_on_leaderboard": False},
          "total_points": 1, "email": "b@example.org",
          "badges": [{"code": "breg", "name": "Breg"}],
          "next_badge": {"code": "thames", "name": "Thames", "points_required": 5}}


class FakeWorker(QObject):
    succeeded = Signal(str, object)
    failed = Signal(str, str, str)

    def __init__(self):
        super().__init__()
        self.sent = []

    def submit(self, op, *args, **kwargs):
        self.sent.append((op, args, kwargs))


class FakeMainWindow(QWidget):
    def __init__(self, status=None):
        super().__init__()
        self.worker = FakeWorker()
        self.status_bar = QStatusBar()
        self.remember_set = []
        self._status = status

    def account_worker(self):
        return self.worker

    def account_remember(self):
        return True

    def _set_account_remember(self, value):
        self.remember_set.append(value)

    def account_agree_privacy(self):
        self.agreed = True

    def account_status(self):
        return self._status

    # the leaderboard choice, as AccountMixin keeps it (in memory here)
    leaderboard_decided = False

    def account_leaderboard_decided(self):
        return self.leaderboard_decided

    def account_mark_leaderboard_decided(self):
        self.leaderboard_decided = True


class TestButtonLabels:
    def test_logged_in(self):
        assert account_button_text("logged_in", STATUS) == "Blabla · 1 pt · 💧1"
        tip = account_button_tooltip("logged_in", STATUS)
        assert "Breg" in tip and "Thames (points still needed: 4)" in tip

    def test_other_states(self):
        assert account_button_text("logged_out", None) == "Log in"
        assert account_button_text("restoring", None) == "Logging in…"
        assert account_button_text("offline", None) == "Account (offline)"

    def test_one_point_missing_is_singular(self):
        st = dict(STATUS, total_points=4)
        assert "(points still needed: 1)" in account_button_tooltip("logged_in", st)


def _dispose(qapp, *widgets):
    """Close the widgets and run their deletion NOW, while every Python reference is
    still known. Leaving a deleteLater() pending past the test - or letting Python
    and Qt each free a parent/child pair in their own order - corrupted the heap
    (0xc0000374) a few tests later, depending on the run order."""
    from PySide6.QtCore import QEvent
    for w in widgets:
        for child in w.findChildren(QWidget):
            if child.isWindow():
                child.close()
        w.close()
        w.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.fixture
def mw(qapp):
    w = FakeMainWindow()
    yield w
    _dispose(qapp, w)


@pytest.fixture
def mw_logged_in(qapp):
    w = FakeMainWindow(status=STATUS)
    yield w
    _dispose(qapp, w)






class _Host(AccountMixin, QWidget):
    """The mixin on a bare widget, with the fake worker instead of the real one.

    Its settings are an explicit ini file: QSettings("IIASA", "CWatM_GUI") is always
    the native store (the registry) - setDefaultFormat() does not apply to that
    constructor - so it would read and write the developer's real settings."""

    def __init__(self, settings_path):
        super().__init__()
        self._settings = QSettings(str(settings_path), QSettings.IniFormat)
        self.status_bar = QStatusBar()
        self._create_account_button().setParent(self)
        self.fake = FakeWorker()
        self.notes = []

    def account_worker(self):
        return self.fake

    def append_to_cwatminfo(self, text, is_error=False):
        self.notes.append(text.strip())


@pytest.fixture
def host(qapp, tmp_path, monkeypatch):
    from src.gui.utils import run_ledger
    monkeypatch.setattr(run_ledger, "history_dir", lambda: str(tmp_path))
    h = _Host(tmp_path / "s.ini")
    h.account_agree_privacy()                 # agreed at the login, as the dialog does
    yield h
    run_ledger.remove_listener(h._on_run_recorded)
    _dispose(qapp, h)


class TestPrivacyConsent:
    def test_the_agreed_version_goes_with_the_activity_ping(self, host):
        host._init_account()
        host._on_account_succeeded("login", STATUS)
        assert ("touch_activity", (account_ui.account_config.PRIVACY_VERSION,), {}) \
            in host.fake.sent

    def test_a_stored_login_without_agreement_is_asked_to_log_in_again(self, qapp, tmp_path,
                                                                       monkeypatch):
        from src.gui.utils import run_ledger
        monkeypatch.setattr(run_ledger, "history_dir", lambda: str(tmp_path))
        h = _Host(tmp_path / "s2.ini")                    # nothing agreed on this computer
        try:
            h._init_account()
            h._on_account_succeeded("restore", STATUS)
            assert h.fake.sent[-1] == ("logout", (), {})
            assert not any(op == "award_run" for op, _a, _k in h.fake.sent)
            assert any("privacy notice has changed" in n for n in h.notes)
            h.account_agree_privacy()                     # after agreeing: restores quietly
            h.fake.sent.clear()
            h._on_account_succeeded("restore", STATUS)
            assert h.fake.sent[-1][0] == "touch_activity"
        finally:
            run_ledger.remove_listener(h._on_run_recorded)
            _dispose(qapp, h)

    def test_an_old_agreement_is_not_enough_for_a_new_notice(self, host):
        host._settings.setValue("account/privacy_agreed", "2026-01-01")
        host._init_account()
        host._on_account_succeeded("restore", STATUS)
        assert host.fake.sent[-1] == ("logout", (), {})


class TestLoginState:
    def test_no_stored_login_means_no_restore(self, host, monkeypatch):
        scheduled = []
        monkeypatch.setattr(account_ui.QTimer, "singleShot",
                            lambda ms, fn: scheduled.append(ms))
        h = host
        h._init_account()
        assert scheduled == []
        assert h._account_button.text() == "Log in"

    def test_stored_login_is_restored_in_the_background(self, host, monkeypatch):
        scheduled = []
        monkeypatch.setattr(account_ui.QTimer, "singleShot",
                            lambda ms, fn: scheduled.append(ms))
        h = host
        h._settings.setValue("account/remembered", True)
        h._init_account()
        assert scheduled == [account_ui._RESTORE_DELAY_MS]
        assert h._account_button.text() == "Logging in…"

    def test_transitions(self, host):
        h = host
        h._init_account()
        h._on_account_succeeded("login", STATUS)
        assert h._account_button.text() == "Blabla · 1 pt · 💧1"
        assert h._settings.value("account/remembered", type=bool)
        h._on_account_failed("restore", "offline", "no connection")
        assert h._account_button.text() == "Account (offline)"
        assert h._settings.value("account/remembered", type=bool)   # kept
        h._on_account_failed("get_status", "session_expired", "expired")
        assert h._account_button.text() == "Log in"
        assert not h._settings.value("account/remembered", type=bool)

    def test_levels_need_a_login(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        h = host
        assert not h.levels_unlocked()                  # before init, nothing stored
        h._init_account()
        assert not h.levels_unlocked()                  # logged out -> Beginner only
        h._on_account_succeeded("login", STATUS)
        assert h.levels_unlocked()
        h._on_account_failed("restore", "offline", "no connection")
        assert h.levels_unlocked()                      # stored login kept offline
        h._on_account_succeeded("logout", None)
        assert not h.levels_unlocked()

    def test_levels_open_without_an_account_server(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: False)
        host._init_account()
        assert host.levels_unlocked()

    def test_forgetting_drops_the_stored_login(self, host):
        h = host
        h._init_account()
        h._on_account_succeeded("login", STATUS)
        h._set_account_remember(False)
        assert h.fake.sent[-1] == ("set_remember", (False,), {})
        assert not h._settings.value("account/remembered", type=bool)


# ---- Shop entitlements (shop.md Step 4) -----------------------------------------------

def _status_owning(*codes, user="Blabla"):
    return dict(STATUS, profile=dict(STATUS["profile"], username=user),
                purchases=[{"code": c} for c in codes], balance=0, earned_points=1)


class TestShopEntitlements:
    @pytest.fixture(autouse=True)
    def emoji_animals(self, monkeypatch):
        # the Shop's animals are the emoji set (the image set has no Shop items)
        from src.gui.widgets import discharge_sparkline
        monkeypatch.setattr(discharge_sparkline, "USE_IMAGE_ANIMALS", False)

    @pytest.fixture
    def h(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        host._init_account()
        return host

    def test_logged_out_owns_nothing(self, h):
        assert h.owned_items() == set()
        assert h.level_allowed("Beginner") and not h.level_allowed("Advanced")
        assert h.owned_animals() == []

    def test_levels_and_animals_follow_the_purchases(self, h):
        h._on_account_succeeded("login", _status_owning("advanced", "otter"))
        assert h.level_allowed("Advanced") and not h.level_allowed("Expert")
        assert h.owned_animals() == ["Otter"]
        h._on_account_succeeded("buy", _status_owning("advanced", "expert", "otter",
                                                      "octopus"))
        assert h.level_allowed("Expert")
        assert h.owned_animals() == ["Otter", "Octopus (for Carla)"]

    def test_offline_uses_the_cached_purchases(self, h):
        h._on_account_succeeded("login", _status_owning("advanced", "expert"))
        h._on_account_failed("restore", "offline", "no connection")
        assert h._account_state == "offline" and h.level_allowed("Expert")
        h._on_account_succeeded("logout", None)
        assert not h.level_allowed("Advanced")            # logged out: nothing

    def test_no_cache_yet_does_not_demote_while_restoring(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        monkeypatch.setattr(account_ui.QTimer, "singleShot", lambda ms, fn: None)
        host._settings.setValue("account/remembered", True)
        host._settings.setValue("account/last_user", "Blabla")
        host._init_account()
        assert host._account_state == "restoring"
        assert host.owned_items() is None and host.level_allowed("Expert")

    def test_cheat_opens_the_levels_for_the_session_only(self, h):
        h._set_cheat_levels(True)
        assert h.level_allowed("Expert") and h.level_allowed("Advanced")
        assert h.owned_animals() == []                    # animals stay bought-only
        # never persisted: nothing in the settings file mentions it
        assert not any("cheat" in k.lower() for k in h._settings.allKeys())
        h._set_cheat_levels(False)
        assert not h.level_allowed("Expert")

    def test_a_server_without_the_shop_keeps_the_old_rule(self, h):
        h._on_account_succeeded("login", STATUS)          # no "purchases" key
        assert h.owned_items() is None and h.level_allowed("Expert")

    def test_everything_open_without_an_account_server(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: False)
        host._init_account()
        assert host.level_allowed("Expert") and len(host.owned_animals()) == 5

    def test_animal_cheat_opens_every_animal_for_the_session_only(self, h):
        h._set_cheat_animals(True)
        assert len(h.owned_animals()) == 5
        assert not h.level_allowed("Advanced")            # levels stay bought-only
        assert not any("cheat" in k.lower() for k in h._settings.allKeys())
        h._set_cheat_animals(False)
        assert h.owned_animals() == []

    def test_image_animals_need_the_cheat_unless_sold(self, h, monkeypatch):
        from src.gui.widgets import discharge_sparkline as ds
        monkeypatch.setattr(ds, "USE_IMAGE_ANIMALS", True)
        monkeypatch.setattr(ds, "image_animals",
                            lambda: [("Mole", "m.png"), ("Otter", "o.png"),
                                     ("Otter 64x64", "o64.png")])
        h._on_account_succeeded("login", _status_owning("otter"))
        # Mole has no Shop item; a size variant counts as its base animal
        assert h.owned_animals() == ["Otter", "Otter 64x64"]
        h._set_cheat_animals(True)
        assert h.owned_animals() == ["Mole", "Otter", "Otter 64x64"]

    def test_image_names_map_to_the_shop_animals(self):
        from src.gui.widgets.discharge_sparkline import shop_name
        from src.gui.utils.account_shop import ANIMAL_CODES
        assert shop_name("Otter 64x64") == "Otter"
        assert ANIMAL_CODES[shop_name("Octopus (Carla)")] == "octopus"
        assert ANIMAL_CODES["Fish"] == "trout"             # the fish became the trout


class TestModflowReward:
    """The first successful coupled-MODFLOW run earns the mole (claim_reward)."""

    @pytest.fixture
    def h(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        self.shown = []
        monkeypatch.setattr(account_ui.QTimer, "singleShot",
                            lambda ms, fn: self.shown.append(fn.__name__))
        host._init_account()
        return host

    def _claims(self, h):
        return [a for op, a, _k in h.fake.sent if op == "claim_reward"]

    def test_logged_in_claims_and_shows_the_mole(self, h):
        h._on_account_succeeded("login", _status_owning())
        h._on_run_recorded(dict(_run(), modflow=True))
        assert self._claims(h) == [("modflow_first_run",)]
        h._on_account_succeeded("claim_reward", dict(
            _status_owning("mole"), status="granted", items=["mole"]))
        assert "mole" in h.owned_items()
        assert "_show_mole_reward" in self.shown
        assert any("Mole" in n for n in h.notes)

    def test_no_claim_without_modflow_success_or_when_owned(self, h):
        h._on_account_succeeded("login", _status_owning())
        h._on_run_recorded(_run())                             # no MODFLOW
        h._on_run_recorded(dict(_run(success=False), modflow=True))
        h._on_account_succeeded("login", _status_owning("mole"))
        h._on_run_recorded(dict(_run(), modflow=True))         # has it already
        assert self._claims(h) == []

    def test_already_owned_answer_is_quiet(self, h):
        h._on_account_succeeded("login", _status_owning())
        h._on_run_recorded(dict(_run(), modflow=True))
        h._on_account_succeeded("claim_reward", dict(_status_owning("mole"),
                                                      status="already_owned"))
        assert "_show_mole_reward" not in self.shown

    def test_logged_out_waits_for_the_next_login(self, h):
        h._on_run_recorded(dict(_run(), modflow=True))
        assert self._claims(h) == []
        assert self.shown == ["_show_reward_waiting"]        # told once
        h._on_run_recorded(dict(_run(), modflow=True))
        assert self.shown == ["_show_reward_waiting"]
        h._on_account_succeeded("login", _status_owning())
        assert self._claims(h) == [("modflow_first_run",)]
        h._on_account_succeeded("claim_reward", dict(
            _status_owning("mole"), status="granted", items=["mole"]))
        h.fake.sent.clear()
        h._on_account_succeeded("login", _status_owning("mole"))
        assert self._claims(h) == []                         # collected

    def test_reset_takes_the_mole_back_and_it_can_be_earned_again(self, h):
        h._on_account_succeeded("login", _status_owning("mole"))
        h.reset_modflow_reward()
        assert h.fake.sent[-1] == ("reset_reward", ("modflow_first_run",), {})
        h._on_account_succeeded("reset_reward", dict(
            _status_owning(), status="reset", items=["mole"]))
        assert "mole" not in h.owned_items()
        assert any("reset" in n for n in h.notes)
        h._on_run_recorded(dict(_run(), modflow=True))
        assert self._claims(h) == [("modflow_first_run",)]   # earned again

    def test_reset_logged_out_clears_only_the_local_notes(self, h):
        h._on_run_recorded(dict(_run(), modflow=True))        # pending + hint shown
        assert h.reset_modflow_reward().startswith("The local reward notes")
        assert h.fake.sent == []
        self.shown.clear()
        h._on_run_recorded(dict(_run(), modflow=True))
        assert self.shown == ["_show_reward_waiting"]         # told again

    def test_a_failed_claim_is_kept(self, h):
        h._on_account_succeeded("login", _status_owning())
        h._on_run_recorded(dict(_run(), modflow=True))
        h._on_account_failed("claim_reward", "offline", "no connection")
        h.fake.sent.clear()
        h._on_account_succeeded("login", _status_owning())
        assert self._claims(h) == [("modflow_first_run",)]


class TestPointDecay:
    """A login tells the server CWatM GUI is used (touch_activity); a recorded decay
    is reported in the output box."""

    @pytest.fixture
    def h(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        host._init_account()
        return host

    @pytest.mark.parametrize("op", ["login", "restore"])
    def test_every_login_touches_the_activity(self, h, op):
        h._on_account_succeeded(op, STATUS)
        assert ("touch_activity", (account_ui.account_config.PRIVACY_VERSION,), {}) in h.fake.sent

    def test_a_status_refresh_does_not_touch(self, h):
        h._on_account_succeeded("login", STATUS)
        h.fake.sent.clear()
        h._on_account_succeeded("get_status", STATUS)
        h._on_account_succeeded("touch_activity", dict(STATUS, decayed_points=0))
        assert h.fake.sent == []                          # no loop, nothing re-sent

    def test_a_decay_is_reported(self, h):
        h._on_account_succeeded("login", STATUS)
        h._on_account_succeeded("touch_activity", dict(STATUS, balance=87,
                                                       decayed_points=13,
                                                       inactive_weeks=3))
        assert any("droplets -13" in n and "weeks without using CWatM GUI: 3" in n for n in h.notes)
        assert h._account_button.text() == "Blabla · 1 pt · 💧87"

    @pytest.mark.parametrize("result,text", [
        ({"decayed_points": 0, "inactive_weeks": 2}, ""),
        ({"decayed_points": 1, "inactive_weeks": 1},
         "droplets -1 - weeks without using CWatM GUI: 1."),
        ({}, ""),
    ])
    def test_decay_message(self, result, text):
        assert text in account_ui.decay_message(result)
        assert bool(account_ui.decay_message(result)) == bool(text)


def _decayed(balance, weeks, first=3, weekly=5, minimum=5):
    """The server's rule (_decay_due), restated: week 1 -first %, every later week
    -weekly % of what is left, rounded, never below the minimum. Used to pin the
    numbers the docs promise."""
    if weeks < 1 or balance <= minimum:
        return balance
    factor = (1 - first / 100) * (1 - weekly / 100) ** (weeks - 1)
    return max(minimum, int(balance * factor + 0.5))


@pytest.mark.parametrize("balance,weeks,left", [
    (100, 0, 100), (100, 1, 97), (100, 2, 92), (100, 3, 88), (100, 4, 83),
    (10, 1, 10),                  # 9.7 rounds back to 10
    (6, 52, 5), (5, 10, 5), (3, 10, 3),          # never below 5; 5 or less: no decay
])
def test_documented_decay_numbers(balance, weeks, left):
    assert _decayed(balance, weeks) == left


class TestEffectiveLevel:
    """CWatMMainWindow._effective_level: the preferred level, or the highest owned
    one below it."""

    @pytest.mark.parametrize("preferred,owned,level", [
        ("Expert", {"Advanced", "Expert"}, "Expert"),
        ("Expert", {"Advanced"}, "Advanced"),
        ("Expert", set(), "Beginner"),
        ("Advanced", {"Advanced", "Expert"}, "Advanced"),
        ("Beginner", {"Advanced", "Expert"}, "Beginner"),
    ])
    def test_falls_back_to_the_highest_owned(self, preferred, owned, level):
        from types import SimpleNamespace
        from src.gui.components.main_window import CWatMMainWindow
        fake = SimpleNamespace(
            _preferred_level=preferred,
            level_allowed=lambda lvl: lvl == "Beginner" or lvl in owned)
        assert CWatMMainWindow._effective_level(fake) == level


def test_sparkline_without_an_animal_shows_only_the_dot(qapp):
    from src.gui.widgets.discharge_sparkline import DischargeSparkline
    s = DischargeSparkline()
    s.set_animal(None)
    for _ in range(200):
        s._tick_animal()
    assert s._animal is None and not s._show_animal
    s.set_animal("Otter")
    assert s._animal == "Otter"
    s.deleteLater()


# ---- S5: points for runs ------------------------------------------------------------

def _run(uid="a" * 32, success=True, kind="run", timesteps=365):
    return {"uid": uid, "success": success, "kind": kind, "timesteps": timesteps,
            "duration_s": 42.0, "settings": "C:/secret/a.ini",
            "settings_hash": "f" * 64}


AWARDED = {"status": "awarded", "points_awarded": 1, "total_points": 5,
           "new_badges": [{"code": "thames", "name": "Thames", "points_required": 5}]}


class TestAwardMessages:
    def test_awarded_with_badge(self):
        lines = account_ui.award_messages(AWARDED)
        assert lines[0] == "CWatM account: points +1, droplets +1 for this run (points in total: 5)."
        assert "Thames" in lines[1]

    def test_quiet_for_duplicate(self):
        assert account_ui.award_messages({"status": "duplicate"}) == []

    def test_too_short_explains(self):
        lines = account_ui.award_messages({"status": "too_short", "min_timesteps": 30})
        assert "at least 30 timesteps" in lines[0]


class TestPointsForRuns:
    def _logged_in(self, host):
        host._init_account()
        host._on_account_succeeded("login", STATUS)
        host.fake.sent.clear()
        return host

    def test_a_recorded_run_is_sent_through_the_ledger_hook(self, host):
        from src.gui.utils import run_ledger
        h = self._logged_in(host)
        run_ledger.add_entry(_run())
        op, args, _kw = h.fake.sent[-1]
        assert op == "award_run" and args[0] == "a" * 32
        # only what the points rules need - no path, version, kind or run time
        assert args[1] == {"timesteps": 365, "settings_hash": "f" * 64}

    @pytest.mark.parametrize("entry", [_run(success=False), _run(kind="stopped")])
    def test_failed_or_stopped_runs_are_not_sent(self, host, entry):
        h = self._logged_in(host)
        h._on_run_recorded(entry)
        assert h.fake.sent == []

    def test_count_runs_off_sends_nothing(self, host):
        h = self._logged_in(host)
        h._set_account_count_runs(False)
        h._on_run_recorded(_run())
        assert h.fake.sent == []

    def test_logged_out_runs_do_not_count(self, host):
        from src.gui.utils import account_runs
        host._init_account()
        host._on_run_recorded(_run())
        assert host.fake.sent == [] and account_runs.load_pending() == []

    def test_awarded_notes_and_refreshes(self, host):
        h = self._logged_in(host)
        h._on_run_recorded(_run())
        h._on_account_succeeded("award_run", AWARDED)
        assert h.notes[0].startswith("CWatM account: points +1")
        assert any("Thames" in n for n in h.notes)
        assert h.fake.sent[-1] == ("get_status", (), {})

    def test_offline_failure_is_queued_and_sent_at_next_login(self, host):
        from src.gui.utils import account_runs
        h = self._logged_in(host)
        h._on_run_recorded(_run())
        h._on_account_failed("award_run", "offline", "no connection")
        assert [i["uid"] for i in account_runs.pending_for("Blabla")] == ["a" * 32]
        h.fake.sent.clear()
        h._on_account_succeeded("restore", STATUS)          # next session
        # the queued run, then the login's touch_activity (point decay)
        assert [(op, args[:1]) for op, args, _k in h.fake.sent] == [
            ("award_run", ("a" * 32,)), ("touch_activity", (account_ui.account_config.PRIVACY_VERSION,))]
        assert h.fake.sent[0][1][1]["timesteps"] == 365           # meta kept
        h._on_account_succeeded("award_run", {"status": "duplicate"})
        assert account_runs.pending_for("Blabla") == []

    def test_run_during_offline_state_is_kept_for_the_stored_user(self, host):
        from src.gui.utils import account_runs
        host._settings.setValue("account/last_user", "Blabla")
        host._init_account()
        host._account_state = "offline"
        host._on_run_recorded(_run())
        assert host.fake.sent == []
        assert [i["uid"] for i in account_runs.pending_for("Blabla")] == ["a" * 32]

    def test_another_user_does_not_get_queued_runs(self, host):
        from src.gui.utils import account_runs
        account_runs.add_pending("b" * 32, {"kind": "run"}, "someone_else")
        h = self._logged_in(host)
        h._on_account_succeeded("login", STATUS)            # Blabla logs in
        assert all(op != "award_run" for op, _a, _k in h.fake.sent)

    def test_answers_are_matched_in_order(self, host):
        from src.gui.utils import account_runs
        h = self._logged_in(host)
        h._on_run_recorded(_run(uid="1" * 32))
        h._on_run_recorded(_run(uid="2" * 32))
        h._on_account_succeeded("award_run", AWARDED)             # for run 1
        h._on_account_failed("award_run", "offline", "no connection")  # for run 2
        assert [i["uid"] for i in account_runs.pending_for("Blabla")] == ["2" * 32]


def test_missing_library_does_not_forget_the_stored_login(host):
    host._settings.setValue("account/remembered", True)
    host._init_account()
    host._on_account_failed("restore", "not_installed", "not installed")
    assert host._account_button.text() == "Log in"
    assert host._settings.value("account/remembered", type=bool)


def test_same_settings_message():
    lines = account_ui.award_messages({"status": "same_settings"})
    assert "already earned a point" in lines[0]


class TestLeaderboard:
    ROWS = [{"rank": 1, "username": "Anna", "country": "AT", "total_points": 12,
             "top_badge": "Volga",
             "top_badge_code": "volga", "is_me": False},      # no image -> emoji fallback
            {"rank": 2, "username": "Blabla", "country": "Austria", "total_points": 6,
             "top_badge": "Breg",
             "top_badge_code": "breg", "is_me": True},
            {"rank": 3, "username": "newbie", "total_points": 0, "top_badge": None,
             "top_badge_code": None, "is_me": False}]

    def test_filled_and_own_row_highlighted(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import LeaderboardWindow
        w = LeaderboardWindow(mw_logged_in)
        assert mw_logged_in.worker.sent == [("get_leaderboard", (100,), {})]
        mw_logged_in.worker.succeeded.emit("get_leaderboard", self.ROWS)
        t = w.table
        assert t.rowCount() == 3
        assert [t.item(1, c).text() for c in range(5)] == \
            ["2", "Blabla", "Austria", "Breg", "6"]
        assert not t.item(1, 3).icon().isNull()            # the medal image
        assert t.item(0, 3).text() == "🏅 Volga"           # no image -> emoji
        assert t.item(1, 1).font().bold() and not t.item(0, 1).font().bold()
        assert t.item(2, 3).text() == ""                   # no badge yet
        assert "number 2" in w.lbl_me.text()

    def test_not_listed_says_how_to_take_part(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import LeaderboardWindow
        w = LeaderboardWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_leaderboard", self.ROWS[:1])
        assert "not listed" in w.lbl_me.text()

    def test_menu_item_only_while_logged_in(self, host):
        from PySide6.QtGui import QAction
        host._leaderboard_action = QAction("Leaderboard", host)
        host._init_account()
        assert not host._leaderboard_action.isVisible()
        host._on_account_succeeded("login", STATUS)
        assert host._leaderboard_action.isVisible()
        host._on_account_succeeded("logout", {"status": "logged_out"})
        assert not host._leaderboard_action.isVisible()


class TestBadgeImages:
    @pytest.mark.parametrize("code", ["breg", "thames", "morava", "inn"])
    def test_the_first_four_have_images(self, qapp, code):
        from src.gui.utils.badge_images import badge_pixmap
        pix = badge_pixmap(code, 88)
        assert pix is not None and pix.width() == 88 and pix.height() == 88

    def test_round_corners_are_transparent(self, qapp):
        from src.gui.utils.badge_images import badge_pixmap
        img = badge_pixmap("inn", 88).toImage()        # inn: dark square background
        assert img.pixelColor(1, 1).alpha() == 0
        assert img.pixelColor(44, 44).alpha() == 255

    def test_the_medal_is_found_inside_the_square(self, qapp):
        from PySide6.QtGui import QImage
        from src.gui.utils.badge_images import _medal_rect, badge_image_path
        r = _medal_rect(QImage(badge_image_path("breg")))  # medal ~29..320 of 350
        assert 20 <= r.left() <= 35 and 285 <= r.width() <= 300

    def test_no_image_no_pixmap(self, qapp):
        from src.gui.utils.badge_images import badge_pixmap
        assert badge_pixmap("amazonas", 88) is None



# ---- anonymous run locations ----------------------------------------------------------

SHARING = dict(STATUS, profile=dict(STATUS["profile"], share_locations=True))


class TestRunLocations:
    def _logged_in(self, host, status):
        host._init_account()
        host._on_account_succeeded("restore", status)       # silent re-login
        host.fake.sent.clear()
        return host

    def test_sent_only_after_the_point_is_awarded(self, host):
        h = self._logged_in(host, SHARING)
        h._on_run_recorded(dict(_run(), gauge=[17.25, 48.6]))
        # first only the points request - without the gauge
        assert [op for op, _a, _k in h.fake.sent] == ["award_run"]
        assert "gauge" not in h.fake.sent[0][1][1]
        h._on_account_succeeded("award_run", AWARDED)
        ops = [op for op, _a, _k in h.fake.sent]
        assert ("record_location", (17.25, 48.6), {}) in h.fake.sent
        assert ops.index("record_location") > ops.index("award_run")  # separate, later

    @pytest.mark.parametrize("answer", [
        {"status": "same_settings"}, {"status": "too_short", "min_timesteps": 30},
        {"status": "daily_limit", "daily_run_cap": 20}, {"status": "duplicate"}])
    def test_not_sent_when_no_point_is_earned(self, host, answer):
        h = self._logged_in(host, SHARING)
        h._on_run_recorded(dict(_run(), gauge=[17.25, 48.6]))
        h._on_account_succeeded("award_run", answer)
        assert all(op != "record_location" for op, _a, _k in h.fake.sent)

    def test_not_sent_without_consent(self, host):
        h = self._logged_in(host, STATUS)                   # share_locations missing
        h._on_run_recorded(dict(_run(), gauge=[17.25, 48.6]))
        h._on_account_succeeded("award_run", AWARDED)
        assert all(op != "record_location" for op, _a, _k in h.fake.sent)

    def test_not_sent_for_a_failed_run_or_without_gauge(self, host):
        h = self._logged_in(host, SHARING)
        h._on_run_recorded(dict(_run(success=False), gauge=[17.25, 48.6]))
        h._on_run_recorded(_run())                          # no gauge in the entry
        h._on_account_succeeded("award_run", AWARDED)
        assert all(op != "record_location" for op, _a, _k in h.fake.sent)

    def test_not_sent_when_points_are_off(self, host):
        # no points request -> no point earned -> no location
        h = self._logged_in(host, SHARING)
        h._set_account_count_runs(False)
        h._on_run_recorded(dict(_run(), gauge=[17.25, 48.6]))
        assert h.fake.sent == []

    def test_offline_run_keeps_its_gauge_until_awarded(self, host):
        from src.gui.utils import account_runs
        h = self._logged_in(host, SHARING)
        h._on_run_recorded(dict(_run(), gauge=[17.25, 48.6]))
        h._on_account_failed("award_run", "offline", "no connection")
        assert account_runs.pending_for("Blabla")[0]["gauge"] == [17.25, 48.6]
        h.fake.sent.clear()
        h._on_account_succeeded("restore", SHARING)         # next session
        assert "gauge" not in h.fake.sent[0][1][1]           # not in the points request
        h._on_account_succeeded("award_run", AWARDED)
        assert ("record_location", (17.25, 48.6), {}) in h.fake.sent

    def test_earlier_counted_runs_are_sent_once_with_sharing_on(self, host, monkeypatch):
        from src.gui.components import account_ui
        from src.gui.utils import account_runs
        monkeypatch.setattr(account_ui, "_LOCATIONS_PER_LOGIN", 2)
        for n in range(3):
            account_runs.record_confirmed("Blabla", {"settings_hash": f"h{n}"}, [10 + n, 45])
        account_runs.record_confirmed("Blabla", {"settings_hash": "nogauge"})
        h = self._logged_in(host, STATUS)                    # no consent: nothing
        h._on_account_succeeded("restore", STATUS)
        assert all(op != "record_location" for op, _a, _k in h.fake.sent)
        h._on_account_succeeded("restore", SHARING)          # consent: newest first, 2
        sent = [a for op, a, _k in h.fake.sent if op == "record_location"]
        assert sent == [(12.0, 45.0), (11.0, 45.0)]
        for _ in sent:
            h._on_account_succeeded("record_location", {"status": "recorded"})
        h.fake.sent.clear()
        h._on_account_succeeded("restore", SHARING)          # next login: the rest, once
        h._on_account_succeeded("restore", SHARING)
        assert [a for op, a, _k in h.fake.sent if op == "record_location"] == [(10.0, 45.0)]

    @pytest.mark.parametrize("refused", ["daily_limit", "no_consent", None])
    def test_a_refused_location_is_sent_again_at_a_later_login(self, host, monkeypatch, refused):
        from src.gui.utils import account_runs
        for n in range(2):
            account_runs.record_confirmed("Blabla", {"settings_hash": f"h{n}"}, [10 + n, 45])
        h = self._logged_in(host, SHARING)                   # both are sent: h1, then h0
        h._on_account_succeeded("record_location", {"status": "recorded"})
        if refused:
            h._on_account_succeeded("record_location", {"status": refused})
        else:
            h._on_account_failed("record_location", "offline", "waking")
        monkeypatch.setattr(h, "_utc_day", lambda: "2099-01-01")   # a full day: the next one
        h._on_account_succeeded("restore", SHARING)
        assert [a for op, a, _k in h.fake.sent if op == "record_location"] == [(10.0, 45.0)]

    def test_no_more_locations_on_a_full_day(self, host, monkeypatch):
        from src.gui.utils import account_runs
        for n in range(2):
            account_runs.record_confirmed("Blabla", {"settings_hash": f"h{n}"}, [10 + n, 45])
        h = self._logged_in(host, SHARING)
        for _ in range(2):
            h._on_account_succeeded("record_location", {"status": "daily_limit"})
        h._on_account_succeeded("restore", SHARING)
        assert all(op != "record_location" for op, _a, _k in h.fake.sent)
        monkeypatch.setattr(h, "_utc_day", lambda: "2099-01-01")         # the next day
        h._on_account_succeeded("restore", SHARING)
        assert len([1 for op, _a, _k in h.fake.sent if op == "record_location"]) == 2

    def test_a_run_under_way_survives_closing_the_gui(self, host):
        from src.gui.utils import account_runs
        h = self._logged_in(host, STATUS)
        h._on_run_recorded(_run())                           # no answer yet
        assert len(account_runs.pending_for("Blabla")) == 1 and h._waiting_runs() == 1
        h._on_account_succeeded("award_run", AWARDED)
        assert account_runs.pending_for("Blabla") == [] and h._waiting_runs() == 0
        assert h.fake.sent[-1][0] == "get_status"

    def test_the_points_are_refreshed_when_the_first_answer_was_lost(self, host):
        h = self._logged_in(host, STATUS)
        h._on_run_recorded(_run())
        h._on_account_succeeded("award_run", {"status": "same_settings"})
        assert h.fake.sent[-1][0] == "get_status"

    def test_a_new_awarded_run_is_not_sent_again_as_an_earlier_one(self, host):
        h = self._logged_in(host, SHARING)
        h._on_run_recorded(dict(_run(), gauge=[17.25, 48.6]))
        h._on_account_succeeded("award_run", AWARDED)
        h.fake.sent.clear()
        h._on_account_succeeded("restore", SHARING)
        assert all(op != "record_location" for op, _a, _k in h.fake.sent)

    def test_asked_once_at_login_yes_turns_it_on(self, host, monkeypatch):
        from PySide6.QtWidgets import QMessageBox
        asked = []
        monkeypatch.setattr(account_ui.QMessageBox, "question",
                            lambda *a, **k: asked.append(1) or QMessageBox.Yes)
        h = self._logged_in(host, STATUS)
        h._ask_location_consent()
        assert asked == [1]
        assert h.fake.sent[-1] == ("update_profile", (), {"share_locations": True})
        h._ask_location_consent()                           # never twice
        assert asked == [1]

    def test_no_means_nothing_is_sent(self, host, monkeypatch):
        from PySide6.QtWidgets import QMessageBox
        monkeypatch.setattr(account_ui.QMessageBox, "question",
                            lambda *a, **k: QMessageBox.No)
        h = self._logged_in(host, STATUS)
        h._ask_location_consent()
        assert h.fake.sent == []

    def test_only_the_interactive_login_asks(self, host, monkeypatch):
        scheduled = []
        monkeypatch.setattr(account_ui.QTimer, "singleShot",
                            lambda ms, fn: scheduled.append(fn.__name__))
        host._init_account()
        host._on_account_succeeded("restore", STATUS)          # the silent re-login
        assert "_ask_location_consent" not in scheduled
        host._on_account_succeeded("login", STATUS)
        assert "_ask_location_consent" in scheduled


class TestLocationDefaults:
    def test_question_does_not_preselect_yes(self, host, monkeypatch):
        from PySide6.QtWidgets import QMessageBox
        calls = []
        monkeypatch.setattr(account_ui.QMessageBox, "question",
                            lambda *a, **k: calls.append(a) or QMessageBox.No)
        host._init_account()
        host._on_account_succeeded("restore", STATUS)
        host._ask_location_consent()
        assert calls[0][-1] == QMessageBox.No               # the default button
        assert ("update_profile", (), {"share_locations": True}) not in host.fake.sent

    def test_preferences_value(self, host):
        host._init_account()
        assert host.account_share_locations() is False      # logged out: default no
        host._on_account_succeeded("restore", STATUS)       # stored: no
        assert host.account_share_locations() is False
        host._on_account_succeeded("restore", SHARING)
        assert host.account_share_locations() is True

    def test_preferences_change_is_saved_in_the_account(self, host):
        host._init_account()
        host._set_share_locations(False)                    # logged out: nothing
        assert host.fake.sent == []
        host._on_account_succeeded("restore", SHARING)
        host.fake.sent.clear()
        host._set_share_locations(True)                     # unchanged: nothing
        assert host.fake.sent == []
        host._set_share_locations(False)
        assert host.fake.sent == [("update_profile", (), {"share_locations": False})]






class TestBadgeEnlarge:
    EARNED = {"profile": {"username": "Mo"}, "earned_points": 6, "balance": 6,
              "badges": [{"code": "breg", "name": "Breg"}],
              "next_badge": {"code": "thames", "name": "Thames", "points_required": 15},
              "ladder": [{"code": "breg", "name": "Breg", "points_required": 5},
                         {"code": "thames", "name": "Thames", "points_required": 15}]}

    def _window(self, qapp):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        m = FakeMainWindow(status=self.EARNED)
        w = AcceleratorAccountWindow(m)
        m.worker.succeeded.emit("get_status", self.EARNED)
        return m, w

    def test_the_medals_are_shown_with_the_next_one_faded(self, qapp):
        m, w = self._window(qapp)
        assert w.badge_grid.count() == 2 and w.lbl_badges.text() == "Badges"
        _dispose(qapp, m)

    def test_earned_badge_click_opens_it_large_with_the_points_it_needed(self, qapp):
        from src.gui.widgets.account_dialogs import BadgeViewer, _ClickableLabel
        m, w = self._window(qapp)
        earned = w.badge_grid.itemAt(0).widget().findChild(_ClickableLabel)
        assert earned is not None and "click to enlarge" in earned.toolTip()
        earned.clicked.emit()
        v = w._badge_viewer
        assert isinstance(v, BadgeViewer) and v.windowTitle() == "Breg"
        assert v.medal.width() == BadgeViewer.BIG and not v.medal.pixmap().isNull()
        assert v.points_note.text() == "5 points needed for this badge"   # from the ladder
        _dispose(qapp, m)

    def test_next_badge_is_not_clickable(self, qapp):
        from src.gui.widgets.account_dialogs import _ClickableLabel
        m, w = self._window(qapp)
        nxt = w.badge_grid.itemAt(1).widget()              # the faded next badge
        assert nxt.findChild(_ClickableLabel) is None
        _dispose(qapp, m)

    def test_date_format(self):
        from src.gui.widgets.account_dialogs import _format_date
        assert _format_date("2026-09-28T11:03:12.5+00:00") == "28 September 2026"
        assert _format_date(None) == ""


# ---- CWatM Academy progress in the profile -------------------------------------------

class TestAcademyProgress:
    @pytest.fixture
    def academy(self, host, tmp_path, monkeypatch):
        """academy_progress on an ini file (never the real registry) with the host
        as its remote; the remote is dropped again after the test."""
        from src.gui.utils import academy_progress
        path = str(tmp_path / "academy.ini")
        monkeypatch.setattr(academy_progress, "_settings",
                            lambda: QSettings(path, QSettings.IniFormat))
        monkeypatch.setattr(academy_progress, "_remote", None)
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        host._init_account()
        return academy_progress

    def _login(self, host, levels=()):
        status = dict(STATUS, profile=dict(STATUS["profile"],
                                           academy_completed=list(levels)))
        host._on_account_succeeded("login", status)

    def test_logged_out_uses_the_local_list(self, host, academy):
        assert academy.mark_complete(1)
        assert academy.completed_levels() == {1}
        assert host.fake.sent == []                     # nothing to the server

    def test_linked_login_uses_the_profile(self, host, academy):
        academy.mark_complete(1)                        # local, logged out
        self._login(host, levels=[1, 2, 3])
        assert academy.completed_levels() == {1, 2, 3}
        assert academy.current_level() == 4
        assert academy.mark_complete(4)
        assert host.fake.sent[-1] == ("academy_complete_level", (4,), {})
        assert academy.completed_levels() == {1, 2, 3, 4}   # shown at once
        assert not academy.mark_complete(4)             # once only
        # logged out again: the local list, never merged with the profile
        host._on_account_succeeded("logout", None)
        assert academy.completed_levels() == {1}

    def test_unlinked_keeps_the_progress_local(self, host, academy):
        host._set_academy_link(False)
        self._login(host, levels=[1, 2])
        assert academy.completed_levels() == set()
        academy.mark_complete(1)
        assert all(op != "academy_complete_level" for op, _a, _k in host.fake.sent)

    def test_start_over_resets_the_profile(self, host, academy):
        self._login(host, levels=[1, 2])
        academy.reset()
        assert host.fake.sent[-1] == ("academy_reset", (), {})
        assert academy.completed_levels() == set()

    def test_awarded_answer(self, host, academy):
        self._login(host, levels=[1])
        academy.mark_complete(2)
        host._on_account_succeeded("academy_complete_level", {
            "status": "awarded", "level": 2, "points_awarded": 5, "total_points": 6,
            "new_badges": [{"name": "Thames"}], "academy_completed": [1, 2]})
        assert "CWatM Academy: +5 points and +5 droplets for level 2 (droplets in total: 6)." in host.notes
        assert "CWatM account: 🏅 new badge - Thames!" in host.notes
        assert host._account_button.text() == "Blabla · 6 pt · 💧6"
        assert host.fake.sent[-1] == ("get_status", (), {})
        assert academy.completed_levels() == {1, 2}

    def test_failed_save_is_reported(self, host, academy):
        self._login(host)
        academy.mark_complete(1)
        host._on_account_failed("academy_complete_level", "offline", "No connection.")
        assert any("could not be saved" in n for n in host.notes)


def test_every_submitted_op_is_a_real_worker_op():
    """The fake worker accepts anything; the real one refuses an op missing from
    OPS (that is how Academy level 1 crashed). Every op the GUI submits must be
    in OPS (and OPS are all methods of the Accelerator client: test_accelerator_account_client)."""
    import pathlib
    import re
    from src.gui.utils.account_worker import OPS
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "gui"
    submitted = set()
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        submitted |= set(re.findall(r'\.submit\(\s*"(\w+)"', text))
        submitted |= set(re.findall(r'self\._run\(\s*"(\w+)"', text))
    assert submitted, "no submit calls found - the pattern is stale"
    assert submitted <= OPS, sorted(submitted - OPS)
    # (every op is callable on the live Accelerator client: TestAcceleratorDialogs)


class TestAcceleratorDialogs:
    """The Accelerator login dialog and account window (no network: fake worker)."""

    def test_every_worker_operation_is_callable_on_the_client(self):
        from src.gui.utils import accelerator_account_client as AAC
        from src.gui.utils.account_worker import OPS
        client = AAC.AcceleratorAccountClient()
        for op in OPS:
            assert callable(getattr(client, op)), op

    def test_paste_fills_the_code_from_the_clipboard(self, mw):
        from PySide6.QtWidgets import QApplication
        from src.gui.widgets.account_dialogs import AcceleratorLoginDialog
        d = AcceleratorLoginDialog(mw)
        QApplication.clipboard().setText("  ab12\n cd34  ")
        d._paste_code()
        assert d.ed_code.text() == "ab12 cd34"
        QApplication.clipboard().setText("")
        d.ed_code.setText("keep")
        d._paste_code()                                   # an empty clipboard changes nothing
        assert d.ed_code.text() == "keep"

    def test_login_needs_a_code(self, mw):
        from src.gui.widgets.account_dialogs import AcceleratorLoginDialog
        d = AcceleratorLoginDialog(mw)
        d._do_login()
        assert mw.worker.sent == []
        assert "Please enter the code" in d.status.text()

    def test_login_sends_the_code_and_closes_on_the_answer(self, mw):
        from src.gui.widgets.account_dialogs import AcceleratorLoginDialog
        d = AcceleratorLoginDialog(mw)
        d.show()
        d.ed_code.setText(" abc123 ")
        d.cb_agree.setChecked(True)
        d._do_login()
        assert mw.worker.sent == [("login", ("abc123",), {})]
        mw.worker.succeeded.emit("get_status", {"profile": {}})   # another op: ignored
        assert d.isVisible()
        mw.worker.succeeded.emit("login", {"profile": {"username": "M"}})
        assert not d.isVisible()

    def test_a_wrong_code_keeps_the_dialog_and_says_why(self, mw):
        from src.gui.widgets.account_dialogs import AcceleratorLoginDialog
        d = AcceleratorLoginDialog(mw)
        d.show()
        d.ed_code.setText("nope")
        d.cb_agree.setChecked(True)
        d._do_login()
        mw.worker.failed.emit("login", "invalid_code", "Invalid or expired code.")
        assert d.isVisible() and "Invalid or expired" in d.status.text()

    def test_login_needs_the_privacy_consent(self, mw):
        from src.gui.widgets.account_dialogs import AcceleratorLoginDialog
        d = AcceleratorLoginDialog(mw)
        d.ed_code.setText("abc")
        assert not d.cb_agree.isChecked()                      # never preticked
        d._do_login()
        assert mw.worker.sent == [] and "agree" in d.status.text()
        d.cb_agree.setChecked(True)
        d._do_login()
        assert mw.worker.sent == [("login", ("abc",), {})] and mw.agreed is True

    def test_stay_logged_in_tick_is_applied(self, mw):
        from src.gui.widgets.account_dialogs import AcceleratorLoginDialog
        d = AcceleratorLoginDialog(mw)
        d.ed_code.setText("abc")
        d.cb_agree.setChecked(True)
        d.cb_remember.setChecked(False)
        d._do_login()
        assert mw.remember_set == [False]

    def test_the_entry_points_open_the_accelerator_windows(self, mw_logged_in):
        from src.gui.widgets import account_dialogs as AD
        login = AD.open_login_dialog(mw_logged_in)
        account = AD.open_account_window(mw_logged_in)
        assert isinstance(login, AD.AcceleratorLoginDialog)
        assert isinstance(account, AD.AcceleratorAccountWindow)

    ACCOUNT = {"profile": {"username": "Mo", "full_name": "Mo Smith",
                           "show_on_leaderboard": False, "display_name": ""},
               "email": "m@example.org", "earned_points": 6, "balance": 6,
               "badges": [{"code": "breg", "name": "Breg", "points_required": 5}],
               "next_badge": {"code": "thames", "name": "Thames", "points_required": 15},
               "ladder": [{"code": "breg", "name": "Breg", "points_required": 5}]}

    def test_account_window_shows_points_badges_and_progress(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        assert mw_logged_in.worker.sent == [("get_status", (), {})]
        mw_logged_in.worker.succeeded.emit("get_status", self.ACCOUNT)
        assert d.lbl_points.text() == "Points: 6  ·  Droplets: 💧 6" and d.lbl_name.text() == "Mo"
        assert d.progress.maximum() == 15 and d.progress.value() == 6
        assert "6 / 15 points to the Thames badge" in d.progress.format()
        assert d.badge_grid.count() == 2                  # Breg earned + Thames faded
        assert d.ed_display_name.text() == "Mo Smith"     # offered, not yet shared

    def test_top_badge_hides_the_progress_bar(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        d.show()
        mw_logged_in.worker.succeeded.emit("get_status", {**self.ACCOUNT, "next_badge": None})
        assert not d.progress.isVisible()

    def test_leaderboard_opt_in_needs_a_name_then_sends_both(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_status", self.ACCOUNT)
        mw_logged_in.worker.sent.clear()
        d.cb_leaderboard.setChecked(True)
        d.ed_display_name.setText("  ")
        d._do_save()
        assert mw_logged_in.worker.sent == [] and "name" in d.status.text()
        d.ed_display_name.setText(" Mo ")
        d.ed_country.setText(" Austria ")
        d._do_save()
        assert mw_logged_in.worker.sent == [
            ("update_profile", (), {"show_on_leaderboard": True, "display_name": "Mo",
                                    "country": "Austria", "share_locations": False})]
        saved = {**self.ACCOUNT, "profile": {**self.ACCOUNT["profile"],
                                             "show_on_leaderboard": True, "display_name": "Mo"}}
        mw_logged_in.worker.succeeded.emit("update_profile", saved)
        assert d.cb_leaderboard.isChecked() and d.status.text() == "Saved."

    def test_leaderboard_is_ticked_until_a_choice_is_saved(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_status", self.ACCOUNT)
        assert d.cb_leaderboard.isChecked()                     # the default: ticked
        d.cb_leaderboard.setChecked(False)
        d._do_save()                                            # the user's own choice
        mw_logged_in.worker.succeeded.emit("update_profile", self.ACCOUNT)
        assert not d.cb_leaderboard.isChecked()
        d2 = AcceleratorAccountWindow(mw_logged_in)             # kept next time
        mw_logged_in.worker.succeeded.emit("get_status", self.ACCOUNT)
        assert not d2.cb_leaderboard.isChecked()

    def test_account_window_shows_decay_and_the_balance(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_status", {
            **self.ACCOUNT, "balance": 4,
            "last_decay": {"points": 2, "weeks": 3, "decayed_at": "2026-11-01T10:00:00+00:00"}})
        assert d.lbl_points.text() == "Points: 6  ·  Droplets: 💧 4"
        assert "-3 %" in d.lbl_decay.text() and "Last decay: -2 points" in d.lbl_decay.text()

    def test_log_out_works_while_the_status_still_waits_for_the_service(self, mw_logged_in):
        from PySide6.QtWidgets import QPushButton
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        assert mw_logged_in.worker.sent == [("get_status", (), {})]   # no answer yet
        buttons = {b.text(): b for b in d.findChildren(QPushButton)}
        assert not buttons["Export my data…"].isEnabled()             # waits for the answer
        assert buttons["Log out"].isEnabled()                          # never waits
        buttons["Log out"].click()
        assert mw_logged_in.worker.sent[-1] == ("logout", (), {})
        mw_logged_in.worker.succeeded.emit("logout", None)
        from PySide6.QtWidgets import QDialog
        assert d.result() == QDialog.DialogCode.Accepted               # the window closed

    def test_export_saves_the_answer_and_reset_asks_first(self, mw_logged_in, monkeypatch,
                                                           tmp_path):
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        d.show()
        out = tmp_path / "data.json"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
        d._run("export_data")
        mw_logged_in.worker.succeeded.emit("export_data", {"account_id": 5})
        assert '"account_id": 5' in out.read_text(encoding="utf-8")
        mw_logged_in.worker.sent.clear()
        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Cancel)
        d._do_reset()
        assert mw_logged_in.worker.sent == []                        # cancelled: nothing sent
        asked = []
        monkeypatch.setattr(QMessageBox, "warning",
                            lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
        d._do_reset()
        assert mw_logged_in.worker.sent == [("reset_history", (), {})]
        assert "contact Accelerator support (accelerator.iiasa.ac.at)" in asked[0]
        mw_logged_in.worker.succeeded.emit("reset_history", {**self.ACCOUNT, "earned_points": 0,
                                                              "balance": 0, "badges": []})
        assert d.isVisible() and d.lbl_points.text() == "Points: 0  ·  Droplets: 💧 0"   # stays open, logged in
        assert "reset" in d.status.text()

    def test_the_accelerator_account_is_pointed_out_in_the_window(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import (ACCELERATOR_ACCOUNT_NOTE,
                                                     AcceleratorAccountWindow)
        d = AcceleratorAccountWindow(mw_logged_in)
        texts = [lbl.text() for lbl in d.findChildren(__import__("PySide6.QtWidgets",
                                                                 fromlist=["QLabel"]).QLabel)]
        assert ACCELERATOR_ACCOUNT_NOTE in texts

    def test_the_new_account_texts_are_in_the_translation_table(self, mw_logged_in):
        from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton
        from src.gui.components.account_ui import DECAY_RULE
        from src.gui.utils import i18n
        from src.gui.widgets.account_dialogs import (ACCELERATOR_ACCOUNT_NOTE,
                                                     AcceleratorAccountWindow)
        d = AcceleratorAccountWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_status", self.ACCOUNT)
        texts = {w.text() for k in (QLabel, QCheckBox, QPushButton) for w in d.findChildren(k)}
        texts |= {w.toolTip() for w in d.findChildren(QCheckBox) if w.toolTip()}
        texts |= {DECAY_RULE, ACCELERATOR_ACCOUNT_NOTE,
                  "{name} · {points} pt · 💧{droplets}"}
        wanted = [t for t in texts if t and any(k in t for k in (
            "droplet", "Droplet", "leaderboard", "Reset my", "Accelerator", "runs happen",
            "World Map", "Points are earned"))]
        assert len(wanted) >= 6
        for code in ("de", "fr", "uk"):
            cat = i18n.load_catalog(code)
            missing = [t for t in wanted if "{name}" not in t and cat.translate(t) == t]
            assert not missing, (code, missing)
        # the template rows: points + droplets in a label, the account button
        de = i18n.load_catalog("de")
        assert de.translate("Points: 6  ·  Droplets: 💧 4") == "Punkte: 6  ·  Tropfen: 💧 4"
        assert de.translate("Blabla · 6 pt · 💧4") == "Blabla · 6 Pkt. · 💧4"

    def test_every_static_text_of_the_account_windows_is_translated(self, mw_logged_in):
        from i18n_probe import untranslated
        from src.gui.widgets.account_dialogs import (AcceleratorAccountWindow,
                                                     AcceleratorLoginDialog,
                                                     AdditionsWindow, LeaderboardWindow)
        windows = [AcceleratorLoginDialog(mw_logged_in), LeaderboardWindow(mw_logged_in)]
        account = AcceleratorAccountWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_status", self.ACCOUNT)
        windows.append(account)
        windows.append(AdditionsWindow(mw_logged_in))
        for win in windows:
            assert untranslated(win) == [], type(win).__name__

    def test_account_window_logs_out(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        d.show()
        d._run("logout")
        assert mw_logged_in.worker.sent[-1] == ("logout", (), {})
        mw_logged_in.worker.succeeded.emit("logout", None)
        assert not d.isVisible()


class TestSilentRunsSpeak:
    """A missing point must never be silent."""

    @pytest.fixture
    def h(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        host._init_account()
        return host

    def test_failed_award_says_why_and_keeps_the_run(self, h):
        h._on_account_succeeded("login", STATUS)
        h._award_fifo.append(("u1", {"timesteps": 60}, "Blabla", None))
        h._on_award_answer(None, "offline", "no connection")
        assert any("could not be counted yet (no connection)" in n for n in h.notes)

    def test_non_retry_failure_is_not_promised_for_later(self, h):
        h._on_account_succeeded("login", STATUS)
        h._award_fifo.append(("u2", {}, "Blabla", None))
        h._on_award_answer(None, "privacy_not_agreed", "agree first")
        assert any("could not be counted (agree first)" in n for n in h.notes)
        assert not any("sent at the next login" in n for n in h.notes)

    def test_run_without_a_fingerprint_is_explained(self, h):
        h._on_account_succeeded("login", STATUS)
        h._on_run_recorded({"success": True, "kind": "run", "uid": "x", "settings_hash": ""})
        assert any("settings could not be read" in n for n in h.notes)


class TestAwardRetry:
    """A run kept for later is tried again by itself - no new login needed."""

    @pytest.fixture
    def h(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        host._init_account()
        return host

    def test_failure_is_said_once_and_a_retry_is_scheduled(self, h):
        h._on_account_succeeded("login", STATUS)
        for _ in range(3):
            h._award_fifo.append(("u1", {"timesteps": 60}, "Blabla", None))
            h._on_award_answer(None, "offline", "waking")
        assert sum("could not be counted yet" in n for n in h.notes) == 1
        assert h._award_retry_timer.isActive()

    def test_retry_resends_the_kept_run(self, h):
        h._on_account_succeeded("login", STATUS)
        h._award_fifo.append(("u1", {"timesteps": 60}, "Blabla", None))
        h._on_award_answer(None, "offline", "waking")
        h.fake.sent.clear()
        h._retry_awards()
        assert any(op == "award_run" for op, _a, _k in h.fake.sent)

    def test_after_the_quick_tries_a_slow_retry_never_gives_up(self, h):
        h._on_account_succeeded("login", STATUS)
        h._award_fifo.append(("u1", {"timesteps": 60}, "Blabla", None))
        h._on_award_answer(None, "offline", "waking")
        h._award_retry_timer.stop()
        h._award_retry_left = 0
        h._schedule_award_retry()
        assert h._award_retry_timer.isActive()
        assert h._award_retry_timer.interval() == account_ui._AWARD_SLOW_RETRY_MS


class TestResendJournalRuns:
    """Points lost on the server are recovered from the Journal of Runs."""

    @pytest.fixture
    def h(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        host._init_account()
        return host

    def _journal(self, monkeypatch, entries):
        monkeypatch.setattr(account_ui.run_ledger, "load_entries", lambda: entries)

    def test_logged_out_asks_for_a_login(self, h, monkeypatch):
        self._journal(monkeypatch, [])
        assert "Log in first" in h.resend_journal_runs()

    def test_qualifying_runs_are_sent_again_newest_first(self, h, monkeypatch):
        h._on_account_succeeded("login", STATUS)
        good = {"success": True, "kind": "run", "uid": "r1", "settings_hash": "a" * 64,
                "timesteps": 60}
        self._journal(monkeypatch, [good, dict(good, uid="r2", settings_hash="b" * 64),
                                    dict(good, uid="bad", success=False),
                                    dict(good, uid="nohash", settings_hash="")])
        h.fake.sent.clear()
        text = h.resend_journal_runs()
        assert "sent again from the Journal: 2" in text
        sent = [a for op, a, _k in h.fake.sent if op == "award_run"]
        assert [a[0] for a in sent] == ["r1", "r2"]
        assert all(a[1]["timesteps"] == 60 for a in sent)

    def test_repeating_does_not_queue_twice(self, h, monkeypatch):
        h._on_account_succeeded("login", STATUS)
        self._journal(monkeypatch, [{"success": True, "kind": "run", "uid": "r1",
                                     "settings_hash": "a" * 64, "timesteps": 60}])
        h.resend_journal_runs()
        h.fake.sent.clear()
        h.resend_journal_runs()
        assert sum(1 for op, _a, _k in h.fake.sent if op == "award_run") == 0   # still in flight


class TestNoPointIsLost:
    """The GUI remembers every counted setup and sends them again when the service forgot."""

    @pytest.fixture
    def h(self, host, monkeypatch, tmp_path):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        monkeypatch.setattr(account_ui.run_ledger, "history_dir", lambda: str(tmp_path))
        monkeypatch.setattr(account_ui.account_runs.run_ledger, "history_dir", lambda: str(tmp_path))
        host._init_account()
        return host

    def test_a_confirmed_setup_is_remembered_once(self, h):
        h._on_account_succeeded("login", STATUS)
        for uid in ("u1", "u2"):                      # two runs of the same setup
            h._award_fifo.append((uid, {"settings_hash": "a" * 64, "timesteps": 60},
                                  "Blabla", (1.0, 2.0)))
            h._on_award_answer({"status": "awarded" if uid == "u1" else "same_settings"})
        known = account_ui.account_runs.confirmed_for("Blabla")
        assert [k["settings_hash"] for k in known] == ["a" * 64]
        assert known[0]["timesteps"] == 60 and known[0]["gauge"] == [1.0, 2.0]

    def _journal(self, monkeypatch, *steps):
        entries = [dict(_run(), uid=f"j{n}", timesteps=n, settings_hash=f"{n:064d}")
                   for n in steps]
        monkeypatch.setattr(account_ui.run_ledger, "load_entries", lambda: entries)

    def test_short_runs_never_start_a_recovery(self, h, monkeypatch):
        account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": "a" * 64})
        self._journal(monkeypatch, 10, 20)
        h._on_account_succeeded("touch_activity", dict(STATUS, counted_runs=1))
        assert all(op != "award_run" for op, _a, _k in h.fake.sent)

    def test_only_the_extra_run_is_sent_when_nothing_was_lost(self, h, monkeypatch):
        account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": "a" * 64})
        self._journal(monkeypatch, 60)
        h._on_account_succeeded("touch_activity", dict(STATUS, counted_runs=1))
        assert [a[0] for op, a, _k in h.fake.sent if op == "award_run"] == ["j60"]

    def test_other_users_do_not_share_the_memory(self, h):
        account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": "a" * 64})
        assert account_ui.account_runs.confirmed_for("someone else") == []

    def test_a_service_that_forgot_gets_the_setups_again(self, h):
        for x in ("a", "b", "c"):
            account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": x * 64,
                                                               "timesteps": 40})
        h._on_account_succeeded("login", dict(STATUS, counted_runs=1))     # service shows 1 < 3
        sent = [a for op, a, _k in h.fake.sent if op == "award_run"]
        assert len(sent) == 3 and all(a[1]["timesteps"] == 40 for a in sent)
        assert not any("sending them again" in n for n in h.notes)   # no startup noise

    def test_the_journal_is_memory_too_after_a_login(self, h, monkeypatch):
        good = {"success": True, "kind": "run", "uid": "r1", "settings_hash": "a" * 64,
                "timesteps": 60}
        entries = [good, dict(good, uid="r2", settings_hash="b" * 64)]
        monkeypatch.setattr(account_ui.run_ledger, "load_entries", lambda: entries)
        h._on_account_succeeded("login", dict(STATUS, counted_runs=0))      # service forgot all
        sent = [a for op, a, _k in h.fake.sent if op == "award_run"]
        assert sorted(a[0] for a in sent) == ["r1", "r2"]
        assert not any("sending them again" in n for n in h.notes)

    def test_a_recovery_is_quiet_one_summary_instead_of_a_line_per_run(self, h, monkeypatch):
        good = {"success": True, "kind": "run", "uid": "r1", "settings_hash": "a" * 64,
                "timesteps": 60}
        monkeypatch.setattr(account_ui.run_ledger, "load_entries", lambda: [good])
        h._on_account_succeeded("login", dict(STATUS, counted_runs=0))
        h.notes.clear()
        h._on_award_answer({"status": "same_settings"})      # already counted: no line
        assert not [n for n in h.notes if "already" in n or "bereits" in n]
        assert h._quiet_uids() == set()                      # answered -> no longer quiet

    def test_a_journal_the_service_already_has_is_not_sent(self, h, monkeypatch):
        good = {"success": True, "kind": "run", "uid": "r1", "settings_hash": "a" * 64,
                "timesteps": 60}
        monkeypatch.setattr(account_ui.run_ledger, "load_entries", lambda: [good])
        h._on_account_succeeded("login", dict(STATUS, counted_runs=1))
        assert not [1 for op, _a, _k in h.fake.sent if op == "award_run"]

    def test_nothing_is_sent_when_the_service_has_them(self, h):
        for x in ("a", "b"):
            account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": x * 64})
        h._on_account_succeeded("login", dict(STATUS, counted_runs=2))
        assert not [1 for op, _a, _k in h.fake.sent if op == "award_run"]

    def test_academy_points_are_not_counted_as_runs(self, h):
        account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": "a" * 64})
        status = dict(STATUS, earned_points=6, counted_runs=1,
                      profile=dict(STATUS["profile"], academy_completed=[1]))   # 5 + 1 run
        h._on_account_succeeded("login", status)
        assert not [1 for op, _a, _k in h.fake.sent if op == "award_run"]

    def test_counted_runs_wins_over_the_estimate(self, h):
        for x in "abc":
            account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": x * 64})
        status = dict(STATUS, earned_points=25, counted_runs=20,
                      profile=dict(STATUS["profile"], academy_completed=[1, 2, 3, 4, 5]))
        h._on_account_succeeded("login", status)
        assert not [1 for op, _a, _k in h.fake.sent if op == "award_run"]

    def test_an_older_service_is_estimated_from_its_points(self, h):
        account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": "a" * 64})
        h._on_account_succeeded("login", dict(STATUS, earned_points=0))   # really lost it
        assert len([1 for op, _a, _k in h.fake.sent if op == "award_run"]) == 1

    def test_healing_happens_once_per_start(self, h):
        account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": "a" * 64})
        h._on_account_succeeded("login", dict(STATUS, counted_runs=0))
        h.fake.sent.clear()
        h._on_account_succeeded("restore", dict(STATUS, counted_runs=0))
        assert not [1 for op, _a, _k in h.fake.sent if op == "award_run"]

    def test_leaderboard_one_setting_for_both_windows(self, host):
        host._init_account()
        host._on_account_succeeded("restore", STATUS)          # not shown, no choice yet
        assert host.account_show_on_leaderboard() and not host.account_leaderboard_saved()
        host.fake.sent.clear()
        host._set_show_on_leaderboard(True)                    # Preferences: OK with the tick
        assert host.fake.sent == [("update_profile", (), {
            "show_on_leaderboard": True, "display_name": "Blabla"})]
        host.fake.sent.clear()
        host._set_show_on_leaderboard(False)                   # already off: only remembered
        assert host.fake.sent == [] and host.account_leaderboard_decided()
        assert not host.account_show_on_leaderboard()          # both windows now unticked

    def test_background_resends_do_not_count_as_waiting(self, host):
        from src.gui.utils import account_runs
        host._init_account()
        host._on_account_succeeded("restore", STATUS)
        account_runs.add_pending("restore-abc", {"settings_hash": "abc"}, "Blabla")
        account_runs.add_pending("u-quiet", {"settings_hash": "q"}, "Blabla")
        host._quiet_uids().add("u-quiet")
        assert host._waiting_runs() == 0
        account_runs.add_pending("u-new", {"settings_hash": "new"}, "Blabla")
        assert host._waiting_runs() == 1

    def test_waiting_runs_show_on_the_button(self):
        assert account_button_text("logged_in", STATUS, waiting=2) == "Blabla · 1 pt (+2) · 💧1"
        assert account_button_text("logged_in", STATUS, waiting=0) == "Blabla · 1 pt · 💧1"


class TestPointsAreThereAtOnce:
    """After a login the last known points show until the points service answers."""
    LOGIN = {"profile": {"username": "Blabla"}, "identity_only": True, "earned_points": 0,
             "balance": 0, "badges": [], "purchases": [], "next_badge": None}

    def test_the_last_points_and_purchases_show_with_the_name(self, host, monkeypatch):
        monkeypatch.setattr(account_ui.account_config, "is_configured", lambda: True)
        host._init_account()
        host._on_account_succeeded("login", dict(self.LOGIN))
        assert account_button_text("logged_in", host.account_status()) == "Blabla · …"
        host._on_account_succeeded("touch_activity", dict(
            _status_owning("advanced"), earned_points=49, balance=39))
        host._on_account_succeeded("logout", None)
        host._on_account_succeeded("login", dict(self.LOGIN))
        assert account_button_text("logged_in", host.account_status()) \
            == "Blabla · 49 pt · 💧39"
        assert host.level_allowed("Advanced") and host.shop_visible()
        host._on_account_failed("touch_activity", "offline", "waking")
        assert host._cached_owned() == {"advanced"}      # not emptied by the login answer

    def test_the_service_s_answer_replaces_them(self, host):
        host._init_account()
        host._on_account_succeeded("touch_activity", dict(STATUS, earned_points=49))
        host._on_account_succeeded("login", dict(self.LOGIN))
        host._on_account_succeeded("touch_activity", dict(STATUS, earned_points=50, balance=50))
        assert "50 pt" in account_button_text("logged_in", host.account_status())


class TestFieldTestScoreStays:
    """The points service can lose its files at a restart; the own best comes back."""
    def _login(self, host):
        host._init_account()
        host._on_account_succeeded("touch_activity", dict(STATUS))
        return host

    def _asked(self, host, op):
        return [a for o, a, _k in host.fake.sent if o == op]

    def test_a_lost_score_is_sent_again_with_its_initials(self, host):
        h = self._login(host)
        assert self._asked(h, "get_field_test_highscore") == []      # nothing to protect
        h.remember_field_test(10500, "PB")
        h.remember_field_test(300)                                   # lower: ignored
        assert h.field_test_remembered() == (10500, "PB")
        h._on_account_succeeded("touch_activity", dict(STATUS))      # the next login
        assert len(self._asked(h, "get_field_test_highscore")) == 1
        lost = {"highscore": 0, "initials": None, "record_score": 0}
        h._on_account_succeeded("get_field_test_highscore", lost)
        h._on_account_succeeded("get_field_test_highscore", lost)    # not in a loop
        assert self._asked(h, "field_test_submit_score") == [(10500, "PB")]

    def test_a_better_score_of_the_service_is_remembered(self, host):
        h = self._login(host)
        h.remember_field_test(100, "PB")
        h._on_account_succeeded("get_field_test_highscore", {"highscore": 900, "initials": "XY"})
        assert h.field_test_remembered() == (900, "XY")
        assert self._asked(h, "field_test_submit_score") == []

    @pytest.mark.parametrize("change", ["score", "initials", "no_signature", "other_user"])
    def test_a_score_edited_on_this_computer_is_not_sent(self, host, change):
        import json
        h = self._login(host)
        h.remember_field_test(100, "PB")
        key = h._field_test_key()
        entry = json.loads(h._settings.value(key))
        if change == "score":
            entry["score"] = 99999
        elif change == "initials":
            entry["initials"] = "XX"
        elif change == "no_signature":
            del entry["sig"]
        else:                                          # copied from someone else's entry
            from src.gui.components.account_ui import _field_test_signature
            entry["sig"] = _field_test_signature(key + "x", 100, "PB")
        h._settings.setValue(key, json.dumps(entry))
        assert h.field_test_remembered() == (0, "")
        h._on_account_succeeded("touch_activity", dict(STATUS))
        h._on_account_succeeded("get_field_test_highscore", {"highscore": 0})
        assert self._asked(h, "field_test_submit_score") == []
        h.remember_field_test(50, "PB")                # a real score takes its place
        assert h.field_test_remembered() == (50, "PB")

    def test_a_reset_forgets_it(self, host):
        h = self._login(host)
        h.remember_field_test(100, "PB")
        h._on_account_succeeded("reset_history", dict(STATUS))
        assert h.field_test_remembered() == (0, "")


class TestProfileChoicesStay:
    """The leaderboard and run-location ticks survive a new login."""
    ON = {"show_on_leaderboard": True, "share_locations": True,
          "display_name": "Mo", "country": "Austria"}
    OFF = {"show_on_leaderboard": False, "share_locations": False,
           "display_name": "", "country": ""}

    @staticmethod
    def _status(profile=None, **extra):
        return dict(STATUS, counted_runs=0,
                    profile={"username": "Blabla", **(profile or {})}, **extra)

    @staticmethod
    def _updates(h):
        return [k for op, _a, k in h.fake.sent if op == "update_profile"]

    @pytest.fixture
    def h(self, host):
        host._init_account()
        host._on_account_succeeded("login", self._status(identity_only=True))
        host._on_account_succeeded("touch_activity", self._status(self.OFF))
        host._submit_profile(**self.ON)
        host._on_account_succeeded("update_profile", self._status(self.ON))
        host._on_account_succeeded("logout", None)
        host.fake.sent.clear()
        return host

    def test_shown_before_the_service_has_answered(self, h):
        h._on_account_succeeded("login", self._status(identity_only=True))
        assert h.account_show_on_leaderboard() and h.account_share_locations()
        assert not self._updates(h)

    def test_a_lost_profile_is_sent_again(self, h):
        h._on_account_succeeded("touch_activity",
                                self._status(self.OFF, profile_forgotten=True))
        assert self._updates(h) == [self.ON] and h.account_share_locations()

    def test_a_choice_changed_on_another_computer_wins(self, h):
        h._on_account_succeeded("touch_activity", self._status(self.OFF))
        assert not self._updates(h) and not h.account_share_locations()
        h._on_account_succeeded("login", self._status(identity_only=True))
        assert not h.account_share_locations()            # and is remembered

    def test_unticking_before_the_answer_is_not_undone(self, h):
        h._on_account_succeeded("login", self._status(identity_only=True))
        h._submit_profile(share_locations=False)
        h._on_account_succeeded("touch_activity",
                                self._status(self.OFF, profile_forgotten=True))
        assert all(u["share_locations"] is False for u in self._updates(h))

    def test_a_failed_save_is_sent_at_the_next_login(self, h):
        h._on_account_succeeded("login", self._status(identity_only=True))
        h._submit_profile(country="Hungary")
        h._on_account_failed("update_profile", "offline", "waking")
        h.fake.sent.clear()
        h._on_account_succeeded("touch_activity", self._status(self.ON))
        assert self._updates(h) == [{**self.ON, "country": "Hungary"}]

    def test_reset_forgets_the_choice(self, h):
        h._on_account_succeeded("reset_history",
                                self._status(self.OFF, profile_forgotten=True))
        h._on_account_succeeded("touch_activity",
                                self._status(self.OFF, profile_forgotten=True))
        assert not self._updates(h) and not h.account_share_locations()

    def test_runs_are_not_sent_again_before_the_service_has_answered(self, h):
        account_ui.account_runs.record_confirmed("Blabla", {"settings_hash": "a" * 64})
        h._healed_for = None
        h._on_account_succeeded("login", self._status(identity_only=True))
        assert not [1 for op, _a, _k in h.fake.sent if op == "award_run"]
        h._on_account_succeeded("touch_activity", self._status(self.ON))
        assert len([1 for op, _a, _k in h.fake.sent if op == "award_run"]) == 1
