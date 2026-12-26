"""`AcceleratorAccountClient` - the CWatM account over the Accelerator login.

No network and no keyring: `accelerator_auth` is replaced by a fake, so these cover
only what the client adds - the status dict the UI reads, the error codes it maps to,
"stay logged in", and the operations that are not built yet.
"""

import sys

import pytest

from src.gui.utils import accelerator_account_client as AAC
from src.gui.utils.account_errors import AccountError

ME = {"full_name": "SMILOVIC Mikhail", "email": "m@example.org",
      "roles": ["APP__VIEW"], "uid": 315}


class FakeAuth:
    AcceleratorAuthError = AAC.auth.AcceleratorAuthError

    def __init__(self, logged_in=True, me=None, redeem_error=None, me_error=None):
        self.logged_in = logged_in
        self.me = ME if me is None else me
        self.redeem_error = redeem_error
        self.me_error = me_error
        self.redeemed = []
        self.logouts = 0

    def is_logged_in(self):
        return self.logged_in

    def redeem_device_code(self, code):
        if self.redeem_error:
            raise self.redeem_error
        self.redeemed.append(code)
        self.logged_in = True

    def get_access_token(self):
        return "access-token"

    def who_am_i(self):
        if self.me_error:
            raise self.me_error
        return self.me

    def logout(self):
        self.logouts += 1
        self.logged_in = False


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    """The wake-up wait is real time; the tests that exercise it set their own values."""
    monkeypatch.setattr(AAC, "_WAKE_WAIT_S", 0)
    monkeypatch.setattr(AAC, "_WAKE_POLL_S", 0)
    AAC._wake_failed_at[0] = float('-inf')


@pytest.fixture
def fake(monkeypatch):
    f = FakeAuth()
    monkeypatch.setattr(AAC, "auth", f)
    monkeypatch.setenv("CWATM_GUI_POINTS_URL", "https://points.example")
    return f


class TestIdentity:
    def test_restore_without_a_stored_login_is_none(self, fake):
        fake.logged_in = False
        assert AAC.AcceleratorAccountClient().restore() is None

    def test_restore_returns_the_status(self, fake):
        status = AAC.AcceleratorAccountClient().restore()
        assert status["profile"]["username"] == "SMILOVIC Mikhail"
        assert status["uid"] == 315 and status["email"] == "m@example.org"

    def test_login_redeems_the_stripped_code_and_returns_the_status(self, fake):
        status = AAC.AcceleratorAccountClient().login("  abc123 ")
        assert fake.redeemed == ["abc123"]
        assert status["profile"]["uid"] == 315

    def test_login_and_restore_show_no_points_until_the_service_answers(self, fake):
        status = AAC.AcceleratorAccountClient().login("abc")
        assert status["earned_points"] == 0 and status["balance"] == 0
        assert status["badges"] == [] and status["purchases"] == []
        assert status["next_badge"] is None

    def test_username_falls_back_to_the_email_then_account(self, fake):
        fake.me = {"full_name": "", "email": "m@example.org", "uid": 1}
        assert AAC.AcceleratorAccountClient().restore()["profile"]["username"] \
            == "m@example.org"
        fake.me = {"uid": 1}
        assert AAC.AcceleratorAccountClient().restore()["profile"]["username"] \
            == "Account"

    def test_logout_forgets_the_login(self, fake):
        AAC.AcceleratorAccountClient().logout()
        assert fake.logouts == 1 and fake.logged_in is False


class TestErrors:
    @pytest.mark.parametrize("code", ["offline", "invalid_code", "not_logged_in",
                                      "session_expired"])
    def test_known_codes_pass_through_with_the_message(self, fake, code):
        fake.redeem_error = fake.AcceleratorAuthError("the reason", code)
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().login("x")
        assert exc.value.code == code and exc.value.message == "the reason"

    def test_anything_else_is_a_server_error(self, fake):
        fake.me_error = fake.AcceleratorAuthError("HTTP 500")
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == "server_error"

    def test_a_failed_login_does_not_ask_who_i_am(self, fake):
        fake.redeem_error = fake.AcceleratorAuthError("bad", "invalid_code")
        fake.me_error = AssertionError("who_am_i must not be called")
        with pytest.raises(AccountError):
            AAC.AcceleratorAccountClient().login("x")


