"""The rest of the game rules - the Shop, the Academy, the feature badges, the Field
Test and the point decay - ported from the old server's functions (``supabase/migrations``:
``shop*``, ``academy_progress``, ``feature_runs_distinct``, ``field_test_*``,
``point_decay``). Pure logic, no I/O.
"""

import datetime
from decimal import Decimal

# ---- the Shop (final prices: shop_animals_v2 + shop_salmon) ---------------------------
SHOP_BADGE = "breg"                                   # needed before anything is sold
ITEMS = (                                             # (code, kind, name, price, requires, reward)
    ("advanced", "level", "Advanced", 20, None, None),
    ("expert", "level", "Expert", 40, "advanced", None),
    ("trout", "animal", "Trout", 10, None, None),
    ("catfish", "animal", "Catfish", 30, None, None),
    ("salmon", "animal", "Salmon", 20, None, None),
    ("otter", "animal", "Otter", 20, None, None),
    ("clownfish", "animal", "Clownfish", 30, None, None),
    ("beaver", "animal", "Beaver", 30, None, None),
    ("octopus", "animal", "Octopus", 20, None, None),
    ("bottle", "animal", "Bottle", 2, None, None),
    ("mole", "animal", "Mole", 0, None, "modflow_first_run"),    # given, never sold
)
_BY_CODE = {i[0]: i for i in ITEMS}


def item(code):
    row = _BY_CODE.get(code)
    return None if row is None else dict(zip(
        ("code", "kind", "name", "price", "requires", "reward"), row))


def items_for_sale():
    return [{k: v for k, v in item(i[0]).items() if k != "reward"} for i in ITEMS if i[5] is None]


def items_of_reward(reward):
    return [i[0] for i in ITEMS if i[5] == reward]


def decide_buy(code, owned, badge_codes, balance):
    """Answer of ``shop_buy``: ``{"status": ...}`` (+ ``item``/``price``/``missing``)."""
    it = item(code) if isinstance(code, str) else None
    if it is None:
        return {"status": "unknown_item", "item": code}
    out = {"item": code, "price": it["price"]}
    if it["reward"] is not None:
        return {**out, "status": "reward_only"}
    if code in owned:
        return {**out, "status": "already_owned"}
    if SHOP_BADGE not in badge_codes:
        return {**out, "status": "badge_required", "badge": SHOP_BADGE}
    if it["requires"] and it["requires"] not in owned:
        return {**out, "status": "requires_item", "requires": it["requires"]}
    if balance < it["price"]:
        return {**out, "status": "not_enough_points", "missing": it["price"] - balance}
    return {**out, "status": "bought"}


# ---- the Academy ---------------------------------------------------------------------
ACADEMY_LEVELS = 10
ACADEMY_POINTS = 5                                    # once per level, ever


def valid_level(level):
    return isinstance(level, int) and not isinstance(level, bool) \
        and 1 <= level <= ACADEMY_LEVELS


# ---- feature badges (MoleFlow / pySnowClim / Glacier OGGM) ---------------------------
FEATURES = ("modflow", "pysnowclim", "glacier")
TIER_SILVER, TIER_GOLD = 20, 50


def feature_tier(runs):
    if runs >= TIER_GOLD:
        return "gold"
    if runs >= TIER_SILVER:
        return "silver"
    return "bronze" if runs >= 1 else None


# ---- the Field Test ------------------------------------------------------------------
MAX_SCORE = 10_000_000                                # 1000 per basin: beyond is not a game


def clean_initials(value):
    """2-3 upper-case letters, else ``None``."""
    text = "".join(ch for ch in str(value or "").upper() if ch.isalpha())[:3]
    return text if len(text) >= 2 else None


def valid_score(score):
    return isinstance(score, int) and not isinstance(score, bool) and 0 <= score <= MAX_SCORE


# ---- run locations (anonymous: ~50 km cells, no user, no date) -----------------------
LOCATION_CELL_DEGREES = 0.5
LOCATIONS_PER_DAY = 20                                # per user; kept in memory only


def location_cell(lon, lat):
    """Centre of the 0.5-degree cell holding the point, or ``None`` when invalid."""
    for v in (lon, lat):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            return None
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return None
    step = LOCATION_CELL_DEGREES

    def centre(v, limit):
        return min(int(v // step) * step + step / 2, limit - step / 2)
    return centre(lon, 180), centre(lat, 90)


# ---- point decay (the old ``_decay_due``): points of the balance fade without a login -----
DECAY_FIRST_WEEK_PCT = 3          # after the first week without use
DECAY_WEEKLY_PCT = 5              # for every further week
DECAY_MIN_POINTS = 5              # the balance never decays below this
_WEEK_SECONDS = 7 * 24 * 3600


def decay_due(balance, last_active, weeks_applied, now):
    """``(points to take, new weeks, total weeks)`` for a balance that has not been used
    (logged in) since ``last_active``; ``weeks_applied`` weeks were settled already. Earned
    points and badges never decay - only the spendable balance."""
    total = int((now - last_active).total_seconds() // _WEEK_SECONDS)
    if total <= weeks_applied:
        return 0, 0, total
    if balance <= DECAY_MIN_POINTS:
        return 0, total - weeks_applied, total             # nothing to take
    first = 1 - Decimal(DECAY_FIRST_WEEK_PCT) / 100
    weekly = 1 - Decimal(DECAY_WEEKLY_PCT) / 100
    factor = first * weekly ** (total - 1) if weeks_applied == 0 \
        else weekly ** (total - weeks_applied)
    kept = max(DECAY_MIN_POINTS, int((balance * factor).to_integral_value(rounding="ROUND_HALF_UP")))
    return balance - kept, total - weeks_applied, total


def parse_time(text):
    """An ISO time stored by the service, or ``None``."""
    try:
        value = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return value if value.tzinfo else value.replace(tzinfo=datetime.timezone.utc)
