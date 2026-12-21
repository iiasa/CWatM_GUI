"""The CWatM points service - runs as an Accelerator *interactive routine*.

A small HTTP API the desktop GUI calls with the user's Accelerator access token:

    GET  /health            -> {"ok": true}
    GET  /me                -> the caller's points, badges, next badge, badge ladder, profile
    POST /claim             -> {"settings_hash", "timesteps"} : "this run completed"
    POST /touch             -> "the GUI is in use": settles the point decay, restarts the clock
    GET  /export            -> everything stored for the caller      POST /delete {"confirm": true}
    POST /profile           -> any of {"show_on_leaderboard", "display_name", "country",
                               "share_locations"} (only the keys sent change)
    POST /location          -> {"lon", "lat"} one counted run, anonymous, needs consent
    GET  /run_locations     -> {"rows": [{lon, lat, runs}]}   (public, no login)
    GET  /leaderboard       -> {"rows": [...]} the users who opted in, ranked by points
    GET  /shop              -> {"items": [...]}      POST /buy {"item"}
    POST /reward            -> {"reward"} (given once)   POST /reward/reset {"reward"}
    POST /academy           -> {"level"} (+5 points once)  POST /academy/reset
    POST /feature           -> {"feature", "settings_hash", "timesteps"}   GET /feature_badges
    GET  /field_test        -> own best + record     GET /field_test/record (public)
    POST /field_test        -> {"score", "initials"}

The caller is identified **only** by the token (``identity.verify`` -> ``/user/me``);
anything identity-like in a request body is ignored. The rules are ``award_run`` and
``badges`` (ports of the old server functions); every point and badge becomes one
immutable file via ``event_store``. Nothing here dispatches jobs or uses the platform's
built-in service token.

Environment: ``LEDGER_DIR`` (the read-write folder, default ``/mnt/wdrv``), ``PORT``
(default 8000). The interactive routine is started with
``"interactive_socket": "0.0.0.0:8000"`` and ``"WDRV_ACCESS": "read-write"``.
"""

import datetime
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import award_run
import badges
import event_store
import game
import identity
import ledger_paths

MAX_BODY_BYTES = 16 * 1024


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def run_state(filenames, today):
    """(recorded setup fingerprints, runs recorded today) from one folder listing."""
    recorded, today_count = set(), 0
    for name in filenames:
        parsed = ledger_paths.parse_run_filename(name)
        if parsed:
            recorded.add(parsed[1])
            today_count += parsed[0] == today
    return recorded, today_count


LADDER = [{"code": c, "name": n, "points_required": r} for c, n, r in badges.RIVER_BADGES]
NAME_MAX = 40
LEADERBOARD_TTL_SECONDS = 60
PUBLIC_GET = {"/run_locations", "/field_test/record"}      # anonymous totals only


_VERSION_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(-draft\d{1,2})?$")


def _text(value):
    return "".join(ch for ch in value if ch.isprintable()).strip()[:NAME_MAX]


def clean_profile(body, current=None):
    """``current`` with the fields present in ``body`` replaced, or ``None`` when one is
    not acceptable. Opting in to the leaderboard needs a display name (what the others
    see); control characters are dropped; only the keys sent change."""
    out = {"show_on_leaderboard": False, "display_name": "", "country": "",
           "share_locations": False, "privacy_version": "", "agreed_at": ""}
    out.update({k: v for k, v in (current or {}).items() if k in out})
    for key in ("display_name", "country"):
        if key in body:
            if not isinstance(body[key], str):
                return None
            out[key] = _text(body[key])
    for key in ("show_on_leaderboard", "share_locations"):
        if key in body:
            if not isinstance(body[key], bool):
                return None
            out[key] = body[key]
    if "privacy_version" in body:                  # the notice the user agreed to
        version = body["privacy_version"]
        if not isinstance(version, str) or not _VERSION_RE.match(version):
            return None
        out["privacy_version"] = version
    if out["show_on_leaderboard"] and not out["display_name"]:
        return None
    return out


def _moment(now):
    return now() if callable(now) else now


def earned_of(store, uid):
    return points_of(store, uid)


def decayed_of(store, uid):
    return sum(int(e.get("points") or 0) for e in store.decay_events(uid))


