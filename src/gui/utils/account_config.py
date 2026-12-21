"""Whether the CWatM account is switched on, and the privacy notice it refers to.

The account is the Accelerator login plus the CWatM points service
(``accelerator_config.points_service_url()``); no server key lives in the GUI. Setting
``CWATM_GUI_POINTS_URL`` to an empty string switches the account feature off.
"""

from src.gui.utils import accelerator_config

# The privacy policy the application and the account are described by
# (documentation/CWatM_GUI_Privacy.md; Part B is the account).
# Keep it equal to the "Version ..." line of that file (tests/test_account_privacy.py
# checks), and change both whenever the notice changes in a way that matters.
PRIVACY_VERSION = "2026-12-20-draft11"
PRIVACY_DOC = "CWatM_GUI_Privacy.md"


def is_configured():
    """True when the points service address is known."""
    return bool(accelerator_config.points_service_url())
