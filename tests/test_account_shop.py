"""The Shop's GUI-side rules (src/gui/utils/account_shop.py) - pure, no network.

They must agree with the server (shop_buy in supabase/migrations/..._shop.sql):
spending lowers the balance, never the earned points or the badges; Expert needs
Advanced; nothing is bought twice. The GUI no longer sells the levels nor the free
Trout and Bottle.
"""

import pytest

from src.gui.utils import account_shop as S

ITEMS = [
    {"code": "advanced", "kind": "level", "name": "Advanced", "price": 20, "requires": None},
    {"code": "expert", "kind": "level", "name": "Expert", "price": 40, "requires": "advanced"},
    {"code": "fish", "kind": "animal", "name": "Fish", "price": 5, "requires": None},
    {"code": "otter", "kind": "animal", "name": "Otter", "price": 10, "requires": None},
    {"code": "beaver", "kind": "animal", "name": "Beaver", "price": 20, "requires": None},
    {"code": "sailboat", "kind": "animal", "name": "Sailboat", "price": 30, "requires": None},
    {"code": "octopus", "kind": "animal", "name": "Octopus", "price": 50, "requires": None},
]
BREG_THAMES = [{"code": "breg", "name": "Breg"}, {"code": "thames", "name": "Thames"}]


def status(earned, spent=0, purchases=(), badges=BREG_THAMES):
    return {"total_points": earned, "earned_points": earned, "balance": earned - spent,
            "purchases": [{"code": c} for c in purchases], "badges": list(badges)}


def by_code(code):
    return next(i for i in ITEMS if i["code"] == code)


def test_the_example_from_the_idea():
    # 20 points, Breg + Thames, buy something for 18 -> 2 left, badges unchanged
    st = status(20, spent=18, purchases=["beaver"])
    assert (S.balance(st), S.earned(st)) == (2, 20)
    assert S.has_shop_badge(st) and len(st["badges"]) == 2


def test_server_without_the_shop_falls_back_to_total_points():
    st = {"total_points": 12}
    assert (S.earned(st), S.balance(st), S.owned(st)) == (12, 12, set())


@pytest.mark.parametrize("code,st,state", [
    ("advanced", status(25), S.BUYABLE),
    ("advanced", status(19), S.UNAFFORDABLE),
    ("advanced", status(25, 20, ["advanced"]), S.OWNED),
    ("expert", status(100), S.LOCKED),                       # Advanced first
    ("expert", status(100, 20, ["advanced"]), S.BUYABLE),
    ("expert", status(50, 20, ["advanced"]), S.UNAFFORDABLE),  # balance 30 < 40
    ("expert", status(0, 0, ["advanced", "expert"]), S.OWNED),  # granted, free
])
def test_item_state(code, st, state):
    assert S.item_state(by_code(code), st) == state


def test_only_affordable_unowned_animals_are_for_sale():
    st = status(25, 5, ["fish"])                               # balance 20
    assert [i["code"] for i in S.animals_for_sale(ITEMS, st)] == ["otter", "beaver"]


def test_points_to_cheapest():
    assert S.points_to_cheapest(ITEMS, status(3)) == 2          # Fish costs 5
    assert S.points_to_cheapest(ITEMS, status(30)) == 0         # something affordable
    everything = [i["code"] for i in ITEMS]
    assert S.points_to_cheapest(ITEMS, status(200, 175, everything)) is None
    # the levels are free now - not for sale, so all animals owned = nothing left
    st = status(10, 10, ["fish", "otter", "beaver", "sailboat", "octopus"])
    assert S.points_to_cheapest(ITEMS, st) is None


FREE_ITEMS = [
    {"code": "trout", "kind": "animal", "name": "Trout", "price": 10, "requires": None},
    {"code": "bottle", "kind": "animal", "name": "Bottle", "price": 2, "requires": None},
    {"code": "otter", "kind": "animal", "name": "Otter", "price": 20, "requires": None},
]


def test_trout_and_bottle_are_free():
    assert S.FREE_ANIMALS == {"trout", "bottle"}
    assert S.is_free_animal("Trout") and S.is_free_animal("Bottle")
    assert S.is_free_animal("Fish") and S.is_free_animal("Sailboat")  # old emoji names
    assert not S.is_free_animal("Otter") and not S.is_free_animal("Mole")


def test_free_animals_are_not_for_sale():
    assert [i["code"] for i in S.animals_for_sale(FREE_ITEMS, status(100))] == ["otter"]
    assert S.points_to_cheapest(FREE_ITEMS, status(1)) == 19    # Otter, not the Bottle
    assert S.points_to_cheapest(FREE_ITEMS, status(30, 20, ["otter"])) is None


@pytest.mark.qt          # imports a Qt module
def test_animal_codes_cover_the_sparkline_animals():
    from src.gui.widgets.discharge_sparkline import (ANIMALS, USE_IMAGE_ANIMALS,
                                                     image_animals)
    assert USE_IMAGE_ANIMALS is True                     # images are the standard
    images = {name for name, _path in image_animals()}
    assert images, "no animal images in assets/ani"
    # every emoji animal is a Shop item (the mole a reward one); an image in assets/ani
    # may lack a Shop code (a new figure not for sale yet: never offered), but every
    # animal the Shop sells must have its image there
    assert {name for name, _emoji in ANIMALS} <= set(S.ANIMAL_CODES)
    assert set(S.ANIMAL_NAMES.values()) <= images
    # the item codes of migrations ..._shop_animals_v2.sql + ..._shop_salmon.sql
    assert set(S.ANIMAL_CODES.values()) == {
        "trout", "catfish", "clownfish", "otter", "beaver", "octopus", "bottle", "mole",
        "salmon"}
    assert S.ANIMAL_NAMES["salmon"] == "Salmon (Jessi)"
    # code -> the image name the GUI shows (not the old emoji name)
    assert S.ANIMAL_NAMES["trout"] == "Trout"
    assert S.ANIMAL_NAMES["octopus"] == "Octopus (Carla)"
    assert S.ANIMAL_NAMES[S.ANIMAL_CODES[S.MODFLOW_REWARD_ANIMAL]] == "Mole"


def test_the_migration_sells_these_animals():
    """The GUI's codes and the server's price list agree (prices from the request)."""
    import pathlib
    import re
    sql = (pathlib.Path(__file__).resolve().parents[1] / "supabase" / "migrations"
           / "20261007120000_shop_animals_v2.sql").read_text(encoding="utf-8")
    prices = {"trout": 10, "catfish": 30, "otter": 20, "clownfish": 30, "beaver": 30,
              "octopus": 20, "bottle": 2}
    for code, price in prices.items():
        # an insert row ('catfish', ..., 30, ...) or an update line naming the code
        # and 'price = N' (in either order)
        lines = [ln for ln in sql.splitlines()
                 if f"'{code}'" in ln and not ln.lstrip().startswith("--")]
        assert any(re.search(rf"\('{code}',.*\b{price}\b", ln)
                   or re.search(rf"price = {price}\b", ln) for ln in lines), code
    assert re.search(r"'mole'.*'modflow_first_run'", sql)
    assert S.MODFLOW_REWARD == "modflow_first_run"


def test_the_salmon_migration_sells_the_salmon_for_20():
    import pathlib
    import re
    sql = (pathlib.Path(__file__).resolve().parents[1] / "supabase" / "migrations"
           / "20261016120000_shop_salmon.sql").read_text(encoding="utf-8")
    assert re.search(r"\('salmon',\s*'animal',\s*'Salmon',\s*20,\s*null,\s*\d+,\s*null\)",
                     sql)