def pending_decay(store, uid, moment):
    """The decay due now, not yet recorded: ``(points, new weeks, total weeks)``. A user who
    never logged in since the service knows them has no clock yet - nothing is due."""
    act = store.read_activity(uid)
    last = game.parse_time(act.get("last_active_at"))
    if last is None:
        return 0, 0, 0
    recorded = points_of(store, uid) - spent_of(store, uid) - decayed_of(store, uid)
    return game.decay_due(recorded, last, int(act.get("decay_weeks_applied") or 0), moment)


def balance_of(store, uid, moment):
    """What can be spent (and what ranks): earned - purchases - decay, the decay due now
    included."""
    return points_of(store, uid) - spent_of(store, uid) - decayed_of(store, uid) \
        - pending_decay(store, uid, moment)[0]


def settle_decay(store, uid, moment):
    """Record the decay due (one immutable event) and remember the weeks it covered."""
    points, new_weeks, total_weeks = pending_decay(store, uid, moment)
    if new_weeks > 0:
        if points > 0:
            before = points_of(store, uid) - spent_of(store, uid) - decayed_of(store, uid)
            store.write_decay(uid, moment.strftime("%Y%m%dT%H%M%S%f"), {
                "points": points, "weeks": total_weeks, "from_balance": before,
                "decayed_at": moment.isoformat()})
        act = store.read_activity(uid)
        store.write_activity(uid, {**act, "decay_weeks_applied": total_weeks})
    return {"points": points, "weeks": total_weeks}


def handle_touch(store, uid, now=_utc_now, body=None):
    """A login = the GUI is used: settle the decay due, restart the clock. A login also
    carries the privacy-notice version the user agreed to (kept in the profile as the
    proof of consent)."""
    moment = _moment(now)
    version = (body or {}).get("privacy_version")
    if version is not None:
        current = store.read_profile(uid)
        cleaned = clean_profile({"privacy_version": version}, current)
        if cleaned is not None and cleaned["privacy_version"] != current.get("privacy_version"):
            cleaned["agreed_at"] = moment.isoformat()
            store.write_profile(uid, cleaned)
    decay = settle_decay(store, uid, moment)
    store.write_activity(uid, {"last_active_at": moment.isoformat(), "decay_weeks_applied": 0})
    return {**status_of(store, uid, moment=moment), "status": "active",
            "decayed_points": decay["points"], "inactive_weeks": decay["weeks"]}


def points_of(store, uid):
    """Points ever earned: one per counted run + the Academy's points (never go down)."""
    return len(run_state(store.run_filenames(uid), "")[0]) \
        + game.ACADEMY_POINTS * len(store.academy_point_levels(uid))


def spent_of(store, uid):
    return sum(int(p.get("price_paid") or 0) for p in store.purchases(uid).values())


def purchases_list(store, uid):
    mine = store.purchases(uid)
    return [{"code": it["code"], "kind": it["kind"], "name": it["name"],
             "price_paid": int(mine[it["code"]].get("price_paid") or 0),
             "granted": bool(mine[it["code"]].get("granted"))}
            for it in (game.item(i[0]) for i in game.ITEMS) if it["code"] in mine]


def status_of(store, uid, points=None, moment=None):
    """What the GUI shows: points (= recorded runs), badges held, the next badge, the
    whole badge ladder and the caller's profile."""
    if points is None:
        points = points_of(store, uid)
    counted_runs = len(run_state(store.run_filenames(uid), "")[0])
    held = store.badge_codes(uid)
    held_badges = [b for b in LADDER if b["code"] in held]
    profile = store.read_profile(uid)
    moment = moment or _utc_now()
    events = store.decay_events(uid)
    last = events[-1] if events else {}
    # counted_runs: the GUI's lost-points recovery compares against it - earned_points
    # minus 5 per *completed* Academy level is wrong, a level pays only once, ever
    return {"earned_points": points, "counted_runs": counted_runs,
            "balance": balance_of(store, uid, moment),
            "last_decay": {"points": int(last.get("points") or 0),
                           "weeks": int(last.get("weeks") or 0),
                           "decayed_at": last.get("decayed_at")} if last else None,
            "badges": held_badges, "next_badge": badges.next_badge(points),
            "ladder": LADDER, "purchases": purchases_list(store, uid),
            "profile": {"show_on_leaderboard": bool(profile.get("show_on_leaderboard")),
                        "display_name": profile.get("display_name") or "",
                        "country": profile.get("country") or "",
                        "share_locations": bool(profile.get("share_locations")),
                        "privacy_version": profile.get("privacy_version") or "",
                        "academy_completed": store.academy_levels(uid)}}


