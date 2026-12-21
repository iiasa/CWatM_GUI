"""The built-in plugin *Mascot tips* (src/gui/plugins/mascot_tips): the tip rules, and the
events / menu with a fake api."""

import importlib.util
import os
import sys

from src.gui.plugin_api import api as api_module

FOLDER = os.path.join(os.path.dirname(__file__), os.pardir, "src", "gui", "plugins",
                      "mascot_tips")


def plugin_module():
    sys.modules.setdefault("cwatm_plugin", api_module)
    spec = importlib.util.spec_from_file_location("mascot_tips_under_test",
                                                  os.path.join(FOLDER, "main.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SETTINGS = """\
[OPTIONS]
includeWaterBodies = False   # no lakes
includeWaterDemand = True
includeIrrigation = True
includeRouting = True
modflow_coupling = False
[TIME-RELATED_CONSTANTS]
StepStart = 01/01/2010
SpinUp = 01/01/2010
StepEnd = 31/12/2011
[INITITIAL CONDITIONS]
load_initial = False
[OUTPUT]
OUT_Dir = $(FILE_PATHS:PathOut)
OUT_TSS_Daily = discharge
"""


def ids(tips):
    return [tip_id for tip_id, _text in tips]


def test_tips_for_a_typical_file():
    m = plugin_module()
    tips = m.tips_for(SETTINGS)
    assert ids(tips) == ["no_waterbodies", "cold_start", "no_watercycle"]
    assert "no lakes and reservoirs" in tips[0][1]


def test_tips_follow_the_switches():
    m = plugin_module()
    text = (SETTINGS.replace("includeWaterBodies = False", "includeWaterBodies = True")
            .replace("includeIrrigation = True", "includeIrrigation = False")
            .replace("SpinUp = 01/01/2010", "SpinUp = 01/01/2011")
            .replace("StepEnd = 31/12/2011", "StepEnd = 31/12/2030")
            .replace("OUT_TSS_Daily = discharge", "OUT_TSS_Daily = None\n"
                     "OUT_TSS_AreaSum_Daily = WaterCycle")
            .replace("modflow_coupling = False", "modflow_coupling = True"))
    assert ids(m.tips_for(text)) == ["no_irrigation", "long_run", "no_discharge", "modflow"]


def test_gui_warnings_come_first_and_state_dates_win():
    m = plugin_module()
    state = {"warnings": ["PathOut does not exists! You can use Tools/Create PathOut Folder."],
             "StepStart": "01/01/2010", "SpinUp": "01/01/2011", "StepEnd": "31/12/2011"}
    tips = ids(m.tips_for(SETTINGS, state))
    assert tips[0] == "pathout" and "cold_start" not in tips


class FakeApi:
    def __init__(self, text, file="C:/x/settings.ini"):
        self.text, self.file = text, file
        self.tips, self.handlers, self.items = [], {}, {}

    def add_menu_item(self, item_id, text, on_click=None, tooltip=None):
        self.items[item_id] = on_click

    def on(self, event, handler):
        self.handlers[event] = handler

    def get_state(self):
        return {"settings_file": self.file, "warnings": []}

    def get_settings(self, section=None):
        return self.text

    def show_tip(self, text):
        self.tips.append(text)


def test_one_new_tip_per_load_and_the_menu_cycles():
    m = plugin_module()
    api = FakeApi(SETTINGS)
    m.start(api)
    api.handlers["settings_loaded"]({"path": api.file})
    api.handlers["settings_saved"]({"path": api.file})
    assert "no lakes and reservoirs" in api.tips[0] and "Cold start" in api.tips[1]
    api.items["next"](api)
    api.items["next"](api)
    assert api.tips[-2].endswith("(1/3)") and api.tips[-1].endswith("(2/3)")
    api.handlers["run_finished"]({"success": False, "pathout": ""})
    assert "error message" in api.tips[-1]
    api.handlers["run_finished"]({"success": True, "pathout": ""})
    assert "Add output Watercycle" in api.tips[-1]


def test_the_bubble_says_a_clean_animal_name():
    from src.gui.widgets.mascot_bubble import display_name
    assert display_name("Octopus (Carla)") == "Octopus"
    assert display_name("Mallard duck 64x64") == "Mallard duck"
    assert display_name("nile_crocodile_64x64") == "Nile crocodile"
    assert display_name("Salmon6 (Jessi)") == "Salmon"
    assert display_name("Trout") == "Trout"
