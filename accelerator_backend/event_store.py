"""The immutable event log: one tiny file per event under the service's read-write
folder (Accelerator saves that folder when the app stops).

Layout (see ``ledger_paths``): ``<root>/ledger/<uid>/runs/<date>-<settings_hash>.json`` and
``<root>/ledger/<uid>/badges/<code>.json``. A file is created once and never changed:
the filename (date + setup fingerprint) is the dedup key, so writing the same event twice is refused instead of
overwriting. The logic only ever reads **filenames**, never contents - a half-written
file (an abrupt stop) therefore cannot corrupt anything.
"""

import json
import os
import shutil

import ledger_paths


class EventStore:
    def __init__(self, root):
        self.root = root

    def _dir(self, relative):
        return os.path.join(self.root, *relative.split("/"))

    @staticmethod
    def _uid(uid):
        if isinstance(uid, bool) or not isinstance(uid, int) or uid <= 0:
            raise ValueError("uid must be a positive integer")
        return uid

    def _list(self, directory):
        try:
            return sorted(os.listdir(directory))
        except FileNotFoundError:
            return []

    def _create(self, directory, filename, content):
        """Create the file exclusively; False when it already exists."""
        os.makedirs(directory, exist_ok=True)
        try:
            with open(os.path.join(directory, filename), "x", encoding="utf-8") as fh:
                json.dump(content, fh, sort_keys=True)
        except FileExistsError:
            return False
        return True

    # ---- runs ----------------------------------------------------------------------
    def run_filenames(self, uid):
        return self._list(self._dir(ledger_paths.run_events_dir(self._uid(uid))))

    def write_run(self, uid, settings_hash, date, event):
        directory = self._dir(ledger_paths.run_events_dir(self._uid(uid)))
        return self._create(directory, ledger_paths.run_event_filename(settings_hash, date), event)

    # ---- badges --------------------------------------------------------------------
    def _badge_dir(self, uid):
        return self._dir(f"ledger/{self._uid(uid)}/badges")

    def badge_codes(self, uid):
        return {name[:-5] for name in self._list(self._badge_dir(uid)) if name.endswith(".json")}

    def write_badge(self, uid, badge, recorded_at):
        return self._create(self._badge_dir(uid), f"{badge['code']}.json",
                            {**badge, "recorded_at": recorded_at})

    # ---- profile (the one mutable file per user: leaderboard opt-in + display name) -----
    def _profile_path(self, uid):
        return os.path.join(self._dir(f"ledger/{self._uid(uid)}"), "profile.json")

    def read_profile(self, uid):
        try:
            with open(self._profile_path(uid), encoding="utf-8") as fh:
                data = json.load(fh)
        except (FileNotFoundError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def write_profile(self, uid, profile):
        """Replace the profile atomically (write a temp file, then rename over it)."""
        path = self._profile_path(uid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(profile, fh, sort_keys=True)
        os.replace(tmp, path)

    def user_ids(self):
        """Every user that has a folder in the ledger."""
        return sorted(int(n) for n in self._list(self._dir("ledger")) if n.isdigit())

    # ---- academy progress (mutable list) and its points (immutable, once per level) ------
    def _udir(self, uid, sub):
        return self._dir(f"ledger/{self._uid(uid)}/{sub}")

    def academy_levels(self, uid):
        return sorted(int(n[:-5]) for n in self._list(self._udir(uid, "academy"))
                      if n.endswith(".json") and n[:-5].isdigit())

    def mark_academy_level(self, uid, level):
        return self._create(self._udir(uid, "academy"), f"{int(level)}.json", {})

    def reset_academy(self, uid):
        """Forget the progress - never the points (``academy_points`` stays)."""
        for name in self._list(self._udir(uid, "academy")):
            os.remove(os.path.join(self._udir(uid, "academy"), name))

    def academy_point_levels(self, uid):
        return {int(n[:-5]) for n in self._list(self._udir(uid, "academy_points"))
                if n.endswith(".json") and n[:-5].isdigit()}

    def write_academy_points(self, uid, level, points):
        return self._create(self._udir(uid, "academy_points"), f"{int(level)}.json",
                            {"points": points})

    # ---- purchases (and rewards given for free) -------------------------------------------
    def purchases(self, uid):
        """``{code: {"price_paid", "granted"}}``; an unreadable file counts as free."""
        out = {}
        for name in self._list(self._udir(uid, "purchases")):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(self._udir(uid, "purchases"), name), encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                data = {}
            out[name[:-5]] = data if isinstance(data, dict) else {}
        return out

    def write_purchase(self, uid, code, price_paid, granted, recorded_at):
        return self._create(self._udir(uid, "purchases"), f"{code}.json",
                            {"price_paid": price_paid, "granted": granted,
                             "recorded_at": recorded_at})

    def remove_purchase(self, uid, code):
        try:
            os.remove(os.path.join(self._udir(uid, "purchases"), f"{code}.json"))
        except FileNotFoundError:
            return False
        return True

    # ---- feature runs: features/<feature>/<date>-<hash>.json ------------------------------
    def feature_filenames(self, uid, feature):
        return self._list(self._udir(uid, f"features/{feature}"))

    def write_feature_run(self, uid, feature, settings_hash, date):
        return self._create(self._udir(uid, f"features/{feature}"),
                            ledger_paths.run_event_filename(settings_hash, date), {})

    # ---- field test: own best (mutable) and the record of all users (one file) ------------
    def read_json(self, relative):
        try:
            with open(os.path.join(self._dir(relative)), encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def write_json(self, relative, data):
        path = self._dir(relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, sort_keys=True)
        os.replace(tmp, path)

    def read_field_test(self, uid):
        return self.read_json(f"ledger/{self._uid(uid)}/field_test.json")

    def write_field_test(self, uid, data):
        self.write_json(f"ledger/{self._uid(uid)}/field_test.json", data)

    def read_field_test_record(self):
        return self.read_json("ledger/field_test_record.json")

    def write_field_test_record(self, data):
        self.write_json("ledger/field_test_record.json", data)

    # ---- run locations: ONE aggregate file of counts per cell - no user, no date ----------
    def run_location_counts(self):
        counts = self.read_json("ledger/run_locations.json").get("cells")
        return counts if isinstance(counts, dict) else {}

    def add_run_location(self, lon, lat):
        counts = self.run_location_counts()
        key = f"{lon},{lat}"
        counts[key] = int(counts.get(key) or 0) + 1
        self.write_json("ledger/run_locations.json", {"cells": counts})

    # ---- activity (last login) and the decay events ---------------------------------------
    def read_activity(self, uid):
        return self.read_json(f"ledger/{self._uid(uid)}/activity.json")

    def write_activity(self, uid, data):
        self.write_json(f"ledger/{self._uid(uid)}/activity.json", data)

    def decay_events(self, uid):
        """Every recorded decay (oldest first): ``{"points", "weeks", ...}``."""
        out = []
        for name in self._list(self._udir(uid, "decay")):
            data = self.read_json(f"ledger/{uid}/decay/{name}") if name.endswith(".json") else {}
            if data:
                out.append(data)
        return out

    def write_decay(self, uid, stamp, event):
        return self._create(self._udir(uid, "decay"), f"{stamp}.json", event)

    # ---- export and deletion ----------------------------------------------------------------
    def read_all(self, uid, sub):
        """``{file name without .json: content}`` of one of the user's folders."""
        out = {}
        for name in self._list(self._udir(uid, sub)):
            if name.endswith(".json"):
                out[name[:-5]] = self.read_json(f"ledger/{uid}/{sub}/{name}")
        return out

    def delete_user(self, uid):
        """Remove everything stored for the user. The anonymous aggregates (run-location
        counts, the Field Test record) have no user in them and stay."""
        folder = self._dir(f"ledger/{self._uid(uid)}")
        existed = os.path.isdir(folder)
        shutil.rmtree(folder, ignore_errors=True)
        return existed