def leaderboard_entries(store):
    """(earned points, display name, top badge code, uid, country) of every user who opted
    in, best first - ranked by the points ever earned, so spending in the Shop or a
    quiet spell never costs rank; ties are ordered by display name."""
    entries = []
    for uid in store.user_ids():
        profile = store.read_profile(uid)
        if not profile.get("show_on_leaderboard") or not profile.get("display_name"):
            continue
        earned = points_of(store, uid)
        top = (badges.earned_badges(earned) or [None])[-1]
        entries.append((earned, profile["display_name"], top, uid,
                        profile.get("country") or ""))
    entries.sort(key=lambda e: (-e[0], e[1].lower()))
    return entries


def leaderboard_rows(entries, caller_uid, limit=100):
    """The rows the GUI shows. No ids leave the service - only ``is_me`` marks the
    caller's own row."""
    names = {b["code"]: b["name"] for b in LADDER}
    return [{"rank": i, "username": name, "country": country, "total_points": points,
             "top_badge": names.get(top), "top_badge_code": top, "is_me": uid == caller_uid}
            for i, (points, name, top, uid, country) in enumerate(entries[:limit], 1)]


def export_of(store, uid, now=_utc_now):
    """Everything stored for the caller, as one JSON document."""
    moment = _moment(now)

    def runs(names):
        return [{"date": p[0], "fingerprint": p[1]}
                for p in map(ledger_paths.parse_run_filename, names) if p]
    st = status_of(store, uid, moment=moment)
    return {"exported_at": moment.isoformat(), "account_id": uid,
            "points": {"earned": st["earned_points"], "balance": st["balance"],
                       "spent": spent_of(store, uid), "decayed": decayed_of(store, uid)},
            "profile": store.read_profile(uid),
            "runs": runs(store.run_filenames(uid)),
            "badges": store.read_all(uid, "badges"),
            "purchases": store.purchases(uid),
            "academy": {"completed": store.academy_levels(uid),
                        "points_levels": sorted(store.academy_point_levels(uid))},
            "feature_runs": {f: runs(store.feature_filenames(uid, f)) for f in game.FEATURES},
            "field_test": store.read_field_test(uid),
            "activity": store.read_activity(uid),
            "decay": store.decay_events(uid)}


def handle_delete(store, uid, body):
    """Reset the caller's CWatM history: delete everything stored for them - only on an
    explicit ``confirm: true``. (The Accelerator account itself is not ours to delete.)"""
    if body.get("confirm") is not True:
        return 400, {"error": "confirm_required"}
    return {"status": "deleted" if store.delete_user(uid) else "nothing_stored"}


def handle_claim(store, uid, claim, now=_utc_now):
    """Decide and record one claim; returns the answer for the GUI."""
    moment = now()
    today = moment.strftime("%Y-%m-%d")
    recorded, today_count = run_state(store.run_filenames(uid), today)
    result = award_run.decide(claim, recorded, today_count)
    points = points_of(store, uid)
    if result["status"] == "awarded":
        # minimal data: the file name (day + fingerprint) is the record
        if store.write_run(uid, claim["settings_hash"], today, {"points": result["points_awarded"]}):
            points += 1
            result["new_badges"] = []
            for badge in badges.new_badges(points, store.badge_codes(uid)):
                if store.write_badge(uid, badge, moment.isoformat()):
                    result["new_badges"].append(badge)
        else:                                   # lost a race with an identical claim
            result = {"status": "same_settings"}
    result["total_points"] = points
    return result


def _new_badges(store, uid, points, moment):
    given = []
    for badge in badges.new_badges(points, store.badge_codes(uid)):
        if store.write_badge(uid, badge, moment.isoformat()):
            given.append(badge)
    return given


def handle_buy(store, uid, code, now=_utc_now):
    settle_decay(store, uid, _moment(now))            # the decay is recorded before charging
    status = status_of(store, uid, moment=_moment(now))
    owned = set(store.purchases(uid))
    result = game.decide_buy(code, owned, {b["code"] for b in status["badges"]},
                             status["balance"])
    if result["status"] == "bought":
        store.write_purchase(uid, code, result["price"], False, now().isoformat())
    return {**status_of(store, uid, moment=_moment(now)), **result}


