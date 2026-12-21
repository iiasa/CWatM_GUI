"""Mascot tips - the GUI's animal gives short context tips.

When a settings file is loaded or saved, and when a run finishes, the plugin looks at the
settings (``get_settings`` / ``get_state``), works out which tips fit with fixed rules
(``tips_for`` - pure, no ``api``, tested on its own) and shows **one** of them in the
mascot's speech bubble (``api.show_tip``: a random one of the GUI's animals).
A tip is shown once per file and session, so loading a file twice does not repeat it.

Plugins ▸ Mascot tips:
- *Give me a tip* - the next tip for the current file (round and round);
- *Show all tips for this file* - every tip that fits, in one window.

Nothing is sent anywhere and nothing is changed: permission ``read_settings`` only.
"""

import datetime

from cwatm_plugin import PluginError

TRUE = ("true", "1", "yes", "on")
FALSE = ("false", "0", "no", "off")

_shown = {}        # settings file -> ids of the tips already shown this session
_cursor = {}       # settings file -> position of "Give me a tip"


def start(api):
    api.add_menu_item("next", "Give me a tip", on_click=next_tip,
                      tooltip="Your animal's next tip about the settings file")
    api.add_menu_item("all", "Show all tips for this file", on_click=all_tips)
    api.on("settings_loaded", lambda data: auto_tip(api))
    api.on("settings_saved", lambda data: auto_tip(api))
    api.on("run_finished", lambda data: run_tip(api, data))


def stop():
    pass


# --------------------------------------------------------------------------- the actions

def current(api):
    """``(file, tips)`` for the settings open in the GUI; tips empty without a file."""
    try:
        state = api.get_state()
        text = api.get_settings()
    except PluginError:
        return "", []
    file = state.get("settings_file") or ""
    return file, (tips_for(text, state) if file else [])


def auto_tip(api):
    """One tip not shown yet for this file - after a load or a save."""
    file, tips = current(api)
    seen = _shown.setdefault(file, set())
    for tip_id, text in tips:
        if tip_id not in seen:
            seen.add(tip_id)
            api.show_tip(text)
            return


def run_tip(api, data):
    if data.get("success"):
        file, tips = current(api)
        if any(tip_id == "no_watercycle" for tip_id, _ in tips):
            api.show_tip("Run done! Add the WaterCycle output (Tools ▸ Add output Watercycle) "
                         "next time and Analyse ▸ Watercycle shows where the water went.")
        else:
            api.show_tip("Run done! Analyse ▸ Output Explorer opens every result with the "
                         "right viewer - a double-click is enough.")
    else:
        api.show_tip("The run stopped with an error. RUN CWATM ▸ Run CWatM + error message "
                     "runs it again and shows the code line where it broke; Check settingsfile "
                     "(F4) finds missing files.")


def next_tip(api):
    file, tips = current(api)
    if not file:
        api.show_tip("Load a settings file first (File ▸ Load .ini) - then I can tell you "
                     "something about it.")
        return
    if not tips:
        api.show_tip("I have nothing to add - this settings file looks fine to me.")
        return
    k = _cursor.get(file, 0) % len(tips)
    _cursor[file] = k + 1
    _shown.setdefault(file, set()).add(tips[k][0])
    api.show_tip(tips[k][1] + (f"   ({k + 1}/{len(tips)})" if len(tips) > 1 else ""))


def all_tips(api):
    file, tips = current(api)
    if not file:
        api.show_message("Load a settings file first.", title="Mascot tips")
        return
    if not tips:
        api.show_message("No tips - this settings file looks fine.", title="Mascot tips")
        return
    api.show_text("all tips", "## Tips for this settings file\n\n"
                  + "\n".join(f"- {text}" for _id, text in tips), markdown=True)


# --------------------------------------------------------------------------- pure

def parse_settings(text):
    """``{section: {key: value}}`` with keys lower-cased; the last occurrence wins, as in
    CWatM. Comments (``#`` and ``;`` lines, inline ``#``) are dropped."""
    sections, current_section = {}, ""
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            current_section = line[1:-1].strip().upper()
            sections.setdefault(current_section, {})
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        sections.setdefault(current_section, {})[key.strip().lower()] = \
            value.split("#", 1)[0].strip()
    return sections


