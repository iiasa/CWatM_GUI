"""``AccountError`` - how every failure of the CWatM account reaches the UI.

``code`` is a stable identifier the UI branches on (``offline``, ``session_expired``,
``not_logged_in``, ``invalid_code``, ``not_available``, Shop refusals ...), ``message`` a
sentence for the user, ``detail`` the technical text (logged, never shown). Light module
(no network, no Qt): the account worker and the client import it at startup.
"""

MESSAGES = {
    "not_available": "This part of the CWatM account is not available.",
    "offline": "No connection to the CWatM points service. "
               "Check your internet connection and try again.",
    # the service answers with a "starting your app" page while it wakes up: still
    # code "offline" (kept and retried), but it says so instead of blaming the internet
    "waking": "The CWatM points service is waking up - this can take 1-2 minutes. "
              "Please try again shortly.",
    # the service itself answered 503/500 with a reason (it is up, something behind it is not)
    "identity_unavailable": "The CWatM points service is running but cannot check your "
                            "login with Accelerator ({reason}).",
    "internal": "The CWatM points service hit an internal error ({reason}).",
    "invalid_input": "Please check your input.",
    "invalid_code": "The code is wrong or has expired. Request a new one.",
    "rate_limited": "Too many requests. Please wait a moment and try again.",
    "not_logged_in": "You are not logged in.",
    "session_expired": "Your login has expired. Please log in again.",
    "server_error": "The CWatM points service reported an error. "
                    "Please try again later.",
    # the Shop (a refused purchase)
    "unknown_item": "This item is not sold in the Shop.",
    "already_owned": "You already own this.",
    "badge_required": "The Shop opens once you have earned the Breg badge.",
    "requires_item": "Buy the previous item first.",
    "not_enough_points": "You do not have enough droplets for this.",
    "reward_only": "This is a reward - it cannot be bought.",
}

# the Shop answers 'status'; everything but 'bought' is a refusal with these codes.
_SHOP_REFUSALS = ("unknown_item", "already_owned", "badge_required",
                  "requires_item", "not_enough_points", "reward_only")


class AccountError(Exception):
    def __init__(self, code, message=None, detail=None):
        self.code = code
        self.message = message or MESSAGES.get(code, MESSAGES["server_error"])
        self.detail = detail
        super().__init__(self.message)


def translate_error(exc):
    """Any exception -> ``AccountError`` (an unexpected one is a ``server_error``)."""
    if isinstance(exc, AccountError):
        return exc
    return AccountError("server_error", detail=repr(exc))


def shop_refusal(result):
    """A Shop answer that refused the purchase -> ``AccountError`` (else ``None``). The
    message names what is missing: the droplets still needed, or the item to buy first
    (Expert needs Advanced)."""
    status = (result or {}).get("status")
    if status == "bought":
        return None
    if status not in _SHOP_REFUSALS:
        return AccountError("server_error", detail=f"shop status {status!r}")
    message = MESSAGES[status]
    if status == "not_enough_points" and result.get("missing") is not None:
        n = int(result["missing"])
        message = f"You need {n} more droplet{'s' if n != 1 else ''} for this."
    elif status == "requires_item" and result.get("requires"):
        message = f"Buy {str(result['requires']).capitalize()} first."
    return AccountError(status, message)
