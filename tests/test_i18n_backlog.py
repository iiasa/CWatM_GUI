"""Every new user-visible English text must be in the translation table.

``tools/i18n_gap.py`` finds the texts the GUI puts on screen (labels, buttons, tooltips,
message boxes, window titles ...). A text that is not a row of
``translations/ui_strings_languages.csv`` must be on the **shrinking backlog**
``translations/untranslated_baseline.txt`` - so a new string cannot be added without its
translations, and the backlog only ever gets shorter.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools"))

import i18n_gap  # noqa: E402


def test_no_new_untranslated_text():
    new = sorted(set(i18n_gap.gaps()) - i18n_gap.read_baseline())
    assert not new, (
        f"{len(new)} new English text(s) without a translation row - add a row to "
        "translations/ui_strings_languages.csv (all 12 languages; a {name} placeholder row "
        "for an f-string):\n  " + "\n  ".join(t.replace("\n", "\\n")[:120] for t in new[:15]))


def test_the_backlog_lists_only_real_gaps():
    stale = sorted(i18n_gap.read_baseline() - set(i18n_gap.gaps()))
    assert not stale, (
        f"{len(stale)} text(s) on the backlog are translated or gone - run "
        "`python tools/i18n_gap.py --write-baseline`:\n  "
        + "\n  ".join(t.replace("\n", "\\n")[:120] for t in stale[:15]))
