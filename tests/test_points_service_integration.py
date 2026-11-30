"""The GUI's Accelerator client against the real points service on a local port - the
contract between them (request fields, answer shape, GUI status keys). Only the
Accelerator identity check is faked."""

import datetime
import os
import sys
import threading

import pytest

pytest.importorskip("requests")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "accelerator_backend"))

import event_store  # noqa: E402
import points_service  # noqa: E402

from src.gui.utils import accelerator_account_client as AAC  # noqa: E402
from src.gui.utils.account_errors import AccountError  # noqa: E402

H = "c" * 64


class _Auth:
    AcceleratorAuthError = AAC.auth.AcceleratorAuthError

    def get_access_token(self):
        return "tok"

    def logout(self):
        pass

    def who_am_i(self):
        return {"full_name": "Test User", "email": "t@example.org", "uid": 42, "roles": []}


@pytest.fixture
def client(tmp_path, monkeypatch):
    now = datetime.datetime(2026, 11, 30, 9, 0, tzinfo=datetime.timezone.utc)
    server = points_service.make_server(
        event_store.EventStore(str(tmp_path)), "127.0.0.1", 0,
        verify=lambda token: {"uid": 42, "name": "Test User"} if token == "tok"
        else (_ for _ in ()).throw(points_service.identity.IdentityError("unauthorized")),
        now=lambda: now)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("CWATM_GUI_POINTS_URL", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setattr(AAC, "auth", _Auth())
    yield AAC.AcceleratorAccountClient()
    server.shutdown()
    server.server_close()


def test_a_run_earns_a_point_once_per_setup(client):
    first = client.award_run("run-uid", {"settings_hash": H, "timesteps": 365})
    assert first["status"] == "awarded" and first["total_points"] == 1
    again = client.award_run("other-run-uid", {"settings_hash": H, "timesteps": 365})
    assert again["status"] == "same_settings"


def test_the_status_shows_the_points_and_the_next_badge(client):
    for n in range(5):
        client.award_run("u", {"settings_hash": f"{n:064x}", "timesteps": 365})
    status = client.get_status()
    assert status["earned_points"] == 5 and status["balance"] == 5
    assert [b["code"] for b in status["badges"]] == ["breg"]
    assert status["next_badge"]["code"] == "thames"
    assert status["profile"]["username"] == "Test User"


def test_leaderboard_opt_in_and_ranking(client):
    assert client.get_leaderboard() == []                      # nobody opted in
    client.award_run("u", {"settings_hash": H, "timesteps": 365})
    status = client.update_profile(True, "Tester")
    assert status["profile"]["show_on_leaderboard"] is True
    assert status["profile"]["display_name"] == "Tester"
    assert status["profile"]["username"] == "Test User"        # identity untouched
    assert status["ladder"][0]["code"] == "breg" and client.get_badges() == status["ladder"]
    rows = client.get_leaderboard()
    assert [(r["rank"], r["username"], r["total_points"], r["is_me"]) for r in rows] == \
        [(1, "Tester", 1, True)]
    client.update_profile(False, "")
    assert client.get_leaderboard() == []


def test_country_travels_with_the_profile(client):
    client.award_run("u", {"settings_hash": H, "timesteps": 365})
    status = client.update_profile(True, "Tester", "Austria")
    assert status["profile"]["country"] == "Austria"
    assert client.get_leaderboard()[0]["country"] == "Austria"


def test_locations_need_consent_and_are_public_cells(client):
    assert client.record_location(16.357, 48.067)["status"] == "no_consent"
    status = client.update_profile(share_locations=True)
    assert status["profile"]["share_locations"] is True
    assert client.record_location(16.357, 48.067)["status"] == "recorded"
    assert client.get_run_locations() == [{"lon": 16.25, "lat": 48.25, "runs": 1}]
    assert client.update_profile(True, "T")["profile"]["share_locations"] is True   # kept


def test_touch_export_and_delete(client):
    _earn(client, 3)
    touched = client.touch_activity()
    assert touched["status"] == "active" and touched["decayed_points"] == 0
    assert touched["profile"]["username"] == "Test User" and touched["earned_points"] == 3
    data = client.export_data()
    assert data["points"]["earned"] == 3 and len(data["runs"]) == 3
    after = client.reset_history()
    assert after["earned_points"] == 0 and after["profile"]["username"] == "Test User"


def test_the_consent_proof_reaches_the_ledger(client):
    touched = client.touch_activity("2026-11-30-draft6")
    assert touched["profile"]["privacy_version"] == "2026-11-30-draft6"
    assert client.export_data()["profile"]["agreed_at"]               # set by the service
    assert client.update_profile(True, "T")["profile"]["privacy_version"] == "2026-11-30-draft6"


def _earn(client, n):
    for k in range(n):
        client.award_run("u", {"settings_hash": f"{k:064x}", "timesteps": 365})


def test_shop_buy_is_a_status_and_a_refusal_is_an_error(client):
    assert [i["code"] for i in client.get_shop_items()][:2] == ["advanced", "expert"]
    with pytest.raises(AccountError) as exc:
        client.buy("trout")                                   # no Breg badge yet
    assert exc.value.code == "badge_required"
    _earn(client, 12)
    bought = client.buy("trout")
    assert bought["status"] == "bought" and bought["balance"] == 2
    assert bought["profile"]["username"] == "Test User" and bought["email"] == "t@example.org"
    assert [p["code"] for p in bought["purchases"]] == ["trout"]
    with pytest.raises(AccountError) as exc:
        client.buy("otter")
    assert exc.value.code == "not_enough_points" and "more droplet" in exc.value.message
    assert client.get_status()["purchases"][0]["code"] == "trout"


def test_reward_round_trip_returns_a_status(client):
    got = client.claim_reward("modflow_first_run")
    assert got["status"] == "granted" and "profile" in got
    assert [p["code"] for p in got["purchases"]] == ["mole"]
    assert client.reset_reward("modflow_first_run")["purchases"] == []


def test_academy_points_and_progress(client):
    done = client.academy_complete_level(1)
    assert done["status"] == "awarded" and done["academy_completed"] == [1]
    assert client.get_status()["profile"]["academy_completed"] == [1]
    assert client.get_status()["earned_points"] == 5
    assert client.academy_reset()["academy_completed"] == []
    assert client.get_status()["earned_points"] == 5          # points stay


def test_feature_badges_and_field_test(client):
    res = client.record_feature_run("glacier", {"settings_hash": H, "timesteps": 365})
    assert res["status"] == "awarded" and res["tier"] == "bronze" and res["new_tier"]
    assert client.get_feature_badges()["glacier"] == {"runs": 1}
    assert client.get_field_test_record() == {"record_score": 0, "record_initials": None}
    sub = client.field_test_submit_score(1200, "mo")
    assert sub["status"] == "new_highscore" and sub["record_initials"] == "MO"
    assert client.get_field_test_highscore()["highscore"] == 1200


@pytest.mark.qt          # imports account_ui
def test_every_refusal_is_a_status_the_gui_knows(client):
    from src.gui.components.account_ui import _AWARD_FINAL
    results = [client.award_run("u", {"timesteps": 365}),
               client.award_run("u", {"settings_hash": H, "timesteps": 3})]
    assert {r["status"] for r in results} == {"no_settings_hash", "too_short"}
    assert {r["status"] for r in results} <= _AWARD_FINAL


def test_a_refused_token_is_a_session_problem(client, monkeypatch):
    class _Bad(_Auth):
        def get_access_token(self):
            return "wrong"
    monkeypatch.setattr(AAC, "auth", _Bad())
    with pytest.raises(AccountError) as exc:
        client.get_status()
    assert exc.value.code == "session_expired"
