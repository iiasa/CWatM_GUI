"""The privacy notice must describe what the code does - checked where it can be.

A notice that drifts from the code is worse than none: these tests tie the facts the
notice states (its version, the offline-queue file and how long it is kept, what a
counted run sends) to the constants the code uses, and check that the notice is
bundled into the exe and that registering without consent is impossible.
"""

import os
import re

import pytest

# needs Qt (imports a module that imports PySide6) - skipped by the CI job without Qt
pytestmark = pytest.mark.qt

from src.gui.utils import account_config, account_runs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "documentation", account_config.PRIVACY_DOC)


@pytest.fixture(scope="module")
def notice():
    with open(DOC, encoding="utf-8") as f:
        # whitespace normalised: the markdown wraps phrases across lines
        return " ".join(f.read().split())


def test_version_line_matches_the_version_sent_at_sign_up(notice):
    m = re.search(r"\*\*Version (\d{4}-\d{2}-\d{2})", notice)
    assert m, "the notice has no 'Version YYYY-MM-DD' line"
    assert account_config.PRIVACY_VERSION.startswith(m.group(1))


def test_draft_marker_matches(notice):
    # a draft version string must go with a notice that says it is a draft
    is_draft = "draft" in account_config.PRIVACY_VERSION
    assert ("DRAFT" in notice) == is_draft


def test_offline_queue_facts(notice):
    assert account_runs._PENDING_NAME in notice
    assert f"after {account_runs._MAX_AGE_DAYS} days" in notice


def test_every_field_a_run_sends_is_named(notice):
    meta = account_runs.run_meta({"kind": "run", "timesteps": 1, "duration_s": 1.0,
                                  "settings_hash": "0" * 64}, "1.07")
    words = {"timesteps": "number of timesteps", "settings_hash": "fingerprint"}
    assert set(meta) == set(words), "run_meta changed - update the notice"
    for phrase in words.values():
        assert phrase in notice
    # what is no longer collected must not be claimed either
    for gone in ("GUI version", "run time", "run kind"):
        assert gone not in notice, gone
    assert "**not stored**: the number of timesteps" in notice
    assert "which level it was" in notice


def test_bundled_into_the_exe():
    with open(os.path.join(ROOT, "cwatm_gui_dir.spec"), encoding="utf-8") as f:
        assert account_config.PRIVACY_DOC in f.read()


def _service():
    """The points service modules (a separate component, imported by path)."""
    import sys
    sys.path.insert(0, os.path.join(ROOT, "accelerator_backend"))
    import event_store
    import game
    import identity
    import points_service
    return event_store, game, identity, points_service


def test_every_kind_of_data_the_service_stores_is_in_the_notice(notice, tmp_path):
    """The export is everything stored for one user: a new key means a new kind of data
    - the notice (and this table) must be updated with it."""
    event_store, _game, _identity, ps = _service()
    out = ps.export_of(event_store.EventStore(str(tmp_path)), 7)
    named = {"account_id": "account number", "points": "one point and one droplet",
             "profile": "display name", "runs": "fingerprint", "badges": "river badge",
             "purchases": "Shop purchases", "academy": "Academy level",
             "feature_runs": "feature badge", "field_test": "Field Test",
             "activity": "last used CWatM GUI", "decay": "point decay",
             "exported_at": None}
    assert set(out) == set(named), "export_of changed - update the notice and this test"
    for phrase in filter(None, named.values()):
        assert phrase in notice, phrase
    # the profile's own fields
    profile = ps.clean_profile({"display_name": "x"}, {})
    fields = {"show_on_leaderboard": "leaderboard", "display_name": "display name",
              "country": "country", "share_locations": "anonymous run locations",
              "privacy_version": "version of this notice you agreed to",
              "agreed_at": "version of this notice you agreed to"}
    assert set(profile) == set(fields), "profile fields changed - update the notice"
    for phrase in fields.values():
        assert phrase in notice, phrase


def test_the_numbers_the_notice_states_are_the_code_constants(notice):
    _event_store, game, identity, ps = _service()
    assert f"-{game.DECAY_FIRST_WEEK_PCT} % after one week" in notice
    assert f"-{game.DECAY_WEEKLY_PCT} % a week" in notice
    assert f"never below {game.DECAY_MIN_POINTS} droplets" in notice
    assert f"at most {identity.CACHE_SECONDS // 60} minutes" in notice
    assert "0.5° cell" in notice and game.LOCATION_CELL_DEGREES == 0.5
    assert f"silver at {game.TIER_SILVER}, gold at {game.TIER_GOLD}" in notice
    assert game.ACADEMY_POINTS > 0 and "earns points once" in notice


