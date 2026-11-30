"""Who is calling? - checks a user's Accelerator access token with ``/user/me``.

The service never trusts an identity sent in a request body: the ``uid`` always comes
from here. Read-only towards Accelerator. Standard library only, so the service's
Docker image needs no packages. Only ``uid`` and the display name are kept (in memory,
for a few minutes); the email address is never stored.
"""

import hashlib
import json
import time
import urllib.error
import urllib.request

import config

CACHE_SECONDS = 300
_CACHE_MAX = 2000
_TIMEOUT_SECONDS = 10

_cache = {}          # sha256(token) -> (expires_at, identity)


class IdentityError(Exception):
    """``code``: ``unauthorized`` (token refused) or ``unavailable`` (Accelerator unreachable).
    ``reason`` says why, without any token: no_token | accelerator_<http status> <its text> |
    bad_uid | unreachable:<error class> (shown to the caller, so keep it harmless)."""

    def __init__(self, code, reason=""):
        super().__init__(code)
        self.code = code
        self.reason = reason


def verify(token, now=time.monotonic):
    """``{"uid": int, "name": str}`` for a valid access token, else ``IdentityError``."""
    if not token or not isinstance(token, str):
        raise IdentityError("unauthorized", "no_token")
    key = hashlib.sha256(token.encode()).hexdigest()
    hit = _cache.get(key)
    if hit and hit[0] > now():
        return hit[1]

    # an explicit User-Agent: Python's default one is refused by some web firewalls
    req = urllib.request.Request(f"{config.ATERM_BASE}/user/me/",
                                 headers={"x-authorization": token,
                                          "User-Agent": "CWatM-points-service/1",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT_SECONDS) as res:
            data = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:                                    # Accelerator's own explanation (no token in it)
            detail = exc.read(160).decode("utf-8", "replace").replace("\n", " ")
        except Exception:
            detail = ""
        raise IdentityError("unauthorized" if exc.code in (401, 403) else "unavailable",
                            f"accelerator_{exc.code} {detail}".strip()) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise IdentityError("unavailable", f"unreachable:{type(exc).__name__}") from exc

    uid = data.get("uid") if isinstance(data, dict) else None
    if isinstance(uid, bool) or not isinstance(uid, int) or uid <= 0:
        raise IdentityError("unauthorized", "bad_uid")
    identity = {"uid": uid, "name": str(data.get("full_name") or "")}

    if len(_cache) >= _CACHE_MAX:
        _cache.clear()
    _cache[key] = (now() + CACHE_SECONDS, identity)
    return identity