class TestStayLoggedIn:
    def test_without_it_close_drops_the_stored_login(self, fake):
        AAC.AcceleratorAccountClient(remember=False).close()
        assert fake.logouts == 1

    def test_with_it_close_keeps_the_login(self, fake):
        AAC.AcceleratorAccountClient(remember=True).close()
        assert fake.logouts == 0

    def test_switching_it_off_forgets_now(self, fake):
        AAC.AcceleratorAccountClient().set_remember(False)
        assert fake.logouts == 1

    def test_switching_it_on_forgets_nothing(self, fake):
        AAC.AcceleratorAccountClient(remember=False).set_remember(True)
        assert fake.logouts == 0


class TestOperations:
    @pytest.mark.qt                      # imports the Qt worker
    def test_every_worker_operation_is_a_method_of_the_client(self):
        from src.gui.utils.account_worker import OPS
        assert sorted(op for op in OPS if not callable(getattr(AAC.AcceleratorAccountClient,
                                                             op, None))) == []

    def test_an_unknown_name_is_not_an_operation(self, fake):
        with pytest.raises(AttributeError):
            AAC.AcceleratorAccountClient().register


class FakeResponse:
    def __init__(self, code=200, body=None, text_only=False, text=""):
        self.status_code = code
        self._body = body
        self._text_only = text_only
        self.text = text

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        if self._text_only:
            raise ValueError("not json")
        return self._body


class FakeRequests:
    class RequestException(Exception):
        pass

    class Timeout(RequestException):
        pass

    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls, self.data = response, error, [], []

    def request(self, method, url, json=None, timeout=None, headers=None, data=None):
        self.calls.append((method, url, json, timeout, headers))
        self.data.append(data)
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def service(fake, monkeypatch):
    def install(response=None, error=None):
        f = FakeRequests(response, error)
        monkeypatch.setitem(sys.modules, "requests", f)
        return f
    return install


