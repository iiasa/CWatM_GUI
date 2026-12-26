"""``AccountWorker`` - a long-lived QThread that runs every CWatM account request.

Login, registration, points etc. are network calls of up to a few seconds, so they
never run on the GUI thread (a QThread worker). The UI calls
``submit(op, *args)`` and gets the answer through queued signals:

    succeeded(op, result)       result = the client method's return value
    failed(op, code, message)   code = AccountError.code, message = for the user
    busy(bool)                  a request is in flight

``op`` is the name of an ``AcceleratorAccountClient`` method (``OPS``). The client is
created lazily on the first request, on this thread, so creating the worker costs
nothing at startup. Requests run one at a time in the
order submitted. Arguments are never logged (they hold passwords).

**Logout never waits in that line**: it needs no service (it only forgets the stored
login), so ``submit("logout")`` ends a running wait for the service
(``cancel_wake``), forgets the login at once and answers ``succeeded("logout")`` on the
next turn of the event loop. Requests still queued then run without a login and fail
fast (``not_logged_in``), the queued runs stay on this computer for the next login.
"""

import itertools
import queue

from PySide6.QtCore import QThread, QTimer, Signal

from src.gui.utils.gui_log import get_logger

log = get_logger("account_worker")

OPS = frozenset({
    "restore", "login", "logout", "set_remember",
    "get_status", "touch_activity", "update_profile", "award_run",
    "get_leaderboard", "get_badges",
    "export_data", "reset_history", "delete_account",
    "record_location", "get_run_locations", "get_user_locations",
    "academy_complete_level", "academy_reset",
    "get_field_test_record", "get_field_test_highscore", "field_test_submit_score",
    "get_feature_badges", "record_feature_run",
    "get_shop_items", "buy", "claim_reward", "reset_reward",
})


# Somebody is looking at an open window that waits for these: they go before the requests
# sent in the background (runs, run locations). Requests of one kind keep their order.
_FIRST = frozenset({"get_field_test_record", "get_field_test_highscore",
                    "field_test_submit_score", "get_shop_items", "get_leaderboard"})


class AccountWorker(QThread):
    succeeded = Signal(str, object)
    failed = Signal(str, str, str)
    busy = Signal(bool)

    def __init__(self, remember=True, parent=None):
        super().__init__(parent)
        self._remember = remember
        self._queue = queue.PriorityQueue()       # (rank, number, request)
        self._numbers = itertools.count()
        self._client = None

    # ---- called from the GUI thread -------------------------------------------
    def submit(self, op, *args, **kwargs):
        """Queue one request (returns immediately)."""
        if op not in OPS:
            raise ValueError(f"unknown account operation: {op}")
        if op == "logout":
            self._logout_now()
            return
        self._put(0 if op in _FIRST else 1, (op, args, kwargs))

    def _put(self, rank, item):
        self._queue.put((rank, next(self._numbers), item))

    def _logout_now(self):
        """Forget the login here and now, not behind a request that waits for the
        service; the answer comes like any other (queued, so never inside submit)."""
        from src.gui.utils import accelerator_account_client as client
        client.cancel_wake()
        try:
            client.auth.logout()
        except Exception as e:  # noqa: BLE001 - surfaced to the UI, never crash
            from src.gui.utils.account_errors import translate_error
            err = translate_error(e)
            log.warning("account logout failed: %s (%s)", err.code, err.detail)
            QTimer.singleShot(0, lambda: self.failed.emit("logout", err.code, err.message))
            return
        log.info("account logout")
        QTimer.singleShot(0, lambda: self.succeeded.emit("logout", None))

    def stop(self):
        """Finish the queued requests, then close the client and end the thread."""
        self._put(2, None)

    # ---- runs on the worker thread --------------------------------------------
    def run(self):
        while True:
            item = self._queue.get()[2]
            if item is None:
                break
            op, args, kwargs = item
            self.busy.emit(True)
            try:
                if self._client is None:
                    from src.gui.utils.accelerator_account_client import (
                        AcceleratorAccountClient)
                    self._client = AcceleratorAccountClient(remember=self._remember)
                result = getattr(self._client, op)(*args, **kwargs)
                self.succeeded.emit(op, result)
            except Exception as e:  # noqa: BLE001 - surfaced to the UI, never crash
                from src.gui.utils.account_errors import translate_error
                err = translate_error(e)
                if err.code in ("offline", "server_error"):
                    log.warning("account %s failed: %s (%s)", op, err.code,
                                err.detail, exc_info=err.code == "server_error")
                else:
                    log.info("account %s: %s", op, err.code)
                self.failed.emit(op, err.code, err.message)
            finally:
                self.busy.emit(False)
        if self._client is not None:
            self._client.close()
            self._client = None