def test_anonymous_aggregates_hold_no_user(notice, tmp_path):
    """The two files the notice calls 'without any link to you' really hold no user."""
    event_store, _game, _identity, ps = _service()
    store = event_store.EventStore(str(tmp_path))
    store.write_profile(42, {"share_locations": True})
    ps.handle_location(store, 42, {"lon": 16.3, "lat": 48.1}, {}, "2026-11-30")
    ps.handle_field_test_score(store, 42, {"score": 100, "initials": "ab"})
    import json
    expected = {"run_locations.json": {"cells"},
                "field_test_record.json": {"score", "initials", "set_at"}}
    for name, keys in expected.items():
        with open(os.path.join(str(tmp_path), "ledger", name), encoding="utf-8") as fh:
            data = json.load(fh)
        assert set(data) == keys, name                      # no user field, ever
        if name == "run_locations.json":
            assert all("," in cell and isinstance(n, int) for cell, n in data["cells"].items())
    assert "Kept without any link to you" in notice


def test_deleting_the_data_and_the_accelerator_account_are_both_explained(notice):
    from src.gui.widgets.account_dialogs import ACCELERATOR_ACCOUNT_NOTE
    assert "Reset my CWatM history" in notice
    assert "contact Accelerator support (accelerator.iiasa.ac.at)" in notice
    assert ACCELERATOR_ACCOUNT_NOTE.startswith("To delete your Accelerator account itself")


def test_nothing_else_is_named_as_a_processor(notice):
    for gone in ("Supabase", "Gmail", "password-reset codes"):
        assert gone not in notice, gone
    assert "Nobody else" in notice


def test_notice_describes_the_shop(notice):
    # the purchases table and the local copy of what is owned (account_ui caches it
    # under account/owned/<user>), and that deleting the account removes purchases
    from src.gui.components import account_ui
    assert "account/owned/" in account_ui.AccountMixin._owned_cache_key(None, "x")
    for phrase in ("Shop purchases", "the droplets paid", "marked as given",
                   "list of Shop items you own", "droplets paid",
                   "badges, Shop purchases, point decays"):
        assert phrase in notice, phrase


def test_notice_describes_the_point_decay(notice):
    # the rule the notice states = the rule the GUI explains (account_ui.DECAY_RULE)
    from src.gui.components.account_ui import DECAY_RULE
    for number in ("-3 %", "-5 %", "5 droplets"):
        assert number in DECAY_RULE and number in notice, number
    assert "time of your last login" in notice


def test_notice_describes_the_field_test_highscore(notice):
    from src.gui.widgets import academy_field_test as ft
    assert "field_test_submit_score" in ft._HIGHSCORE_OPS
    for phrase in ("Field Test: your best score", "it earns no points",
                   "the 2 to 3 initials you typed for it",
                   "The Field Test record of all users",
                   "only with the initials",
                   "While logged out it stays on your computer only"):
        assert phrase in notice, phrase


def test_notice_describes_the_feature_badges(notice):
    from src.gui.utils import account_shop
    assert set(account_shop.FEATURE_BADGES) == {"modflow", "pysnowclim", "glacier"}
    for phrase in ("coupled MODFLOW, pySnowClim or glaciers",
                   "the same one-way settings fingerprint and the day - nothing else",
                   "the same settings count once per feature"):
        assert phrase in notice, phrase
    _event_store, game, _identity, _ps = _service()
    assert set(game.FEATURES) == set(account_shop.FEATURE_BADGES)


def test_notice_describes_the_run_locations(notice):
    for phrase in ("first gauge", "0.5° cell", "anonymous", "cannot be shown, exported or "
                   "reset per person", "Count where my runs happen", "Info ▸ World Map",
                   "Only runs that earn a point", "Your own location is **not** stored",
                   "without your account number, name or email"):
        assert phrase in notice, phrase


def test_the_leaderboard_opt_in_says_who_sees_what_and_how_to_withdraw(notice):
    """Microsoft Store policy 10.5.2: describe how the information is shared, with what
    types of parties, and offer a way to rescind - in the UI, not only in the policy."""
    from src.gui.widgets.account_dialogs import LEADERBOARD_CONSENT
    for phrase in ("Other CWatM GUI users", "name, country, points and highest badge",
                   "switch this off at any time"):
        assert phrase in LEADERBOARD_CONSENT
    assert "leaderboard" in notice and "only if you opt in" in notice
