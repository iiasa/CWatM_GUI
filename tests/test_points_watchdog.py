"""The watchdog decides from /health and starts the service only when it is down."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import points_watchdog as wd


class R:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data if data is not None else {"ok": True}

    def json(self):
        if self._data is ValueError:
            raise ValueError("not json")
        return self._data


def test_up_when_health_says_ok():
    assert wd.is_up("https://x", get=lambda u, timeout, headers=None: R()) is True


def test_down_on_503_html_or_no_answer():
    assert wd.is_up("https://x", get=lambda u, timeout, headers=None: R(503, ValueError)) is False
    assert wd.is_up("https://x", get=lambda u, timeout, headers=None: R(200, ValueError)) is False
    assert wd.is_up("https://x", get=lambda u, timeout, headers=None: R(200, {"ok": False})) is False

    def boom(u, timeout, headers=None):
        raise OSError("unreachable")
    assert wd.is_up("https://x", get=boom) is False


class Done:
    def __init__(self, code, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


def test_dispatch_started():
    assert wd.dispatch(run=lambda *a, **k: Done(0, "ok")) == (True, "dispatched")


def test_a_running_old_job_is_not_started_twice():
    ok, text = wd.dispatch(run=lambda *a, **k: Done(
        1, "", "Tunnel name 'cwatm-points' is in use by your job #1, which is still running"))
    assert ok is False and "not started twice" in text


def test_another_failure_is_reported():
    ok, text = wd.dispatch(run=lambda *a, **k: Done(1, "", "token expired"))
    assert ok is False and "token expired" in text


def test_wait_until_up_keeps_asking_then_gives_up():
    answers = [R(503, ValueError), R(503, ValueError), R()]
    assert wd.wait_until_up("https://x", get=lambda u, timeout, headers=None: answers.pop(0),
                            sleep=lambda s: None) is True
    t = [0]

    def clock():
        t[0] += 400
        return t[0]
    assert wd.wait_until_up("https://x", minutes=10, get=lambda u, timeout, headers=None: R(503, ValueError),
                            sleep=lambda s: None, clock=clock) is False


def test_main_does_nothing_when_up(monkeypatch, tmp_path):
    monkeypatch.setattr(wd, "LOG", str(tmp_path / "w.log"))
    monkeypatch.setattr(wd, "is_up", lambda url: True)
    called = []
    monkeypatch.setattr(wd, "dispatch", lambda: called.append(1) or (True, "x"))
    assert wd.main([]) == 0 and not called


def test_main_dispatches_when_down_and_check_only_does_not(monkeypatch, tmp_path):
    monkeypatch.setattr(wd, "LOG", str(tmp_path / "w.log"))
    monkeypatch.setattr(wd, "is_up", lambda url: False)
    called = []
    monkeypatch.setattr(wd, "dispatch", lambda: called.append(1) or (True, "dispatched"))
    monkeypatch.setattr(wd, "wait_until_up", lambda url, **k: True)
    monkeypatch.setattr(wd, "keep_visiting", lambda url, **k: 17)
    assert wd.main(["--check"]) == 1 and not called
    assert wd.main([]) == 0 and called


def test_the_visits_look_like_a_browsers():
    seen = {}
    wd.is_up("https://x", get=lambda u, timeout, headers=None: seen.update(h=headers) or R())
    assert "Mozilla" in seen["h"]["User-Agent"] and "text/html" in seen["h"]["Accept"]


def test_keep_visiting_visits_every_minute_for_the_given_time():
    t = [0.0]

    def clock():
        return t[0]

    def sleep(s):
        t[0] += s
    seen = []
    n = wd.keep_visiting("https://x", minutes=5, every=60,
                         get=lambda u, timeout, headers=None: seen.append(u) or R(),
                         sleep=sleep, clock=clock)
    assert n == 5 and len(seen) == 5
