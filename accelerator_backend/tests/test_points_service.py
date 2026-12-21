"""event_store, identity and points_service - temp dirs, a fake identity check, and a
real HTTP round-trip on a local port (no Accelerator, no network)."""

import datetime
import io
import json
import os
import sys
import threading
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import event_store as ES
import identity as ID
import points_service as PS

RUN = "0123456789abcdef" * 4


def setup(n):
    return f"{n:064x}"


NOW = datetime.datetime(2026, 11, 30, 12, 0, tzinfo=datetime.timezone.utc)
TODAY = "2026-11-30"


@pytest.fixture
def store(tmp_path):
    return ES.EventStore(str(tmp_path))


def claim(n=1, timesteps=365):
    return {"settings_hash": setup(n), "timesteps": timesteps}


class TestEventStore:
    def test_a_run_is_written_once(self, store):
        assert store.write_run(7, RUN, TODAY, {"points": 1}) is True
        assert store.write_run(7, RUN, TODAY, {"points": 99}) is False      # never overwritten
        assert store.run_filenames(7) == [f"{TODAY}-{RUN}.json"]
        with open(os.path.join(store.root, "ledger", "7", "runs", f"{TODAY}-{RUN}.json")) as fh:
            assert json.load(fh) == {"points": 1}

    def test_unknown_user_has_nothing(self, store):
        assert store.run_filenames(5) == [] and store.badge_codes(5) == set()

    @pytest.mark.parametrize("uid", ["7", 0, -1, True, None, "../x"])
    def test_uid_must_be_a_positive_integer(self, store, uid):
        with pytest.raises(ValueError):
            store.run_filenames(uid)

    def test_badges(self, store):
        assert store.write_badge(7, {"code": "breg"}, "t") is True
        assert store.write_badge(7, {"code": "breg"}, "t2") is False
        assert store.badge_codes(7) == {"breg"}


class TestClaims:
    def test_awarded_then_same_settings(self, store):
        first = PS.handle_claim(store, 7, claim(1), lambda: NOW)
        assert first["status"] == "awarded" and first["total_points"] == 1
        again = PS.handle_claim(store, 7, claim(1), lambda: NOW)
        assert again["status"] == "same_settings" and again["total_points"] == 1
        tomorrow = NOW + datetime.timedelta(days=1)             # still the same setup
        assert PS.handle_claim(store, 7, claim(1), lambda: tomorrow)["status"] == "same_settings"

    def test_only_the_day_and_fingerprint_are_stored(self, store):
        PS.handle_claim(store, 7, claim(1), lambda: NOW)
        path = os.path.join(store.root, "ledger", "7", "runs", f"{TODAY}-{setup(1)}.json")
        with open(path) as fh:
            assert json.load(fh) == {"points": 1}

    def test_too_short_writes_nothing(self, store):
        res = PS.handle_claim(store, 7, claim(1, timesteps=5), lambda: NOW)
        assert res["status"] == "too_short" and store.run_filenames(7) == []

    def test_no_fingerprint(self, store):
        assert PS.handle_claim(store, 7, PS.clean_claim({}), lambda: NOW)["status"] == "no_settings_hash"

    def test_daily_cap_counts_today_only(self, store):
        for n in range(20):
            assert PS.handle_claim(store, 7, claim(n + 1), lambda: NOW)["status"] == "awarded"
        assert PS.handle_claim(store, 7, claim(99), lambda: NOW)["status"] == "daily_limit"
        tomorrow = NOW + datetime.timedelta(days=1)
        assert PS.handle_claim(store, 7, claim(99), lambda: tomorrow)["status"] == "awarded"

    def test_badge_at_five_points_once(self, store):
        results = [PS.handle_claim(store, 7, claim(n), lambda: NOW) for n in range(1, 8)]
        assert all(r["new_badges"] == [] for r in results[:4])
        assert [b["code"] for b in results[4]["new_badges"]] == ["breg"]
        assert results[5]["new_badges"] == [] and results[6]["new_badges"] == []
        assert store.badge_codes(7) == {"breg"}

    def test_users_are_separate(self, store):
        PS.handle_claim(store, 7, claim(1), lambda: NOW)
        assert PS.handle_claim(store, 8, claim(1), lambda: NOW)["status"] == "awarded"

    def test_status(self, store):
        for n in range(1, 6):
            PS.handle_claim(store, 7, claim(n), lambda: NOW)
        st = PS.status_of(store, 7)
        assert st["earned_points"] == 5 and st["balance"] == 5
        assert st["counted_runs"] == 5
        assert [b["code"] for b in st["badges"]] == ["breg"]
        assert st["next_badge"]["code"] == "thames"

    def test_clean_claim_drops_everything_else(self):
        body = {"settings_hash": RUN, "timesteps": "9", "kind": 3, "uid": 1, "points": 1000}
        assert PS.clean_claim(body) == {"settings_hash": RUN, "timesteps": None}


