"""
Installs a plugin from a ``.zip`` into the per-user plugin folder and uninstalls it -
**standard library only, no Qt** (plan_plugins.md, steps 7 / section 5).

``inspect_zip`` reads and checks a package **without unpacking anything**:

- the ``plugin.json`` sits at the top of the zip or in its one top folder;
- the manifest passes ``protocol.check_manifest`` (plugin API, ``min_gui``) and names an
  entry file that is in the zip;
- every entry is a plain file or folder below the plugin folder: no absolute path, drive,
  ``..``, symbolic link or device name ("zip slip");
- limits on the number of files, the unpacked size and the compression ratio (a "zip
  bomb");
- a plugin with the id of a **built-in** plugin is refused (the built-in one would always
  win).

``install`` unpacks into ``<id>.installing`` next to the target, file by file, each path
checked again, and only then swaps it in: an update renames the old folder to ``<id>.old``
first and puts it back if the swap fails, so a failed install never leaves half a plugin.
``uninstall`` deletes only a folder directly inside the user's plugin folder.
"""

import json
import os
import shutil
import stat
import zipfile

from . import protocol

MANIFEST = "plugin.json"
MAX_FILES = 5000
MAX_TOTAL = 200 * 1024 * 1024          # unpacked bytes
MAX_RATIO = 200                        # unpacked / packed, for a member above 1 MB
MAX_MANIFEST = 64 * 1024
_WINDOWS_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                    *(f"lpt{i}" for i in range(1, 10))}


class InstallError(Exception):
    """A package that cannot be installed; the message says why, for the user."""


class Package:
    """A checked zip: its manifest, the members to unpack and where they go."""

    def __init__(self, path, manifest, members, prefix, unpacked):
        self.path = path
        self.manifest = manifest
        self.members = members        # [(ZipInfo, relative target path or "" for a folder)]
        self.prefix = prefix          # "" or "<top folder>/"
        self.unpacked = unpacked      # bytes

    @property
    def plugin_id(self):
        return self.manifest["id"]


def _parts(name):
    """The path parts of a zip entry, or InstallError when it could leave the folder."""
    if "\x00" in name:
        raise InstallError(f"a file name in the zip is not valid: {name!r}")
    clean = name.replace("\\", "/")
    if clean.startswith("/") or (len(clean) > 1 and clean[1] == ":"):
        raise InstallError(f"the zip holds an absolute path: {name}")
    parts = [p for p in clean.split("/") if p not in ("", ".")]
    for p in parts:
        if p == ".." or ":" in p:
            raise InstallError(f"the zip holds a path outside its folder: {name}")
        if p.split(".")[0].lower() in _WINDOWS_DEVICES:
            raise InstallError(f"the zip holds a reserved file name: {name}")
        if p != p.rstrip(" ."):
            raise InstallError(f"the zip holds a file name ending in a dot or space: {name}")
    return parts


def _is_link(info):
    mode = info.external_attr >> 16
    return stat.S_ISLNK(mode) if mode else False


