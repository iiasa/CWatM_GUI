"""
Pure text operations on a CWatM settings file - no Qt, standard library only.

Shared by the command layer (``components/gui_commands.py``: Claude control and plugins),
the Options window and - later - a plugin process. Every function works on the settings
**text** exactly as the editor holds it; nothing here reads or writes a file.
"""

import re

SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")


class SettingsTextError(ValueError):
    """A key/section that cannot be set as asked (message is for the caller)."""


def key_line(line):
    """(key, value) of a ``key = value`` line, else (None, None). Comments skipped."""
    stripped = line.strip()
    if not stripped or stripped[0] in "#;[" or "=" not in stripped:
        return None, None
    key, value = stripped.split("=", 1)
    return key.strip(), value.strip()


def find_key(lines, key, section=None):
    """Line indices of `key` (case-insensitive), only inside `section` if given."""
    hits, current = [], None
    want_key, want_sec = key.strip().lower(), (section or "").strip().lower()
    for i, line in enumerate(lines):
        match = SECTION_RE.match(line)
        if match:
            current = match.group(1).strip().lower()
            continue
        k, _v = key_line(line)
        if k is not None and k.lower() == want_key and (not want_sec or current == want_sec):
            hits.append(i)
    return hits


def section_range(lines, section):
    """(first, end) line indices of `section`'s body (end exclusive), or None."""
    want, start = section.strip().lower(), None
    for i, line in enumerate(lines):
        match = SECTION_RE.match(line)
        if not match:
            continue
        if start is not None:
            return start, i
        if match.group(1).strip().lower() == want:
            start = i + 1
    return (start, len(lines)) if start is not None else None


def section_of(lines, index):
    """Name of the [SECTION] that line `index` belongs to ('' before any)."""
    for i in range(index, -1, -1):
        match = SECTION_RE.match(lines[i])
        if match:
            return match.group(1).strip()
    return ""


def strip_comment(value):
    """The value without an inline ``# ...`` / ``; ...`` comment."""
    return re.split(r"\s[#;]", " " + value, maxsplit=1)[0].strip()


def rewrite_value(line, key, new_value):
    """``key = <new_value>`` with the line's own indentation **and whatever followed the
    value** kept - so ``includeGlaciers = False   # no OGGM data yet`` keeps its note."""
    indent = line[:len(line) - len(line.lstrip())]
    after = line.split("=", 1)[1] if "=" in line else ""
    match = re.match(r"^([^#;]*)(.*)$", after)      # value part, then any comment
    comment = match.group(2) if match else ""
    if comment and not comment[:1].isspace():
        comment = "   " + comment
    return f"{indent}{key} = {new_value}{comment}"


def set_key_in_text(text, key, value, section=None):
    """`text` with `key` set to `value` - the changed text and the 1-based line.

    An existing key keeps its indentation and inline comment; a missing key is appended
    to the end of `section` (before its trailing blank lines). Two hits for the same key
    without a section is a refusal - CWatM would use the last, so the caller must name
    the section. Raises SettingsTextError."""
    lines = text.split("\n")
    hits = find_key(lines, key, section)
    if len(hits) > 1:
        raise SettingsTextError(
            f"'{key}' appears {len(hits)} times (lines "
            f"{', '.join(str(h + 1) for h in hits)}) - give the section.")
    if hits:
        i = hits[0]
        real_key = key_line(lines[i])[0]
        lines[i] = rewrite_value(lines[i], real_key, value)
        return "\n".join(lines), i + 1
    if not section:
        raise SettingsTextError(f"'{key}' is not in the settings - give a section to add it.")
    rng = section_range(lines, section)
    if rng is None:
        raise SettingsTextError(f"There is no [{section}] section.")
    first, end = rng
    insert = end
    while insert > first and not lines[insert - 1].strip():
        insert -= 1
    lines.insert(insert, f"{key} = {value}")
    return "\n".join(lines), insert + 1