class TestPointsService:
    ME = {"uid": 315, "name": "M", "earned_points": 7, "balance": 7,
          "badges": [{"code": "breg", "name": "Breg", "points_required": 5}],
          "next_badge": {"code": "thames", "name": "Thames", "points_required": 15}}

    def test_get_status_adds_the_points_to_the_identity(self, service):
        f = service(FakeResponse(200, self.ME))
        status = AAC.AcceleratorAccountClient().get_status()
        assert status["profile"]["uid"] == 315 and status["earned_points"] == 7
        assert status["badges"][0]["code"] == "breg" and status["next_badge"]["code"] == "thames"
        method, url, _body, _timeout, headers = f.calls[0]
        assert (method, url) == ("GET", "https://points.example/me")
        assert headers["x-authorization"] == "access-token"

    def test_status_carries_the_ladder_and_the_profile_settings(self, service):
        me = {**self.ME, "ladder": [{"code": "breg", "name": "Breg", "points_required": 5}],
              "profile": {"show_on_leaderboard": True, "display_name": "Mo"}}
        service(FakeResponse(200, me))
        status = AAC.AcceleratorAccountClient().get_status()
        assert status["ladder"][0]["code"] == "breg"
        assert status["profile"]["show_on_leaderboard"] is True
        assert status["profile"]["display_name"] == "Mo"
        assert status["profile"]["username"] == "SMILOVIC Mikhail"      # identity kept

    def test_update_profile_posts_then_answers_the_status(self, service):
        f = service(FakeResponse(200, self.ME))
        status = AAC.AcceleratorAccountClient().update_profile(True, "Mo", "Austria", ignored=1)
        post, get = f.calls
        assert post[:3] == ("POST", "https://points.example/profile",
                            {"show_on_leaderboard": True, "display_name": "Mo",
                             "country": "Austria"})   # nothing else is sent
        assert get[1].endswith("/me") and status["earned_points"] == 7

    def test_only_the_given_profile_keys_are_sent(self, service):
        f = service(FakeResponse(200, self.ME))
        AAC.AcceleratorAccountClient().update_profile(share_locations=True)
        assert f.calls[0][2] == {"share_locations": True}

    def test_public_reads_work_logged_out(self, service, fake):
        f = service(FakeResponse(200, {"rows": [{"lon": 1.25, "lat": 2.25, "runs": 3}],
                                       "record_score": 5}))
        fake.get_access_token = lambda: (_ for _ in ()).throw(
            fake.AcceleratorAuthError("no login", "not_logged_in"))
        client = AAC.AcceleratorAccountClient()
        assert client.get_run_locations() == [{"lon": 1.25, "lat": 2.25, "runs": 3}]
        assert client.get_field_test_record()["record_score"] == 5
        assert f.calls[0][4] == {}                       # no token sent
        with pytest.raises(AccountError) as exc:         # everything else needs the login
            client.get_leaderboard()
        assert exc.value.code == "not_logged_in"

    def test_user_locations_are_not_offered(self, fake):
        assert AAC.AcceleratorAccountClient().get_user_locations() == []

    def test_leaderboard_and_badges(self, service):
        f = service(FakeResponse(200, {"rows": [{"rank": 1}, {"rank": 2}], "ladder": [{"code": "x"}]}))
        client = AAC.AcceleratorAccountClient()
        assert client.get_leaderboard(1) == [{"rank": 1}]
        assert client.get_badges() == [{"code": "x"}]
        assert f.calls[0][1].endswith("/leaderboard")

    def test_touch_activity_waits_for_a_sleeping_service_and_keeps_the_decay(self, service):
        f = service(FakeResponse(200, {**self.ME, "status": "active", "decayed_points": 3,
                                       "inactive_weeks": 2}))
        res = AAC.AcceleratorAccountClient().touch_activity()
        assert f.calls[0][:2] == ("GET", "https://points.example/me")   # profile lost?
        assert f.calls[1][:2] == ("POST", "https://points.example/touch")
        assert f.calls[0][3] == f.calls[1][3] == AAC._WAKE_TIMEOUT_S
        assert res["decayed_points"] == 3 and res["inactive_weeks"] == 2
        assert res["profile"]["username"] == "SMILOVIC Mikhail"     # still a status

    def test_touch_sends_the_agreed_privacy_version(self, service):
        f = service(FakeResponse(200, self.ME))
        AAC.AcceleratorAccountClient().touch_activity("2026-11-30-draft6")
        assert f.calls[1][2] == {"privacy_version": "2026-11-30-draft6"}
        AAC.AcceleratorAccountClient().touch_activity()
        assert f.calls[3][2] == {}

    def test_a_lost_profile_is_told_from_one_with_every_tick_off(self):
        blank = {"show_on_leaderboard": False, "display_name": "", "country": "",
                 "share_locations": False, "privacy_version": "", "academy_completed": []}
        assert AAC._profile_forgotten({"profile": blank})
        assert not AAC._profile_forgotten({"profile": {**blank, "privacy_version": "x"}})
        assert not AAC._profile_forgotten({"profile": {}}) and not AAC._profile_forgotten({})

    def test_the_login_alone_is_marked_as_identity_only(self, service):
        service(FakeResponse(200, self.ME))
        client = AAC.AcceleratorAccountClient()
        assert client.restore()["identity_only"]
        assert "identity_only" not in client.get_status()

    def test_export_and_delete(self, service, fake):
        f = service(FakeResponse(200, {"account_id": 315, "status": "deleted"}))
        client = AAC.AcceleratorAccountClient()
        assert client.export_data()["account_id"] == 315
        assert f.calls[0][:2] == ("GET", "https://points.example/export")
        assert client.delete_account("ignored") == {"status": "deleted"}
        assert f.calls[1][:3] == ("POST", "https://points.example/delete", {"confirm": True})
        assert fake.logouts == 1                                     # logged out afterwards

    def test_reset_history_keeps_the_login(self, service, fake):
        f = service(FakeResponse(200, self.ME))
        status = AAC.AcceleratorAccountClient().reset_history()
        assert f.calls[0][:3] == ("POST", "https://points.example/delete", {"confirm": True})
        assert fake.logouts == 0 and status["profile"]["username"] == "SMILOVIC Mikhail"

    def test_award_run_sends_only_the_fingerprint_and_timesteps(self, service):
        f = service(FakeResponse(200, {"status": "awarded", "points_awarded": 1,
                                       "total_points": 8, "new_badges": []}))
        res = AAC.AcceleratorAccountClient().award_run("run-uid", {
            "settings_hash": "a" * 64, "timesteps": 365, "title": "secret"})
        assert res["status"] == "awarded" and res["total_points"] == 8
        method, url, body, timeout, _h = f.calls[0]
        assert (method, url.endswith("/claim")) == ("POST", True)
        assert body == {"settings_hash": "a" * 64, "timesteps": 365}
        assert timeout == AAC._CLAIM_TIMEOUT_S

    @pytest.mark.parametrize("response,code", [
        (FakeResponse(401, {}), "session_expired"),
        (FakeResponse(429, {}), "rate_limited"),
        (FakeResponse(503, {}), "offline"),
        (FakeResponse(502, {}), "offline"),
        (FakeResponse(200, text_only=True), "offline"),          # the "waking up" page
        (FakeResponse(500, {"error": "x"}), "server_error"),
        (FakeResponse(200, [1, 2]), "server_error"),
    ])
    def test_service_answers_map_to_account_codes(self, service, response, code):
        service(response)
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == code

    def test_a_503_that_names_its_reason_is_not_called_waking_up(self, service):
        service(FakeResponse(503, {"error": "identity_unavailable",
                                   "reason": "unreachable:URLError"}))
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == "offline"                  # still kept and retried
        assert "cannot check your login with Accelerator (unreachable:URLError)" \
            in exc.value.message
        assert "waking up" not in exc.value.message

    def test_an_internal_error_of_the_service_is_a_server_error(self, service):
        service(FakeResponse(500, {"error": "internal", "reason": "PermissionError"}))
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == "server_error"
        assert "PermissionError" in exc.value.message

    def test_a_non_json_503_is_the_waking_page(self, service):
        service(FakeResponse(503, text_only=True))
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert "waking up" in exc.value.message

    def test_unreachable_service_is_offline(self, service):
        service(error=FakeRequests.Timeout("slow"))
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().award_run("u", {"settings_hash": "a" * 64})
        assert exc.value.code == "offline"

    def test_service_switched_off(self, fake, monkeypatch):
        monkeypatch.setenv("CWATM_GUI_POINTS_URL", "")
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().award_run("u", {})
        assert exc.value.code == "not_available"

    def test_expired_accelerator_login_is_reported(self, service, fake):
        service(FakeResponse(200, self.ME))
        fake.get_access_token = lambda: (_ for _ in ()).throw(
            fake.AcceleratorAuthError("Session expired.", "session_expired"))
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == "session_expired"