class TestProfileAndLeaderboard:
    def test_status_carries_the_ladder_and_an_empty_profile(self, store):
        st = PS.status_of(store, 7)
        assert [b["code"] for b in st["ladder"]][:2] == ["breg", "thames"]
        assert st["profile"] == {"show_on_leaderboard": False, "display_name": "",
                                 "country": "", "share_locations": False,
                                 "privacy_version": "", "academy_completed": []}
        assert st["purchases"] == []

    @pytest.mark.parametrize("body,ok", [
        ({"show_on_leaderboard": True, "display_name": "Ann"}, True),
        ({"show_on_leaderboard": False, "display_name": ""}, True),
        ({"show_on_leaderboard": True, "display_name": "  "}, False),      # opting in needs a name
        ({"show_on_leaderboard": "yes", "display_name": "Ann"}, False),
        ({"share_locations": "yes"}, False),
        ({"display_name": 5}, False),
        ({"display_name": "Ann"}, True)])             # only the keys sent change
    def test_clean_profile(self, body, ok):
        assert (PS.clean_profile(body) is not None) is ok

    def test_clean_profile_trims_and_limits_the_name(self):
        got = PS.clean_profile({"show_on_leaderboard": True,
                                "display_name": " A\x00b" + "x" * 100})
        assert got["display_name"].startswith("Ab") and len(got["display_name"]) == PS.NAME_MAX

    def _join(self, store, uid, name, runs):
        store.write_profile(uid, {"show_on_leaderboard": True, "display_name": name})
        for n in range(runs):
            PS.handle_claim(store, uid, claim(uid * 100 + n), lambda: NOW)

    def test_only_opted_in_users_are_ranked_best_first(self, store):
        self._join(store, 7, "Seven", 2)
        self._join(store, 8, "Eight", 6)
        PS.handle_claim(store, 9, claim(1), lambda: NOW)                    # never opted in
        store.write_profile(10, {"show_on_leaderboard": False, "display_name": "Ten"})
        rows = PS.leaderboard_rows(PS.leaderboard_entries(store), 7)
        assert [(r["rank"], r["username"], r["total_points"]) for r in rows] == \
            [(1, "Eight", 6), (2, "Seven", 2)]
        assert rows[0]["top_badge"] == "Breg" and rows[0]["top_badge_code"] == "breg"
        assert rows[1]["top_badge"] is None
        assert [r["is_me"] for r in rows] == [False, True]

    def test_rows_never_carry_an_id(self, store):
        self._join(store, 7, "Seven", 1)
        assert set(PS.leaderboard_rows(PS.leaderboard_entries(store), 7)[0]) == {
            "rank", "username", "country", "total_points", "top_badge", "top_badge_code",
            "is_me"}


class TestCountry:
    def test_country_is_optional_trimmed_and_shown_only_on_the_board(self, store):
        got = PS.clean_profile({"show_on_leaderboard": True, "display_name": "A",
                                "country": "  Austria "})
        assert got["country"] == "Austria"
        assert PS.clean_profile({"show_on_leaderboard": False, "display_name": ""})["country"] == ""
        store.write_profile(7, got)
        PS.handle_claim(store, 7, claim(1), lambda: NOW)
        assert PS.leaderboard_rows(PS.leaderboard_entries(store), 7)[0]["country"] == "Austria"