def _date(text):
    try:
        return datetime.datetime.strptime(text.strip(), "%d/%m/%Y").date()
    except (ValueError, AttributeError):
        return None


def tips_for(text, state=None):
    """``[(id, tip)]`` that fit the settings, most important first."""
    state = state or {}
    s = parse_settings(text)
    options = s.get("OPTIONS", {})
    flat = {}
    for values in s.values():
        flat.update(values)

    def off(name):
        return options.get(name.lower(), "").lower() in FALSE

    def on(name):
        return options.get(name.lower(), "").lower() in TRUE

    tips = []
    for warning in state.get("warnings") or []:          # the GUI's own red warnings first
        if "PathOut" in warning:
            tips.append(("pathout", "PathOut does not exist yet - Tools ▸ Create PathOut "
                         "Folder makes it, otherwise the run has nowhere to write."))
        elif "Gauge" in warning:
            tips.append(("gauge", "The gauge is outside the basin - Tools ▸ Set max Gauge "
                         "moves it to the outlet."))
    if off("includeRouting"):
        tips.append(("no_routing", "Routing is switched off (includeRouting = False): "
                     "no water flows down the rivers, so there is no discharge at the gauges."))
    if off("includeWaterBodies"):
        tips.append(("no_waterbodies", "This run has no lakes and reservoirs switched on "
                     "(includeWaterBodies = False) - no storage behind dams, no lake "
                     "evaporation, and the floods pass unchecked."))
    if off("includeWaterDemand"):
        tips.append(("no_demand", "Nobody uses water in this run (includeWaterDemand = False): "
                     "no irrigation, households or industry - the rivers are natural."))
    elif off("includeIrrigation"):
        tips.append(("no_irrigation", "Water demand is on, but irrigation is off "
                     "(includeIrrigation = False) - in dry regions that is usually the "
                     "largest water user."))

    start = _date(state.get("StepStart") or flat.get("stepstart", ""))
    spin = _date(state.get("SpinUp") or flat.get("spinup", ""))
    end = _date(state.get("StepEnd") or flat.get("stepend", ""))
    load = flat.get("load_initial", "").lower() in TRUE
    if start and spin and not load and spin <= start:
        tips.append(("cold_start", "Cold start: no spin-up and no initial conditions "
                     "(load_initial = False), so soils, groundwater and rivers start empty. "
                     "Set SpinUp a year or more after StepStart and only judge the results "
                     "after it."))
    if start and end and (end - start).days > 3650:
        years = round((end - start).days / 365.25)
        tips.append(("long_run", f"This run covers about {years} years. Try one year first - "
                     "a broken setting then costs minutes, not hours."))
    if load and flat.get("save_initial", "").lower() in TRUE:
        tips.append(("load_and_save", "Initial conditions are loaded and saved - check that "
                     "initSave does not overwrite the initLoad file you start from."))

    outputs = {k: v for sec, values in s.items() if sec != "OPTIONS"
               for k, v in values.items() if k.startswith("out_") and not k.endswith("_dir")
               and k not in ("out_suffix",)}
    written = ",".join(v for v in outputs.values() if v.lower() != "none").lower()
    if "discharge" not in written:
        tips.append(("no_discharge", "No discharge is written. Add 'OUT_TSS_Daily = "
                     "discharge' to [OUTPUT] (Tools ▸ Add output variables) to get the "
                     "discharge at the gauges."))
    if "watercycle" not in written and "waterbalance" not in written:
        tips.append(("no_watercycle", "Tools ▸ Add output Watercycle writes the basin's water "
                     "balance - Analyse ▸ Watercycle and Flow Diagram then show where the "
                     "water goes."))

    if on("modflow_coupling"):
        tips.append(("modflow", "MODFLOW is coupled (modflow_coupling = True): groundwater is "
                     "simulated in 3D, and a run takes clearly longer."))
    if on("includeGlaciers"):
        tips.append(("glaciers", "Glaciers are on (includeGlaciers = True) - glacier melt "
                     "shows in the Watercycle as its own input."))
    if off("calc_evaporation"):
        tips.append(("pet_given", "calc_evaporation = False: the potential evaporation is read "
                     "from files (ETMaps / E0Maps), not computed from temperature, wind and "
                     "radiation."))
    return tips
