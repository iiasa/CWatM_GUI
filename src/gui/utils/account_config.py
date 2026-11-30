"""Whether the CWatM account is switched on, and the privacy notice it refers to.

The account is the Accelerator login plus the CWatM points service
(``accelerator_config.points_service_url()``); no server key lives in the GUI. Setting
``CWATM_GUI_POINTS_URL`` to an empty string switches the account feature off.
"""

from src.gui.utils import accelerator_config

# The privacy notice the account is described by (documentation/CWatM_Account_Privacy.md).
# Keep it equal to the "Version ..." line of that file (tests/test_account_privacy.py
# checks), and change both whenever the notice changes in a way that matters.
PRIVACY_VERSION = "2026-11-30-draft6"
PRIVACY_DOC = "CWatM_Account_Privacy.md"


def is_configured():
    """True when the points service address is known."""
    return bool(accelerator_config.points_service_url())