def earn(store, uid, n):
    """n counted runs, spread over days (at most 15 a day: the daily cap is 20)."""
    for k in range(n):
        day = NOW - datetime.timedelta(days=k // 15)
        PS.handle_claim(store, uid, claim(uid * 1000 + k), lambda day=day: day)


class TestShop:
    def buy(self, store, code, uid=7):
        return PS.handle_buy(store, uid, code, lambda: NOW)

    def test_the_price_list_hides_the_reward_item(self):
        codes = [i["code"] for i in PS.game.items_for_sale()]
        assert "mole" not in codes and codes[:2] == ["advanced", "expert"]

    def test_needs_the_breg_badge_first(self, store):
        earn(store, 7, 4)
        assert self.buy(store, "trout")["status"] == "badge_required"

    def test_buying_spends_points_but_keeps_the_badges(self, store):
        earn(store, 7, 12)
        res = self.buy(store, "trout")                      # 10 points
        assert res["status"] == "bought" and res["earned_points"] == 12 and res["balance"] == 2
        assert [b["code"] for b in res["badges"]] == ["breg"]
        assert [p["code"] for p in res["purchases"]] == ["trout"]
        assert self.buy(store, "trout")["status"] == "already_owned"

    def test_not_enough_points_and_requires(self, store):
        earn(store, 7, 5)
        assert self.buy(store, "otter")["status"] == "not_enough_points"
        assert self.buy(store, "otter")["missing"] == 15
        assert self.buy(store, "expert")["status"] == "requires_item"
        assert self.buy(store, "nothing")["status"] == "unknown_item"
        assert self.buy(store, "mole")["status"] == "reward_only"

    def test_reward_is_given_once_and_can_be_reset_only_if_free(self, store):
        first = PS.handle_reward(store, 7, "modflow_first_run", lambda: NOW)
        assert first["status"] == "granted" and first["items"] == ["mole"]
        assert PS.handle_reward(store, 7, "modflow_first_run", lambda: NOW)["status"] == "already_owned"
        back = PS.handle_reward(store, 7, "modflow_first_run", lambda: NOW, reset=True)
        assert back["status"] == "reset" and back["purchases"] == []
        assert PS.handle_reward(store, 7, "x", lambda: NOW)["status"] == "unknown_reward"

    def test_a_bought_item_is_never_taken_back_by_a_reset(self, store):
        store.write_purchase(7, "mole", 5, False, "t")
        assert PS.handle_reward(store, 7, "modflow_first_run", lambda: NOW,
                                reset=True)["status"] == "not_owned"


class TestAcademy:
    def test_a_level_pays_once_ever_and_reset_keeps_the_points(self, store):
        first = PS.handle_academy(store, 7, 1, lambda: NOW)
        assert first["status"] == "awarded" and first["points_awarded"] == 5
        assert first["earned_points"] == 5 and first["academy_completed"] == [1]
        assert [b["code"] for b in first["new_badges"]] == ["breg"]
        assert PS.handle_academy(store, 7, 1, lambda: NOW)["status"] == "already_done"
        store.reset_academy(7)
        assert store.academy_levels(7) == []
        again = PS.handle_academy(store, 7, 1, lambda: NOW)
        assert again["status"] == "already_done" and again["earned_points"] == 5

    @pytest.mark.parametrize("level", [0, 11, "1", None, True])
    def test_invalid_level(self, store, level):
        assert PS.handle_academy(store, 7, level, lambda: NOW) == {"status": "invalid_level"}

    def test_academy_points_add_to_run_points(self, store):
        earn(store, 7, 2)
        PS.handle_academy(store, 7, 3, lambda: NOW)
        assert PS.points_of(store, 7) == 7


class TestFeatures:
    def run(self, store, feature, n, timesteps=365):
        return PS.handle_feature_run(store, 7, {"feature": feature, **claim(n, timesteps)},
                                     lambda: NOW)

    def test_first_run_is_bronze_and_counts_once_per_feature(self, store):
        first = self.run(store, "modflow", 1)
        assert first["status"] == "awarded" and first["tier"] == "bronze" and first["new_tier"]
        assert self.run(store, "modflow", 1)["status"] == "same_settings"
        assert self.run(store, "glacier", 1)["status"] == "awarded"      # another feature

    def test_tiers_replace_each_other(self, store):
        results = [self.run(store, "pysnowclim", n) for n in range(1, 21)]
        assert results[18]["tier"] == "bronze" and not results[18]["new_tier"]
        assert results[19]["tier"] == "silver" and results[19]["new_tier"]

    def test_refusals(self, store):
        assert self.run(store, "x", 1)["status"] == "unknown_feature"
        assert self.run(store, "glacier", 1, timesteps=3)["status"] == "too_short"
        assert PS.handle_feature_run(store, 7, {"feature": "glacier"},
                                     lambda: NOW)["status"] == "no_settings_hash"

    def test_feature_badges_count_runs(self, store):
        self.run(store, "modflow", 1)
        self.run(store, "modflow", 2)
        assert PS.feature_badges(store, 7) == {"modflow": {"runs": 2}, "pysnowclim": {"runs": 0},
                                               "glacier": {"runs": 0}}


class TestFieldTest:
    def submit(self, store, uid, score, initials=None):
        return PS.handle_field_test_score(store, uid, {"score": score, "initials": initials},
                                          lambda: NOW)

    def test_own_best_and_record(self, store):
        first = self.submit(store, 7, 3000, "ab")
        assert first["status"] == "new_highscore" and first["record_status"] == "new_record"
        assert first["highscore"] == 3000 and first["record_initials"] == "AB"
        lower = self.submit(store, 8, 1000, "cd")
        assert lower["status"] == "new_highscore" and lower["record_status"] == "kept"
        assert lower["record_score"] == 3000 and lower["record_initials"] == "AB"
        worse = self.submit(store, 7, 10)
        assert worse["status"] == "kept" and worse["highscore"] == 3000

    def test_the_record_is_readable_without_an_own_best(self, store):
        self.submit(store, 7, 500, "xy")
        assert PS.field_test_scores(store) == {"record_score": 500, "record_initials": "XY"}

    @pytest.mark.parametrize("score", [-1, 10_000_001, "5", None, True, 1.5])
    def test_invalid_score_changes_nothing(self, store, score):
        assert self.submit(store, 7, score)["status"] == "invalid_score"
        assert store.read_field_test(7) == {} and store.read_field_test_record() == {}

    def test_initials_need_two_letters(self, store):
        assert self.submit(store, 7, 5, "a")["record_initials"] is None
        assert self.submit(store, 7, 9, "a1b2")["record_initials"] == "AB"


class TestPartialProfile:
    def test_only_the_keys_sent_change(self):
        base = {"show_on_leaderboard": True, "display_name": "Ann", "country": "AT",
                "share_locations": False, "privacy_version": "", "agreed_at": ""}
        got = PS.clean_profile({"share_locations": True}, base)
        assert got == {**base, "share_locations": True}

    def test_opting_in_needs_a_name_even_when_set_earlier_without(self):
        assert PS.clean_profile({"show_on_leaderboard": True}, {}) is None


class TestConsentProof:
    V = "2026-11-30-draft6"

    def test_the_version_is_validated_and_the_time_is_set_by_the_service(self, store):
        for bad in ("x", "2026-11-30-draft", 5, None, "2026-11-30\nX"):
            assert PS.clean_profile({"privacy_version": bad}, {}) is None
        ok = PS.clean_profile({"privacy_version": self.V, "agreed_at": "1999-01-01"}, {})
        assert ok["privacy_version"] == self.V and ok["agreed_at"] == ""   # client cannot set it

    def test_a_login_stores_the_version_once_with_its_time(self, store):
        PS.handle_touch(store, 7, lambda: NOW, {"privacy_version": self.V})
        prof = store.read_profile(7)
        assert prof["privacy_version"] == self.V and prof["agreed_at"] == NOW.isoformat()
        later = NOW + WEEK
        res = PS.handle_touch(store, 7, lambda: later, {"privacy_version": self.V})
        assert store.read_profile(7)["agreed_at"] == NOW.isoformat()      # unchanged
        assert res["profile"]["privacy_version"] == self.V
        PS.handle_touch(store, 7, lambda: later, {"privacy_version": "2027-01-01"})
        assert store.read_profile(7)["agreed_at"] == later.isoformat()    # a new notice

    def test_a_bad_version_in_touch_is_ignored(self, store):
        PS.handle_touch(store, 7, lambda: NOW, {"privacy_version": "junk"})
        assert store.read_profile(7) == {}

    def test_other_profile_changes_keep_the_proof(self, store):
        PS.handle_touch(store, 7, lambda: NOW, {"privacy_version": self.V})
        got = PS.clean_profile({"display_name": "A"}, store.read_profile(7))
        assert got["privacy_version"] == self.V and got["agreed_at"] == NOW.isoformat()

    def test_the_export_carries_the_proof(self, store):
        PS.handle_touch(store, 7, lambda: NOW, {"privacy_version": self.V})
        assert PS.export_of(store, 7, lambda: NOW)["profile"]["privacy_version"] == self.V


class TestRunLocations:
    def setup_consent(self, store, uid=7, on=True):
        store.write_profile(uid, PS.clean_profile({"share_locations": on}, {}))

    def send(self, store, lon, lat, uid=7, quota=None, day=TODAY):
        return PS.handle_location(store, uid, {"lon": lon, "lat": lat},
                                  {} if quota is None else quota, day)

    @pytest.mark.parametrize("lon,lat,cell", [(16.357, 48.067, (16.25, 48.25)),
                                              (-0.1, -0.1, (-0.25, -0.25)),
                                              (180, 90, (179.75, 89.75)),
                                              (-180, -90, (-179.75, -89.75))])
    def test_cells_are_half_a_degree(self, lon, lat, cell):
        assert PS.game.location_cell(lon, lat) == cell

    @pytest.mark.parametrize("lon,lat", [(181, 0), (0, 91), ("1", 2), (None, 2), (True, 1),
                                         (float("nan"), 1)])
    def test_invalid_locations(self, lon, lat):
        assert PS.game.location_cell(lon, lat) is None

    def test_without_consent_nothing_is_recorded(self, store):
        assert self.send(store, 16.3, 48.1)["status"] == "no_consent"
        self.setup_consent(store, on=False)
        assert self.send(store, 16.3, 48.1)["status"] == "no_consent"
        assert PS.run_location_rows(store) == []

    def test_counts_per_cell_and_nothing_else_is_stored(self, store):
        self.setup_consent(store)
        assert self.send(store, 16.3, 48.1)["status"] == "recorded"
        self.send(store, 16.4, 48.2)                                   # the same cell
        self.send(store, 100.0, 10.0)
        assert PS.run_location_rows(store) == [{"lon": 100.25, "lat": 10.25, "runs": 1},
                                               {"lon": 16.25, "lat": 48.25, "runs": 2}]
        with open(os.path.join(store.root, "ledger", "run_locations.json")) as fh:
            text = fh.read()
        assert "7" not in text.replace("16.25", "").replace("48.25", "") \
            .replace("100.25", "").replace("10.25", "") and "uid" not in text

    def test_daily_quota_is_in_memory_and_per_user(self, store):
        self.setup_consent(store)
        quota = {}
        for _ in range(PS.game.LOCATIONS_PER_DAY):
            assert self.send(store, 1, 1, quota=quota)["status"] == "recorded"
        assert self.send(store, 1, 1, quota=quota)["status"] == "daily_limit"
        assert self.send(store, 1, 1, quota=quota, day="2026-12-01")["status"] == "recorded"
        assert not os.path.exists(os.path.join(store.root, "ledger", "7", "quota.json"))

    def test_over_http_and_public_read(self, store):
        server = PS.make_server(store, "127.0.0.1", 0, verify=lambda t: {"uid": 7, "name": "S"},
                                now=lambda: NOW)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            call = TestHttp.call
            assert call(base + "/location", "t", {"lon": 1, "lat": 2})[1]["status"] == "no_consent"
            call(base + "/profile", "t", {"share_locations": True})
            assert call(base + "/location", "t", {"lon": 1, "lat": 2})[1]["status"] == "recorded"
            assert call(base + "/run_locations")[1] == {"rows": [{"lon": 1.25, "lat": 2.25, "runs": 1}]}
        finally:
            server.shutdown()
            server.server_close()


WEEK = datetime.timedelta(weeks=1)


class TestDecayRules:
    D = staticmethod(PS.game.decay_due)

    def test_nothing_within_the_first_week(self):
        assert self.D(100, NOW, 0, NOW + datetime.timedelta(days=6)) == (0, 0, 0)

    def test_first_week_is_three_percent_then_five_per_week(self):
        assert self.D(100, NOW, 0, NOW + WEEK) == (3, 1, 1)
        assert self.D(100, NOW, 0, NOW + 2 * WEEK) == (8, 2, 2)            # 100 * .97 * .95
        assert self.D(100, NOW, 1, NOW + 2 * WEEK) == (5, 1, 2)            # one more week: -5 %

    def test_never_below_five_and_nothing_to_take_at_or_under_it(self):
        assert self.D(6, NOW, 0, NOW + 10 * WEEK)[0] == 1                  # kept at 5
        assert self.D(5, NOW, 0, NOW + 10 * WEEK) == (0, 10, 10)
        assert self.D(0, NOW, 0, NOW + 3 * WEEK) == (0, 3, 3)


class TestDecay:
    def test_no_clock_no_decay(self, store):
        earn(store, 7, 20)
        assert PS.balance_of(store, 7, NOW + 50 * WEEK) == 20

    def test_touch_settles_the_decay_and_restarts_the_clock(self, store):
        earn(store, 7, 40)
        PS.handle_touch(store, 7, lambda: NOW)
        later = NOW + 2 * WEEK
        assert PS.balance_of(store, 7, later) == 37                   # 40 * .97 * .95, due not recorded
        res = PS.handle_touch(store, 7, lambda: later)
        assert res["decayed_points"] == 3 and res["inactive_weeks"] == 2
        assert res["balance"] == 37 and res["earned_points"] == 40
        assert res["last_decay"]["points"] == 3
        assert [b["code"] for b in res["badges"]][:1] == ["breg"]       # badges never decay
        assert PS.handle_touch(store, 7, lambda: later)["decayed_points"] == 0   # once

    def test_a_week_without_use_takes_nothing_twice(self, store):
        earn(store, 7, 40)
        PS.handle_touch(store, 7, lambda: NOW)
        PS.settle_decay(store, 7, NOW + WEEK)
        PS.settle_decay(store, 7, NOW + WEEK + datetime.timedelta(days=1))
        assert PS.decayed_of(store, 7) == 1                              # 40 * 3 % = 1.2 -> 1

    def test_buying_is_charged_after_the_decay(self, store):
        earn(store, 7, 40)
        PS.handle_touch(store, 7, lambda: NOW)
        res = PS.handle_buy(store, 7, "trout", lambda: NOW + 2 * WEEK)    # 37 - 10
        assert res["status"] == "bought" and res["balance"] == 27
        assert res["earned_points"] == 40

    def test_the_leaderboard_ranks_by_earned_points_not_by_what_is_left(self, store):
        for uid, name, runs in ((7, "Seven", 12), (8, "Eight", 11)):
            store.write_profile(uid, {"show_on_leaderboard": True, "display_name": name})
            earn(store, uid, runs)
        PS.handle_buy(store, 7, "trout", lambda: NOW)                    # balance 2, earned 12
        PS.handle_touch(store, 8, lambda: NOW)
        PS.settle_decay(store, 8, NOW + 6 * WEEK)                        # 8 loses some balance
        rows = PS.leaderboard_rows(PS.leaderboard_entries(store), 7)
        assert [(r["username"], r["total_points"]) for r in rows] == [("Seven", 12), ("Eight", 11)]
        assert rows[0]["top_badge"] == "Breg"


class TestExportAndDelete:
    def fill(self, store):
        earn(store, 7, 6)
        store.write_profile(7, {"show_on_leaderboard": True, "display_name": "Sev"})
        PS.handle_academy(store, 7, 1, lambda: NOW)
        PS.handle_buy(store, 7, "bottle", lambda: NOW)
        PS.handle_touch(store, 7, lambda: NOW)
        PS.handle_feature_run(store, 7, {"feature": "glacier", **claim(99)}, lambda: NOW)
        PS.handle_field_test_score(store, 7, {"score": 50, "initials": "ab"}, lambda: NOW)

    def test_export_holds_everything_for_the_caller_only(self, store):
        self.fill(store)
        earn(store, 8, 3)
        out = PS.export_of(store, 7, lambda: NOW)
        assert out["account_id"] == 7 and len(out["runs"]) == 6
        assert out["points"] == {"earned": 11, "balance": 9, "spent": 2, "decayed": 0}
        assert out["profile"]["display_name"] == "Sev" and "breg" in out["badges"]
        assert out["purchases"]["bottle"]["price_paid"] == 2
        assert out["academy"] == {"completed": [1], "points_levels": [1]}
        assert out["feature_runs"]["glacier"] == [{"date": TODAY, "fingerprint": setup(99)}]
        assert out["field_test"]["highscore"] == 50 and out["activity"]["decay_weeks_applied"] == 0
        assert all(r["fingerprint"] != setup(8 * 1000) for r in out["runs"])
        json.dumps(out)                                            # a plain JSON document

    def test_delete_needs_the_confirmation_and_removes_only_this_user(self, store):
        self.fill(store)
        earn(store, 8, 2)
        assert PS.handle_delete(store, 7, {})[0] == 400
        assert PS.handle_delete(store, 7, {"confirm": "yes"})[0] == 400
        assert PS.handle_delete(store, 7, {"confirm": True}) == {"status": "deleted"}
        assert store.run_filenames(7) == [] and store.read_profile(7) == {}
        assert not os.path.exists(os.path.join(store.root, "ledger", "7"))
        assert PS.points_of(store, 8) == 2
        assert PS.handle_delete(store, 7, {"confirm": True}) == {"status": "nothing_stored"}

    def test_a_deleted_user_is_off_the_leaderboard_and_can_start_again(self, store):
        self.fill(store)
        PS.handle_delete(store, 7, {"confirm": True})
        assert PS.leaderboard_entries(store) == []
        assert PS.handle_claim(store, 7, claim(1), lambda: NOW)["total_points"] == 1

    def test_anonymous_aggregates_stay(self, store):
        store.write_profile(7, {"share_locations": True})
        PS.handle_location(store, 7, {"lon": 1, "lat": 1}, {}, TODAY)
        PS.handle_field_test_score(store, 7, {"score": 50, "initials": "ab"}, lambda: NOW)
        PS.handle_delete(store, 7, {"confirm": True})
        assert PS.run_location_rows(store) and PS.field_test_scores(store)["record_score"] == 50

    def test_over_http(self, store):
        server = PS.make_server(store, "127.0.0.1", 0, verify=lambda t: {"uid": 7, "name": "S"},
                                now=lambda: NOW)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            call = TestHttp.call
            assert call(base + "/touch", "t", {})[1]["status"] == "active"
            assert call(base + "/export", "t")[1]["account_id"] == 7
            assert call(base + "/delete", "t", {})[0] == 400
            assert call(base + "/delete", "t", {"confirm": True})[1]["status"] == "deleted"
        finally:
            server.shutdown()
            server.server_close()


class TestIdentity:
    class _Resp:
        def __init__(self, body):
            self._b = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(self._b).encode()

    @pytest.fixture(autouse=True)
    def _clear(self):
        ID._cache.clear()

    def test_valid_token_is_cached(self, monkeypatch):
        calls = []

        def fake(req, timeout=None):
            calls.append(req.get_header("X-authorization"))
            return self._Resp({"uid": 7, "full_name": "A B", "email": "a@b.c"})
        monkeypatch.setattr(ID.urllib.request, "urlopen", fake)
        assert ID.verify("tok") == {"uid": 7, "name": "A B"}
        assert ID.verify("tok")["uid"] == 7
        assert calls == ["tok"]                                  # second call from the cache

    def test_cache_expires(self, monkeypatch):
        calls = []
        monkeypatch.setattr(ID.urllib.request, "urlopen",
                            lambda req, timeout=None: calls.append(1) or self._Resp({"uid": 7}))
        ID.verify("tok", now=lambda: 0)
        ID.verify("tok", now=lambda: ID.CACHE_SECONDS - 1)
        assert len(calls) == 1
        ID.verify("tok", now=lambda: ID.CACHE_SECONDS + 1)
        assert len(calls) == 2

    @pytest.mark.parametrize("code,expected", [(401, "unauthorized"), (403, "unauthorized"),
                                               (500, "unavailable")])
    def test_http_errors(self, monkeypatch, code, expected):
        def fake(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b""))
        monkeypatch.setattr(ID.urllib.request, "urlopen", fake)
        with pytest.raises(ID.IdentityError) as exc:
            ID.verify("tok")
        assert exc.value.code == expected

    def test_unreachable(self, monkeypatch):
        def fake(req, timeout=None):
            raise urllib.error.URLError("down")
        monkeypatch.setattr(ID.urllib.request, "urlopen", fake)
        with pytest.raises(ID.IdentityError) as exc:
            ID.verify("tok")
        assert exc.value.code == "unavailable"

    @pytest.mark.parametrize("body", [{"uid": "7"}, {"uid": 0}, {"uid": True}, {}, []])
    def test_response_without_a_valid_uid_is_refused(self, monkeypatch, body):
        monkeypatch.setattr(ID.urllib.request, "urlopen",
                            lambda req, timeout=None: self._Resp(body))
        with pytest.raises(ID.IdentityError) as exc:
            ID.verify("tok")
        assert exc.value.code == "unauthorized"

    def test_no_token(self):
        for token in (None, "", 5):
            with pytest.raises(ID.IdentityError) as exc:
                ID.verify(token)
            assert exc.value.reason == "no_token"

    def test_the_reason_says_why_without_a_token(self, monkeypatch):
        def fake(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 403, "x", {},
                                         io.BytesIO(b'{"detail":"Forbidden"}'))
        monkeypatch.setattr(ID.urllib.request, "urlopen", fake)
        with pytest.raises(ID.IdentityError) as exc:
            ID.verify("secret-token")
        assert exc.value.reason == 'accelerator_403 {"detail":"Forbidden"}'
        assert "secret" not in exc.value.reason

    def test_the_request_has_its_own_user_agent(self, monkeypatch):
        seen = {}

        def fake(req, timeout=None):
            seen.update(dict(req.header_items()))
            return self._Resp({"uid": 7})
        monkeypatch.setattr(ID.urllib.request, "urlopen", fake)
        ID.verify("tok")
        assert seen["User-agent"] == "CWatM-points-service/1" and seen["X-authorization"] == "tok"