def inspect_zip(path, gui_version=None, builtin_ids=()):
    """The checked ``Package`` in the zip at `path`, else InstallError."""
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise InstallError(f"not a readable zip file ({exc})") from None
    with archive:
        infos = archive.infolist()
        if not infos:
            raise InstallError("the zip is empty")
        if len(infos) > MAX_FILES:
            raise InstallError(f"the zip holds more than {MAX_FILES} files")
        entries, total = [], 0
        for info in infos:
            parts = _parts(info.filename)
            if not parts:
                continue
            if _is_link(info):
                raise InstallError(f"the zip holds a link: {info.filename}")
            if not info.is_dir():
                total += info.file_size
                if info.file_size > 1024 * 1024 and \
                        info.file_size > MAX_RATIO * max(info.compress_size, 1):
                    raise InstallError(f"a file in the zip unpacks to an unusual size: "
                                       f"{info.filename}")
            entries.append((info, parts))
        if total > MAX_TOTAL:
            raise InstallError(f"the plugin unpacks to more than "
                               f"{MAX_TOTAL // (1024 * 1024)} MB")

        # plugin.json at the top, or in the one top folder
        tops = {parts[0] for _info, parts in entries}
        if any(len(parts) == 1 and parts[0] == MANIFEST and not info.is_dir()
               for info, parts in entries):
            prefix = []
        elif len(tops) == 1 and any(parts == [next(iter(tops)), MANIFEST]
                                    for _i, parts in entries):
            prefix = [next(iter(tops))]
        else:
            raise InstallError(f"no {MANIFEST} at the top of the zip or in its one folder")

        manifest_info = next(info for info, parts in entries
                             if parts == prefix + [MANIFEST])
        if manifest_info.file_size > MAX_MANIFEST:
            raise InstallError(f"{MANIFEST} is too large")
        try:
            data = json.loads(archive.read(manifest_info).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise InstallError(f"{MANIFEST} cannot be read: {exc}") from None
        try:
            manifest = protocol.check_manifest(data, gui_version)
        except protocol.ProtocolError as exc:
            raise InstallError(exc.message) from None
        if manifest["id"] in set(builtin_ids):
            raise InstallError(f"a plugin that comes with the GUI already has the id "
                               f"{manifest['id']!r}")

        members = []
        for info, parts in entries:
            if parts[:len(prefix)] != prefix:
                raise InstallError(f"the zip holds a file outside the plugin folder: "
                                   f"{info.filename}")
            rel = parts[len(prefix):]
            if rel:
                members.append((info, "/".join(rel)))
        if not any(rel == manifest["entry"] and not info.is_dir() for info, rel in members):
            raise InstallError(f"the entry file {manifest['entry']} is not in the zip")
        return Package(path, manifest, members, "/".join(prefix), total)


def installed_version(dest_root, plugin_id):
    """The version of the plugin already installed with this id, else None."""
    path = os.path.join(dest_root, plugin_id, MANIFEST)
    try:
        with open(path, encoding="utf-8") as f:
            version = json.load(f).get("version")
        return version if isinstance(version, str) else ""
    except (OSError, ValueError, AttributeError):
        return None


def _inside(root, path):
    root, path = os.path.realpath(root), os.path.realpath(path)
    return os.path.commonpath([root, path]) == root and path != root


def install(package, dest_root):
    """Unpack `package` to ``dest_root/<id>``, replacing an older install. Returns the
    plugin folder. InstallError (nothing changed) when it fails."""
    target = os.path.join(dest_root, package.plugin_id)
    staging = target + ".installing"
    backup = target + ".old"
    os.makedirs(dest_root, exist_ok=True)
    for leftover in (staging, backup):
        if os.path.exists(leftover):
            shutil.rmtree(leftover, ignore_errors=True)
    try:
        os.makedirs(staging)
        with zipfile.ZipFile(package.path) as archive:
            written = 0
            for info, rel in package.members:
                out = os.path.join(staging, *rel.split("/"))
                if not _inside(staging, out):
                    raise InstallError(f"the zip holds a path outside its folder: {rel}")
                if info.is_dir():
                    os.makedirs(out, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with archive.open(info) as src, open(out, "xb") as dst:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_TOTAL:
                            raise InstallError("the plugin unpacks to more than it says")
                        dst.write(chunk)
    except InstallError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise InstallError(f"the plugin could not be unpacked: {exc}") from None

    had_old = os.path.exists(target)
    try:
        if had_old:
            os.replace(target, backup)
        os.replace(staging, target)
    except OSError as exc:
        if had_old and os.path.exists(backup) and not os.path.exists(target):
            os.replace(backup, target)
        shutil.rmtree(staging, ignore_errors=True)
        raise InstallError(f"the plugin folder could not be replaced ({exc}) - close "
                           "the GUI and try again") from None
    if had_old:
        shutil.rmtree(backup, ignore_errors=True)
    return target


def uninstall(folder, dest_root):
    """Delete an installed plugin's folder - only one directly inside `dest_root`."""
    root = os.path.realpath(dest_root)
    path = os.path.realpath(folder)
    if os.path.dirname(path) != root or not os.path.isdir(path):
        raise InstallError("only a plugin you installed yourself can be uninstalled")
    try:
        shutil.rmtree(path)
    except OSError as exc:
        raise InstallError(f"the plugin folder could not be deleted ({exc}) - close the "
                           "GUI and delete it by hand") from None