def handle_reward(store, uid, reward, now=_utc_now, reset=False):
    """Give (or, for testing, take back) the free items of a reward. Only items given
    for free are ever taken back - never one that was bought."""
    codes = game.items_of_reward(reward) if isinstance(reward, str) else []
    if not codes:
        return {**status_of(store, uid, moment=_moment(now)), "status": "unknown_reward",
                "reward": reward}
    changed = []
    for code in codes:
        if reset:
            mine = store.purchases(uid).get(code)
            if mine is not None and mine.get("granted") and not mine.get("price_paid") \
                    and store.remove_purchase(uid, code):
                changed.append(code)
        elif store.write_purchase(uid, code, 0, True, now().isoformat()):
            changed.append(code)
    done, idle = ("reset", "not_owned") if reset else ("granted", "already_owned")
    return {**status_of(store, uid, moment=_moment(now)), "status": done if changed else idle,
            "reward": reward, "items": changed}


def handle_academy(store, uid, level, now=_utc_now):
    if not game.valid_level(level):
        return {"status": "invalid_level"}
    moment = now()
    store.mark_academy_level(uid, level)
    result = {"status": "already_done", "level": level, "points_awarded": 0,
              "new_badges": []}
    if store.write_academy_points(uid, level, game.ACADEMY_POINTS):
        result.update(status="awarded", points_awarded=game.ACADEMY_POINTS)
        result["new_badges"] = _new_badges(store, uid, points_of(store, uid), moment)
    st = status_of(store, uid, moment=moment)
    return {**result, "earned_points": st["earned_points"], "balance": st["balance"],
            "total_points": st["earned_points"],
            "academy_completed": store.academy_levels(uid)}


def handle_feature_run(store, uid, body, now=_utc_now):
    """A run with a model feature on: counted under the same rules as a point for a run,
    once per setup *per feature*; the tier follows the number of counted runs."""
    feature = body.get("feature")
    if feature not in game.FEATURES:
        return {"status": "unknown_feature", "feature": feature}
    today = now().strftime("%Y-%m-%d")
    recorded, today_count = run_state(store.feature_filenames(uid, feature), today)
    claim = clean_claim(body)
    result = award_run.decide(claim, recorded, today_count)
    runs = len(recorded)
    out = {"status": result["status"], "feature": feature, "runs": runs,
           "tier": game.feature_tier(runs), "new_tier": False}
    if result["status"] == "awarded" and store.write_feature_run(
            uid, feature, claim["settings_hash"], today):
        runs += 1
        out.update(runs=runs, tier=game.feature_tier(runs),
                   new_tier=game.feature_tier(runs) != game.feature_tier(runs - 1))
    elif result["status"] == "awarded":
        out["status"] = "same_settings"
    return out


def handle_location(store, uid, body, quota, today):
    """One counted run at a place. Needs the caller's consent (their profile); stored only
    as +1 on a ~50 km cell - no user, no date. ``quota`` (in memory, never saved) limits
    how many a user can send a day, without remembering where."""
    cell = game.location_cell(body.get("lon"), body.get("lat"))
    if cell is None:
        return {"status": "invalid_location"}
    if not store.read_profile(uid).get("share_locations"):
        return {"status": "no_consent"}
    for key in [k for k in quota if k[1] != today]:
        del quota[key]
    if quota.get((uid, today), 0) >= game.LOCATIONS_PER_DAY:
        return {"status": "daily_limit"}
    quota[(uid, today)] = quota.get((uid, today), 0) + 1
    store.add_run_location(*cell)
    return {"status": "recorded"}


def run_location_rows(store):
    rows = []
    for key, runs in store.run_location_counts().items():
        try:
            lon, lat = (float(x) for x in key.split(","))
        except ValueError:
            continue
        rows.append({"lon": lon, "lat": lat, "runs": int(runs)})
    return sorted(rows, key=lambda r: (r["lat"], r["lon"]))


def feature_badges(store, uid):
    return {f: {"runs": len(run_state(store.feature_filenames(uid, f), "")[0])}
            for f in game.FEATURES}


def field_test_scores(store, uid=None):
    record = store.read_field_test_record()
    out = {"record_score": int(record.get("score") or 0),
           "record_initials": record.get("initials")}
    if uid is not None:
        mine = store.read_field_test(uid)
        out.update(highscore=int(mine.get("highscore") or 0), initials=mine.get("initials"))
    return out