class TestHttp:
    """The real server on a local port, with a fake identity check."""

    USERS = {"tok7": {"uid": 7, "name": "Seven"}, "tok8": {"uid": 8, "name": "Eight"}}

    @pytest.fixture
    def base(self, store):
        def verify(token):
            if token in self.USERS:
                return self.USERS[token]
            raise ID.IdentityError("unauthorized" if token != "down" else "unavailable")
        server = PS.make_server(store, "127.0.0.1", 0, verify=verify, now=lambda: NOW)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_address[1]}"
        server.shutdown()
        server.server_close()

    @staticmethod
    def call(url, token=None, body=None, bearer=False, raw=None):
        headers = {}
        if token:
            headers["Authorization" if bearer else "x-authorization"] = \
                ("Bearer " + token) if bearer else token
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_a_crashing_route_answers_500_not_a_dropped_connection(self, store):
        """An unexpected error inside a route must reach the caller as a JSON 500 (the
        tunnel turns a dropped connection into an opaque 520)."""
        def boom(token):
            raise PermissionError("read-only folder")
        server = PS.make_server(store, "127.0.0.1", 0, verify=boom, now=lambda: NOW)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            for url, body in ((base + "/me", None), (base + "/claim", {"settings_hash": "a" * 64})):
                status, answer = self.call(url, "t", body)
                assert status == 500 and answer == {"error": "internal",
                                                    "reason": "PermissionError"}
        finally:
            server.shutdown()
            server.server_close()

    def test_health_needs_no_token(self, base):
        assert self.call(base + "/health") == (200, {"ok": True})

    def test_claim_then_me(self, base):
        code, res = self.call(base + "/claim", "tok7", claim(1))
        assert code == 200 and res["status"] == "awarded" and res["total_points"] == 1
        code, me = self.call(base + "/me", "tok7")
        assert code == 200 and me["uid"] == 7 and me["earned_points"] == 1

    def test_bearer_token_also_works(self, base):
        assert self.call(base + "/me", "tok7", bearer=True)[0] == 200

    def test_identity_comes_from_the_token_not_the_body(self, base):
        body = {**claim(1), "uid": 8, "points": 500}
        self.call(base + "/claim", "tok7", body)
        assert self.call(base + "/me", "tok8")[1]["earned_points"] == 0
        assert self.call(base + "/me", "tok7")[1]["earned_points"] == 1

    def test_refused_token(self, base):
        assert self.call(base + "/claim", "nope", claim(1)) == (401, {"error": "unauthorized", "reason": ""})
        assert self.call(base + "/me") == (401, {"error": "unauthorized", "reason": ""})

    def test_accelerator_unreachable_is_503(self, base):
        assert self.call(base + "/me", "down") == (503, {"error": "identity_unavailable", "reason": ""})

    def test_bad_body(self, base):
        assert self.call(base + "/claim", "tok7", raw=b"not json")[0] == 400
        assert self.call(base + "/claim", "tok7", raw=b"[1]")[0] == 400

    def test_oversized_body(self, base):
        assert self.call(base + "/claim", "tok7", raw=b"x" * (PS.MAX_BODY_BYTES + 1))[0] == 413

    def test_profile_round_trip_and_leaderboard(self, base):
        assert self.call(base + "/profile", "tok7",
                         {"show_on_leaderboard": True, "display_name": "Sev"})[1] == \
            {"show_on_leaderboard": True, "display_name": "Sev", "country": "",
             "share_locations": False, "privacy_version": "", "academy_completed": []}
        self.call(base + "/claim", "tok7", claim(1))
        assert self.call(base + "/me", "tok7")[1]["profile"]["display_name"] == "Sev"
        code, res = self.call(base + "/leaderboard", "tok8")
        assert code == 200 and [(r["username"], r["is_me"]) for r in res["rows"]] == [("Sev", False)]
        assert self.call(base + "/leaderboard", "tok7")[1]["rows"][0]["is_me"] is True

    def test_leaderboard_is_refreshed_after_a_new_point(self, base):
        self.call(base + "/profile", "tok7", {"show_on_leaderboard": True, "display_name": "Sev"})
        assert self.call(base + "/leaderboard", "tok7")[1]["rows"][0]["total_points"] == 0
        self.call(base + "/claim", "tok7", claim(1))
        assert self.call(base + "/leaderboard", "tok7")[1]["rows"][0]["total_points"] == 1

    def test_bad_profile_and_login_needed(self, base):
        assert self.call(base + "/profile", "tok7",
                         {"show_on_leaderboard": True, "display_name": ""})[0] == 400
        assert self.call(base + "/profile", body={"show_on_leaderboard": False,
                                                  "display_name": ""})[0] == 401
        assert self.call(base + "/leaderboard")[0] == 401

    def test_the_new_routes_over_http(self, base):
        for n in range(5):
            self.call(base + "/claim", "tok7", claim(n + 1))
        assert [i["code"] for i in self.call(base + "/shop", "tok7")[1]["items"]][0] == "advanced"
        code, res = self.call(base + "/buy", "tok7", {"item": "bottle"})
        assert code == 200 and res["status"] == "bought" and res["balance"] == 3
        assert self.call(base + "/reward", "tok7", {"reward": "modflow_first_run"})[1]["status"] == "granted"
        assert self.call(base + "/academy", "tok7", {"level": 2})[1]["status"] == "awarded"
        assert self.call(base + "/academy/reset", "tok7", {})[1]["academy_completed"] == []
        assert self.call(base + "/feature", "tok7", {"feature": "glacier", **claim(9)})[1]["tier"] == "bronze"
        assert self.call(base + "/feature_badges", "tok7")[1]["glacier"] == {"runs": 1}
        assert self.call(base + "/field_test", "tok7", {"score": 700, "initials": "mo"})[0] == 200
        assert self.call(base + "/field_test", "tok7")[1]["highscore"] == 700
        assert self.call(base + "/field_test/record", "tok8")[1] == {"record_score": 700,
                                                                     "record_initials": "MO"}
        assert self.call(base + "/shop")[0] == 401                       # needs a login
        assert self.call(base + "/field_test/record")[1]["record_score"] == 700   # public

    def test_unknown_path(self, base):
        assert self.call(base + "/nothing", "tok7")[0] == 404