class SeqRequests(FakeRequests):
    """Answers in turn: ``answers`` is a list of responses (or exceptions); the last one repeats."""

    def __init__(self, answers):
        super().__init__()
        self.answers = list(answers)

    def request(self, method, url, json=None, timeout=None, headers=None, data=None):
        self.calls.append((method, url, json, timeout, headers))
        self.data.append(data)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class TestWakeUp:
    """A sleeping service is waited for on /health, then the request goes out again."""

    ME = {"uid": 315, "earned_points": 7, "balance": 7, "badges": [], "next_badge": None}

    def _install(self, monkeypatch, answers):
        f = SeqRequests(answers)
        monkeypatch.setitem(sys.modules, "requests", f)
        monkeypatch.setattr(AAC, "_WAKE_WAIT_S", 30)
        return f

    def test_an_empty_503_wakes_the_service_and_the_request_is_repeated(self, fake, monkeypatch):
        f = self._install(monkeypatch, [
            FakeResponse(503, text_only=True),                    # asleep
            FakeResponse(200, text_only=True),                    # the "starting" page
            FakeResponse(200, {"ok": True}),                      # /health: up
            FakeResponse(200, self.ME)])                          # the request again
        status = AAC.AcceleratorAccountClient().get_status()
        assert status["earned_points"] == 7
        wake = [c for c in f.calls if c[1].endswith("/health")]
        assert wake and "Mozilla" in wake[0][4]["User-Agent"]    # the wake-up visit looks like a browser
        assert f.calls[-1][1].endswith("/me")

    def test_a_service_that_does_not_wake_fails_and_the_next_call_fails_fast(
            self, fake, monkeypatch):
        f = self._install(monkeypatch, [FakeResponse(503, text_only=True)] * 40)
        monkeypatch.setattr(AAC, "_WAKE_WAIT_S", 0.01)
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == "offline"
        n = len(f.calls)
        monkeypatch.setattr(AAC, "_WAKE_WAIT_S", 30)              # but it failed a moment ago
        with pytest.raises(AccountError):
            AAC.AcceleratorAccountClient().get_status()
        assert not [c for c in f.calls[n:] if c[1].endswith("/health")]   # no second wait

    def test_a_service_that_answers_is_never_visited(self, fake, monkeypatch):
        f = self._install(monkeypatch, [FakeResponse(200, self.ME)])
        AAC.AcceleratorAccountClient().get_status()
        assert not [c for c in f.calls if c[1].endswith("/health")]

    def test_an_answered_error_does_not_trigger_a_wake(self, fake, monkeypatch):
        f = self._install(monkeypatch, [FakeResponse(401, {})])
        with pytest.raises(AccountError):
            AAC.AcceleratorAccountClient().get_status()
        assert len(f.calls) == 1


