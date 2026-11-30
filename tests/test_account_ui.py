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

    def account_status(self):
        return self._status


class TestButtonLabels:
    def test_logged_in(self):
        assert account_button_text("logged_in", STATUS) == "Blabla · 1 pt · 💧1"
        tip = account_button_tooltip("logged_in", STATUS)
        assert "Breg" in tip and "Thames (4 more points)" in tip

    def test_other_states(self):
        assert account_button_text("logged_out", None) == "Log in"
        assert account_button_text("restoring", None) == "Logging in…"
        assert account_button_text("offline", None) == "Account (offline)"

    def test_one_point_missing_is_singular(self):
        st = dict(STATUS, total_points=4)
        assert "(1 more point)" in account_button_tooltip("logged_in", st)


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


class TestLoginDialog:
    def _dialog(self, mw):
        from src.gui.widgets.account_dialogs import LoginDialog
        return LoginDialog(mw)

    def test_empty_login_sends_nothing(self, mw):
        d = self._dialog(mw)
        d._do_login()
        assert mw.worker.sent == []
        assert "Please enter" in d.status.text()

    def test_login_then_answer_closes(self, mw):
        d = self._dialog(mw)
        d.show()
        d.ed_identifier.setText(" Blabla ")
        d.ed_password.setText("secret123")
        d._do_login()
        assert mw.worker.sent == [("login", ("Blabla", "secret123"), {})]
        # an answer for another operation (the main window's re-login) is ignored
        mw.worker.succeeded.emit("restore", STATUS)
        assert d.isVisible()
        mw.worker.succeeded.emit("login", STATUS)
        assert not d.isVisible()

    def test_failure_shows_message_and_reenables(self, mw):
        d = self._dialog(mw)
        d.ed_identifier.setText("Blabla")
        d.ed_password.setText("wrong-password")
        d._do_login()
        assert not any(b.isEnabled() for b in d._action_buttons)
        mw.worker.failed.emit("login", "invalid_credentials", "Wrong password.")
        assert d.status.text() == "Wrong password."
        assert all(b.isEnabled() for b in d._action_buttons)

    def test_register_needs_consent_then_asks_for_code(self, mw):
        d = self._dialog(mw)
        d.reg_username.setText("Blabla")
        d.reg_email.setText("b@example.org")
        d.reg_password.setText("secret123")
        d.reg_repeat.setText("secret123")
        d._do_register()
        assert mw.worker.sent == []                       # consent not given
        d.reg_agree.setChecked(True)
        d.reg_locations.setChecked(True)                  # run locations confirmed
        d._do_register()
        op, args, kwargs = mw.worker.sent[-1]
        assert op == "register" and args[2] == "Blabla"
        from src.gui.utils.account_config import PRIVACY_VERSION
        assert kwargs["privacy_version"] == PRIVACY_VERSION     # consent recorded
        mw.worker.succeeded.emit("register", {"status": "confirm_email",
                                              "email": "b@example.org"})
        assert d.reg_stack.currentIndex() == 1
        d.reg_code.setText("221435")
        d._do_confirm()
        assert mw.worker.sent[-1] == ("confirm_signup", ("b@example.org", "221435"), {})

    def test_register_choices_are_optional_and_start_unticked(self, mw):
        # a pre-ticked box is not consent (CJEU Planet49) - security.md finding 4
        d = self._dialog(mw)
        assert not d.reg_locations.isChecked()
        assert not d.reg_leaderboard.isChecked() and not d.reg_map.isChecked()
        d.reg_username.setText("Blabla")
        d.reg_email.setText("b@example.org")
        d.reg_password.setText("secret123")
        d.reg_repeat.setText("secret123")
        d.reg_agree.setChecked(True)
        d._do_register()                                  # nothing ticked: still fine
        kwargs = mw.worker.sent[-1][2]
        assert kwargs["share_locations"] is False
        assert kwargs["show_on_leaderboard"] is False
        assert kwargs["show_location_on_map"] is False
        d.reg_leaderboard.setChecked(True)                # the user may tick
        d._do_register()
        assert mw.worker.sent[-1][2]["show_on_leaderboard"] is True

    def test_register_rejects_bad_input_locally(self, mw):
        d = self._dialog(mw)
        d.reg_agree.setChecked(True)
        d.reg_username.setText("ab")
        d._do_register()
        assert mw.worker.sent == []
        assert "3 to 30" in d.status.text()

    def test_unconfirmed_email_login_jumps_to_code_step(self, mw):
        d = self._dialog(mw)
        d.ed_identifier.setText("b@example.org")
        d.ed_password.setText("secret123")
        d._do_login()
        mw.worker.failed.emit("login", "email_not_confirmed", "Please confirm.")
        assert d.tabs.currentIndex() == 1 and d.reg_stack.currentIndex() == 1
        assert d._confirm_email == "b@example.org"