def handle_field_test_score(store, uid, body, now=_utc_now):
    """Keep the greater own best and the greater record of all users."""
    score = body.get("score")
    if not game.valid_score(score):
        return {"status": "invalid_score", **field_test_scores(store, uid)}
    initials = game.clean_initials(body.get("initials"))
    mine = store.read_field_test(uid)
    status = rstatus = "kept"
    if score > int(mine.get("highscore") or 0):
        store.write_field_test(uid, {"highscore": score,
                                     "initials": initials or mine.get("initials")})
        status = "new_highscore"
    record = store.read_field_test_record()
    if score > int(record.get("score") or 0):
        store.write_field_test_record({"score": score, "initials": initials,
                                       "set_at": now().isoformat()})
        rstatus = "new_record"
    return {"status": status, "record_status": rstatus, **field_test_scores(store, uid)}


def clean_claim(body):
    """The claim fields from a request body (types enforced; anything else dropped)."""
    timesteps = body.get("timesteps")
    return {"settings_hash": body.get("settings_hash")
            if isinstance(body.get("settings_hash"), str) else None,
            "timesteps": timesteps if isinstance(timesteps, int)
            and not isinstance(timesteps, bool) else None}


def make_server(store, host="0.0.0.0", port=8000, verify=identity.verify, now=_utc_now,
                clock=time.monotonic):
    lock = threading.Lock()
    location_quota = {}                      # (uid, day) -> runs sent; memory only
    board = {"at": None, "entries": []}      # the ranking, rebuilt at most once a minute

    def ranking(caller_uid):
        if board["at"] is None or clock() - board["at"] > LEADERBOARD_TTL_SECONDS:
            board["entries"] = leaderboard_entries(store)
            board["at"] = clock()
        return leaderboard_rows(board["entries"], caller_uid)

    def forget_ranking():
        board["at"] = None

    class Handler(BaseHTTPRequestHandler):
        server_version = "CWatMPoints/1"

        def log_message(self, fmt, *args):                  # no tokens, no bodies
            print(f"{self.command} {self.path.split('?')[0]} -> {args[1] if len(args) > 1 else ''}",
                  flush=True)

        def _send(self, code, payload):
            data = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _caller(self):
            token = self.headers.get("x-authorization")
            auth = self.headers.get("Authorization", "")
            if not token and auth.lower().startswith("bearer "):
                token = auth[7:].strip()
            try:
                return verify(token)
            except identity.IdentityError as exc:
                print(f"identity refused: {exc.code} ({exc.reason})", flush=True)
                if exc.code == "unauthorized":
                    self._send(401, {"error": "unauthorized", "reason": exc.reason})
                else:
                    self._send(503, {"error": "identity_unavailable", "reason": exc.reason})
                return None

        # every route: (handler(uid, body) -> payload); all need a valid token
        def _routes(self):
            def claim(uid, body):
                result = handle_claim(store, uid, clean_claim(body), now)
                if result["status"] == "awarded":
                    forget_ranking()
                return result

            def profile(uid, body):
                cleaned = clean_profile(body, store.read_profile(uid))
                if cleaned is None:
                    return 400, {"error": "bad_profile"}
                current = store.read_profile(uid)
                if cleaned["privacy_version"] != (current.get("privacy_version") or ""):
                    cleaned["agreed_at"] = now().isoformat()   # set here, never by the client
                else:
                    cleaned["agreed_at"] = current.get("agreed_at") or ""
                store.write_profile(uid, cleaned)
                forget_ranking()
                return status_of(store, uid, moment=now())["profile"]

            def academy(uid, body):
                result = handle_academy(store, uid, body.get("level"), now)
                if result["status"] == "awarded":
                    forget_ranking()
                return result

            def academy_reset(uid, body):
                store.reset_academy(uid)
                return {"status": "reset", "academy_completed": []}

            def delete(uid, body):
                result = handle_delete(store, uid, body)
                forget_ranking()
                return result

            def location(uid, body):
                return handle_location(store, uid, body, location_quota,
                                       now().strftime("%Y-%m-%d"))

            def field_test_score(uid, body):
                return handle_field_test_score(store, uid, body, now)

            get = {
                "/me": lambda uid, _b: {"uid": uid, **status_of(store, uid, moment=now())},
                "/leaderboard": lambda uid, _b: {"rows": ranking(uid)},
                "/shop": lambda uid, _b: {"items": game.items_for_sale()},
                "/feature_badges": lambda uid, _b: feature_badges(store, uid),
                "/field_test": lambda uid, _b: field_test_scores(store, uid),
                "/field_test/record": lambda uid, _b: field_test_scores(store),
                "/run_locations": lambda uid, _b: {"rows": run_location_rows(store)},
                "/export": lambda uid, _b: export_of(store, uid, now),
            }
            post = {
                "/claim": claim,
                "/profile": profile,
                "/location": location,
                "/touch": lambda uid, body: handle_touch(store, uid, now, body),
                "/delete": delete,
                "/buy": lambda uid, body: handle_buy(store, uid, body.get("item"), now),
                "/reward": lambda uid, body: handle_reward(store, uid, body.get("reward"), now),
                "/reward/reset": lambda uid, body: handle_reward(
                    store, uid, body.get("reward"), now, reset=True),
                "/academy": academy,
                "/academy/reset": academy_reset,
                "/feature": lambda uid, body: handle_feature_run(store, uid, body, now),
                "/field_test": field_test_score,
            }
            return get, post

        def _dispatch(self, table, body):
            path = self.path.split("?")[0]
            if path == "/health":
                return self._send(200, {"ok": True})
            handler = table.get(path)
            if handler is None:
                return self._send(404, {"error": "not_found"})
            if path in PUBLIC_GET:              # anonymous totals: no login, no identity
                with lock:
                    return self._send(200, handler(None, body))
            who = self._caller()
            if not who:
                return None
            with lock:
                result = handler(who["uid"], body)
            if isinstance(result, tuple):
                return self._send(*result)
            if path == "/me":
                result["name"] = who["name"]
            return self._send(200, result)

        def _guarded(self, fn):
            """An error inside a route must answer, not drop the connection: a dropped
            connection reaches the caller as the tunnel's 520, with no hint what broke."""
            try:
                return fn()
            except (BrokenPipeError, ConnectionResetError):
                return None
            except Exception as exc:  # noqa: BLE001 - reported, never crashes the thread
                import traceback
                print(f"ERROR {self.command} {self.path.split('?')[0]}: "
                      f"{type(exc).__name__}: {exc}", flush=True)
                traceback.print_exc()
                try:
                    return self._send(500, {"error": "internal", "reason": type(exc).__name__})
                except Exception:  # noqa: BLE001 - the client is gone
                    return None

        def do_GET(self):
            return self._guarded(lambda: self._dispatch(self._routes()[0], {}))

        def do_POST(self):
            return self._guarded(self._do_post)

        def _do_post(self):
            path = self.path.split("?")[0]
            if path not in self._routes()[1]:
                return self._send(404, {"error": "not_found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "bad_request"})
            if length > MAX_BODY_BYTES:
                return self._send(413, {"error": "too_large"})
            who_first = self._caller()          # no body is read for a refused token
            if not who_first:
                return None
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("not an object")
            except ValueError:
                return self._send(400, {"error": "bad_request"})
            with lock:
                result = self._routes()[1][path](who_first["uid"], body)
            if isinstance(result, tuple):
                return self._send(*result)
            return self._send(200, result)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def report_data_folder(root):
    """Say in the job log whether the data folder is the project's (saved by Accelerator
    when the app stops) or only the container's own disk (gone at the next start). The
    project folder ``ledger`` must EXIST in the project files: Accelerator mounts only an
    existing folder at <root>/ledger - without it every point is lost on a restart."""
    ledger = os.path.join(root, "ledger")
    try:
        entries = sorted(os.listdir(root))
    except OSError as exc:
        print(f"WARNING data folder {root} cannot be read: {exc}", flush=True)
        return
    mounted = os.path.ismount(ledger)
    print(f"data folder {root}: {entries or 'empty'}; {ledger} is "
          f"{'a mounted project folder' if mounted else 'NOT a mount'}", flush=True)
    if not mounted:
        print("WARNING: if 'ledger' does not exist in the project's Files, create it and "
              "dispatch again - otherwise the points are NOT saved and vanish when the "
              "app restarts.", flush=True)


def main():
    root = os.environ.get("LEDGER_DIR", "/mnt/wdrv")
    port = int(os.environ.get("PORT", "8000"))
    server = make_server(event_store.EventStore(root), "0.0.0.0", port)
    print(f"CWatM points service on :{port}, data in {root}", flush=True)
    report_data_folder(root)
    server.serve_forever()


if __name__ == "__main__":
    main()