def _start_page(ticket):
    """The wkube gateway's "Starting your app" page (503, HTML with the wake ticket)."""
    return FakeResponse(503, text_only=True, text=(
        '<html><script>(() => {\n  let ticket = "%s";\n'
        '  fetch("/_wkube/wake", {method: "POST"});\n})();</script></html>' % ticket))


class TestWakeTicket:
    """The wkube gateway starts a sleeping app only for the start page's wake request:
    POST /_wkube/wake with the page's ticket, repeated until it answers "ready"."""

    ME = TestWakeUp.ME

    def _install(self, monkeypatch, answers):
        f = SeqRequests(answers)
        monkeypatch.setitem(sys.modules, "requests", f)
        monkeypatch.setattr(AAC, "_WAKE_WAIT_S", 30)
        return f

    def test_the_start_page_ticket_starts_the_app_and_the_request_is_repeated(
            self, fake, monkeypatch):
        f = self._install(monkeypatch, [
            _start_page("T1"),                                    # /me: asleep
            _start_page("T1"),                                    # /health: the page
            FakeResponse(200, {"state": "starting", "stage": "queued", "ticket": "T2"}),
            FakeResponse(200, {"state": "starting", "stage": "preparing", "ticket": "T3"}),
            FakeResponse(200, {"state": "ready"}),
            FakeResponse(200, {"ok": True}),                      # /health: up
            FakeResponse(200, self.ME)])                          # /me again
        status = AAC.AcceleratorAccountClient().get_status()
        assert status["earned_points"] == 7
        wakes = [(c, d) for c, d in zip(f.calls, f.data) if c[1].endswith("/_wkube/wake")]
        assert [c[0] for c, _ in wakes] == ["POST"] * 3
        assert [d for _, d in wakes] == [{"ticket": "T1"}, {"ticket": "T2"},
                                         {"ticket": "T3"}]       # always the newest ticket
        assert wakes[0][0][4]["Origin"] == "https://points.example"
        assert f.calls[-1][1].endswith("/me")

    @pytest.mark.parametrize("state", ["cooling_down", "rate_limited", "not_found"])
    def test_a_start_the_gateway_refuses_stops_the_wait(self, fake, monkeypatch, state):
        f = self._install(monkeypatch, [
            _start_page("T1"), _start_page("T1"),
            FakeResponse(200, {"state": state, "retry_after": 300}),
            FakeResponse(200, {"ok": True})])                     # never asked for
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == "offline"
        assert len([c for c in f.calls if c[1].endswith("/_wkube/wake")]) == 1
        assert len([c for c in f.calls if c[1].endswith("/health")]) == 1

    def test_a_bad_ticket_fetches_the_page_again(self, fake, monkeypatch):
        f = self._install(monkeypatch, [
            _start_page("OLD"), _start_page("OLD"),
            FakeResponse(200, {"state": "bad_ticket"}),
            _start_page("NEW"),                                   # /health: a fresh page
            FakeResponse(200, {"state": "ready"}),
            FakeResponse(200, {"ok": True}),
            FakeResponse(200, self.ME)])
        AAC.AcceleratorAccountClient().get_status()
        sent = [d for c, d in zip(f.calls, f.data) if c[1].endswith("/_wkube/wake")]
        assert sent == [{"ticket": "OLD"}, {"ticket": "NEW"}]

    @pytest.mark.parametrize("code", [502, 504, 520, 530])
    def test_a_broken_gateway_is_not_waited_for(self, fake, monkeypatch, code):
        """The proxy's own error (no start page) means down, not asleep: give up after
        _WAKE_DOWN_TRIES answers instead of waiting the whole _WAKE_WAIT_S."""
        monkeypatch.setattr(AAC, "_WAKE_POLL_S", 0)
        f = self._install(monkeypatch, [FakeResponse(code, text_only=True,
                                                     text=f"error code: {code}")] * 50)
        monkeypatch.setattr(AAC, "_WAKE_WAIT_S", 600)
        with pytest.raises(AccountError) as exc:
            AAC.AcceleratorAccountClient().get_status()
        assert exc.value.code == "offline"
        health = [c for c in f.calls if c[1].endswith("/health")]
        assert len(health) == AAC._WAKE_DOWN_TRIES
        assert not [c for c in f.calls if c[1].endswith("/_wkube/wake")]

    def test_a_plain_503_without_a_page_is_still_waited_for(self, fake, monkeypatch):
        """An empty 503 can be a gateway that is starting the app: keep asking."""
        f = self._install(monkeypatch, [FakeResponse(503, text_only=True)] * 6 + [
            FakeResponse(200, {"ok": True}), FakeResponse(200, self.ME)])
        AAC.AcceleratorAccountClient().get_status()
        assert len([c for c in f.calls if c[1].endswith("/health")]) > AAC._WAKE_DOWN_TRIES

    def test_cancel_ends_the_wait_and_the_next_call_may_wait_again(self, fake, monkeypatch):
        monkeypatch.setattr(AAC, "_WAKE_POLL_S", 0.01)
        f = self._install(monkeypatch, [FakeResponse(503, text_only=True)])

        def health_then_cancel(*args, **kwargs):
            AAC.cancel_wake()                         # e.g. the user logs out meanwhile
            return FakeResponse(503, text_only=True)

        f.request = lambda method, url, **kw: (
            health_then_cancel() if url.endswith("/health")
            else FakeResponse(503, text_only=True))
        monkeypatch.setattr(AAC, "_WAKE_WAIT_S", 600)
        with pytest.raises(AccountError):
            AAC.AcceleratorAccountClient().get_status()   # returns at once, not after 600 s
        assert AAC._wake_failed_at[0] == float('-inf')   # not marked as a failed wake

    def test_the_wake_requests_share_one_session(self, fake, monkeypatch):
        class Session:
            opened, closed = [], []

            def __init__(self):
                Session.opened.append(self)

            def request(self, *args, **kwargs):
                return f.request(*args, **kwargs)

            def close(self):
                Session.closed.append(self)

        f = self._install(monkeypatch, [
            _start_page("T1"), _start_page("T1"),
            FakeResponse(200, {"state": "ready"}),
            FakeResponse(200, {"ok": True}),
            FakeResponse(200, self.ME)])
        f.Session = Session
        AAC.AcceleratorAccountClient().get_status()
        assert len(Session.opened) == 1 and Session.closed == Session.opened