class TestAccountWindow:
    def test_only_changed_fields_are_sent(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AccountWindow
        mw = mw_logged_in
        w = AccountWindow(mw)
        assert mw.worker.sent == [("get_status", (), {})]   # refresh on open
        mw.worker.succeeded.emit("get_status", STATUS)
        w.ed_full_name.setText("Peter")
        w.cb_leaderboard.setChecked(True)
        w._do_save()
        assert mw.worker.sent[-1] == ("update_profile", (),
                                      {"full_name": "Peter",
                                       "show_on_leaderboard": True})

    def test_nothing_changed_sends_nothing(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AccountWindow
        mw = mw_logged_in
        w = AccountWindow(mw)
        mw.worker.succeeded.emit("get_status", STATUS)
        w._do_save()
        assert mw.worker.sent == [("get_status", (), {})]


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
    yield h
    run_ledger.remove_listener(h._on_run_recorded)
    _dispose(qapp, h)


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

    @pytest.mark.parametrize("op", ["login", "restore", "confirm_signup"])
    def test_every_login_touches_the_activity(self, h, op):
        h._on_account_succeeded(op, STATUS)
        assert ("touch_activity", (), {}) in h.fake.sent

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
        assert any("-13 droplets" in n and "3 weeks" in n for n in h.notes)
        assert h._account_button.text() == "Blabla · 1 pt · 💧87"

    @pytest.mark.parametrize("result,text", [
        ({"decayed_points": 0, "inactive_weeks": 2}, ""),
        ({"decayed_points": 1, "inactive_weeks": 1},
         "-1 droplet - CWatM GUI was not used for 1 week."),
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
        assert lines[0] == "CWatM account: +1 point and +1 droplet for this run (points in total: 5)."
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
        assert h.notes[0].startswith("CWatM account: +1 point")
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
            ("award_run", ("a" * 32,)), ("touch_activity", ())]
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

    def test_account_window_shows_medals(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AccountWindow
        w = AccountWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_status", STATUS)
        # earned Breg + the next one (Thames) faded with its goal
        assert w.badge_grid.count() == 2
        assert w.lbl_badges.text() == "Badges"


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

    def test_only_interactive_logins_ask(self, host, monkeypatch):
        # the question is switched off with the Accelerator login (nothing records the
        # consent yet); with the interactive ops listed again it asks only after those
        monkeypatch.setattr(account_ui, "_ASK_LOCATION_OPS", {"login", "reset_password"})
        scheduled = []
        monkeypatch.setattr(account_ui.QTimer, "singleShot",
                            lambda ms, fn: scheduled.append(fn.__name__))
        host._init_account()
        host._on_account_succeeded("restore", STATUS)
        assert "_ask_location_consent" not in scheduled
        host._on_account_succeeded("login", STATUS)
        assert "_ask_location_consent" in scheduled

    def test_the_location_tick_is_not_a_condition_of_the_account(self, mw):
        # consent must be freely given (GDPR Art. 7(4)) - security.md finding 4
        from src.gui.widgets.account_dialogs import LoginDialog
        d = LoginDialog(mw)
        d.reg_username.setText("Blabla")
        d.reg_email.setText("b@example.org")
        d.reg_password.setText("secret123")
        d.reg_repeat.setText("secret123")
        d.reg_agree.setChecked(True)
        assert not d.reg_locations.isChecked()              # default: no
        d._do_register()
        assert mw.worker.sent[-1][2]["share_locations"] is False   # registers anyway
        d.reg_locations.setChecked(True)
        d._do_register()
        assert mw.worker.sent[-1][2]["share_locations"] is True

    def test_no_second_question_right_after_registering(self, host, monkeypatch):
        scheduled = []
        monkeypatch.setattr(account_ui.QTimer, "singleShot",
                            lambda ms, fn: scheduled.append(fn.__name__))
        host._init_account()
        host._on_account_succeeded("confirm_signup", STATUS)  # answered on the form
        assert "_ask_location_consent" not in scheduled

    def test_account_window_can_switch_it_off(self, qapp):
        from src.gui.widgets.account_dialogs import AccountWindow
        m = FakeMainWindow(status=SHARING)
        w = AccountWindow(m)
        m.worker.succeeded.emit("get_status", SHARING)
        assert w.cb_locations.isChecked()
        w.cb_locations.setChecked(False)
        w._do_save()
        assert m.worker.sent[-1] == ("update_profile", (), {"share_locations": False})
        _dispose(qapp, m)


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


class TestOwnLocationUI:
    def test_register_sends_the_location(self, mw):
        from src.gui.widgets.account_dialogs import LoginDialog
        d = LoginDialog(mw)
        for w, t in ((d.reg_username, "Blabla"), (d.reg_email, "b@example.org"),
                     (d.reg_password, "secret123"), (d.reg_repeat, "secret123"),
                     (d.reg_lat, "48.067"), (d.reg_lon, "16.357")):
            w.setText(t)
        d.reg_agree.setChecked(True)
        d._do_register()
        kwargs = mw.worker.sent[-1][2]
        assert (kwargs["location_lat"], kwargs["location_lon"]) == (48.0, 16.5)

    def test_register_rejects_half_a_location(self, mw):
        from src.gui.widgets.account_dialogs import LoginDialog
        d = LoginDialog(mw)
        for w, t in ((d.reg_username, "Blabla"), (d.reg_email, "b@example.org"),
                     (d.reg_password, "secret123"), (d.reg_repeat, "secret123"),
                     (d.reg_lat, "48.067")):
            w.setText(t)
        d.reg_agree.setChecked(True)
        d._do_register()
        assert mw.worker.sent == [] and "longitude" in d.status.text()

    def test_account_window_sends_the_pair(self, qapp):
        from src.gui.widgets.account_dialogs import AccountWindow
        m = FakeMainWindow(status=STATUS)
        w = AccountWindow(m)
        m.worker.succeeded.emit("get_status", STATUS)
        w.ed_lat.setText("48.067")
        w.ed_lon.setText("16.357")
        w._do_save()
        assert m.worker.sent[-1] == ("update_profile", (),
                                     {"location_lat": 48.0, "location_lon": 16.5})
        # stored value shown unchanged -> nothing to save
        loc = dict(STATUS, profile=dict(STATUS["profile"], location_lat=48.0,
                                        location_lon=16.5))
        m.worker.succeeded.emit("update_profile", loc)       # the answer to the save
        m.worker.sent.clear()
        w._do_save()
        assert m.worker.sent == []
        # emptied -> removed (both None)
        w.ed_lat.setText("")
        w.ed_lon.setText("")
        w._do_save()
        assert m.worker.sent[-1] == ("update_profile", (),
                                     {"location_lat": None, "location_lon": None})
        _dispose(qapp, m)


class TestBadgeEnlarge:
    EARNED = dict(STATUS, badges=[{"code": "breg", "name": "Breg",
                                   "awarded_at": "2026-09-28T11:03:12.5+00:00"}])

    def _window(self, qapp):
        from src.gui.widgets.account_dialogs import AccountWindow
        m = FakeMainWindow(status=self.EARNED)
        w = AccountWindow(m)
        m.worker.succeeded.emit("get_status", self.EARNED)
        return m, w

    def test_earned_badge_click_opens_it_large(self, qapp):
        from src.gui.widgets.account_dialogs import BadgeViewer, _ClickableLabel
        m, w = self._window(qapp)
        earned = w.badge_grid.itemAt(0).widget().findChild(_ClickableLabel)
        assert earned is not None and "click to enlarge" in earned.toolTip()
        earned.clicked.emit()
        v = w._badge_viewer
        assert isinstance(v, BadgeViewer) and v.windowTitle() == "Breg"
        assert v.medal.width() == BadgeViewer.BIG
        assert not v.medal.pixmap().isNull()
        texts = [lbl.text() for lbl in v.findChildren(type(v.medal))]
        assert "Earned on 28 September 2026" in texts
        _dispose(qapp, m)

    def test_enlarged_badge_shows_the_points_it_needed(self, qapp):
        from src.gui.widgets.account_dialogs import _ClickableLabel
        m, w = self._window(qapp)
        m.worker.sent.clear()
        earned = w.badge_grid.itemAt(0).widget().findChild(_ClickableLabel)
        earned.clicked.emit()
        v = w._badge_viewer
        assert m.worker.sent == [("get_badges", (), {})]   # ladder fetched on demand
        assert not v.points_note.isVisibleTo(v)
        m.worker.succeeded.emit("get_badges", [
            {"code": "breg", "name": "Breg", "points_required": 5},
            {"code": "thames", "name": "Thames", "points_required": 15}])
        assert v.points_note.text() == "5 points needed for this badge"
        assert v.points_note.isVisibleTo(v)
        # a second click uses the fetched ladder - nothing sent again
        m.worker.sent.clear()
        earned.clicked.emit()
        assert m.worker.sent == []
        assert w._badge_viewer.points_note.text() == "5 points needed for this badge"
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
    in OPS and be an AccountClient method."""
    import pathlib
    import re
    from src.gui.utils.account_client import AccountClient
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
        d._do_login()
        mw.worker.failed.emit("login", "invalid_code", "Invalid or expired code.")
        assert d.isVisible() and "Invalid or expired" in d.status.text()

    def test_stay_logged_in_tick_is_applied(self, mw):
        from src.gui.widgets.account_dialogs import AcceleratorLoginDialog
        d = AcceleratorLoginDialog(mw)
        d.ed_code.setText("abc")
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

    def test_account_window_shows_decay_and_the_balance(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        mw_logged_in.worker.succeeded.emit("get_status", {
            **self.ACCOUNT, "balance": 4,
            "last_decay": {"points": 2, "weeks": 3, "decayed_at": "2026-11-01T10:00:00+00:00"}})
        assert d.lbl_points.text() == "Points: 6  ·  Droplets: 💧 4"
        assert "-3 %" in d.lbl_decay.text() and "Last decay: -2 points" in d.lbl_decay.text()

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

    def test_account_window_logs_out(self, mw_logged_in):
        from src.gui.widgets.account_dialogs import AcceleratorAccountWindow
        d = AcceleratorAccountWindow(mw_logged_in)
        d.show()
        d._run("logout")
        assert mw_logged_in.worker.sent[-1] == ("logout", (), {})
        mw_logged_in.worker.succeeded.emit("logout", None)
        assert not d.isVisible()
