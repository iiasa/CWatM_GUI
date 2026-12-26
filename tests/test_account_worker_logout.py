"""``AccountWorker.submit("logout")`` never waits behind the queued requests.

Logout needs no service, so it ends a running wait for the service, forgets the login
at once and answers on the next turn of the event loop - also while the worker thread
is busy (here: not even started, so a queued request would never answer).
"""

import pytest

pytestmark = pytest.mark.qt

from src.gui.utils import accelerator_account_client as AAC  # noqa: E402
from src.gui.utils.account_worker import AccountWorker  # noqa: E402


class _Auth:
    AcceleratorAuthError = AAC.auth.AcceleratorAuthError

    def __init__(self, error=None):
        self.logouts, self.error = 0, error

    def logout(self):
        if self.error:
            raise self.error
        self.logouts += 1


def _answers(worker):
    got = []
    worker.succeeded.connect(lambda op, result: got.append(("ok", op)))
    worker.failed.connect(lambda op, code, message: got.append(("failed", op, code)))
    return got


def test_logout_answers_at_once_even_with_requests_queued(qapp, monkeypatch):
    auth = _Auth()
    monkeypatch.setattr(AAC, "auth", auth)
    AAC._wake_cancel.clear()
    w = AccountWorker()                       # the thread is not running: nothing queued runs
    got = _answers(w)
    w.submit("award_run", "uid", {})
    w.submit("logout")
    assert auth.logouts == 1                  # forgotten here and now
    assert AAC._wake_cancel.is_set()          # a running wait for the service ends
    assert got == []                          # the answer is queued, never inside submit
    qapp.processEvents()
    assert got == [("ok", "logout")]
    assert w._queue.qsize() == 1              # the award stays queued (it fails fast later)


def test_a_failing_logout_is_reported(qapp, monkeypatch):
    monkeypatch.setattr(AAC, "auth", _Auth(error=RuntimeError("keyring locked")))
    w = AccountWorker()
    got = _answers(w)
    w.submit("logout")
    qapp.processEvents()
    assert got and got[0][:2] == ("failed", "logout")


def test_an_open_window_does_not_wait_behind_the_background_requests(qapp):
    from src.gui.utils.account_worker import AccountWorker
    w = AccountWorker()
    for op in ("award_run", "record_location", "award_run", "get_field_test_highscore"):
        w.submit(op)
    w.stop()
    items = [w._queue.get()[2] for _ in range(5)]
    assert [i and i[0] for i in items] == ["get_field_test_highscore", "award_run",
                                           "record_location", "award_run", None]
