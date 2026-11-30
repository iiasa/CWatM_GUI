# CWatM GUI — Microsoft Store: privacy and submission checklist

Working list for publishing CWatM GUI in the Microsoft Store. **Not yet checked against the
live Microsoft Store Policies** (the page was not reachable when this was written): before
submitting, read *Microsoft Store Policies ▸ 10.5 Personal Information* (and the submission
pages for EXE / MSI / MSIX apps) and correct this list where it differs. Status: ✅ done in the
code or docs · ⬜ open · ❓ decision or confirmation needed from IIASA.

## Privacy

| # | Requirement (as known) | Status |
|---|------------------------|--------|
| 1 | A **privacy policy at a public web address**, entered in Partner Center and linked in the listing | ⬜ the policy exists (`documentation/CWatM_GUI_Privacy.md`, DRAFT 7) but is only inside the app and the repository; IIASA must publish it (e.g. on cwatm.iiasa.ac.at, or GitHub Pages) and fill in the bracketed parts |
| 2 | The policy is **reachable inside the app** | ✅ Help ▸ Privacy policy, and a link in the login dialog and the account window |
| 3 | The policy says **what is collected, why, how it is stored, who gets it, how long** | ✅ Part A (the application: nothing collected, the connections it makes, what it stores locally) and Part B (the optional account); `tests/test_account_privacy.py` ties every stored field and number to the code, `tests/test_privacy_hosts.py` every outside host |
| 4 | **Consent** before personal data is collected, and a way to **withdraw** it | ✅ without the account nothing personal is collected; the login dialog has a required tick, the agreed version + time is kept; withdrawing = *Reset my CWatM history* + log out |
| 5 | Data **encrypted in transit** | ✅ HTTPS only (`tests/test_privacy_hosts.py` fails on a plain `http://` URL) · ❓ encryption **at rest** on Accelerator - IIASA to confirm and state in the policy |
| 6 | **Access and deletion** of the user's data | ✅ *Export my data…*, *Reset my CWatM history…* · ❓ **deleting the Accelerator account itself**: the GUI says *contact Accelerator support*; ask the Accelerator team for a self-service way (several stores require an in-app route to start deleting an account the app lets you create - registration happens on Accelerator, the GUI links to it) |
| 7 | **Children**: not directed at children | ✅ stated in the policy · ❓ minimum age / parental consent for the Accelerator account, and the age-rating questionnaire (IARC): the leaderboard shows an optional, self-chosen display name and country |
| 8 | No data collected **in the background** | ✅ no telemetry, analytics, crash upload or update check |
| 9 | Third-party services disclosed | ✅ map servers, Google NotebookLM (see below), Accelerator |

## Things that need a decision before a wide release

- **CWatM AI** talks to Google NotebookLM through an **unofficial client** (`notebooklm-py`,
  undocumented endpoints, the user's own Google session kept in `%USERPROFILE%\.notebooklm`).
  That may conflict with Google's terms and with the Store rule that an app must not misuse a
  third party's service. ❓ Decide: leave CWatM AI out of the Store build, or move to an
  officially supported API.
- **Map tiles**: the standard OpenStreetMap tile servers are for light use and require an
  identifying `User-Agent` (done) and attribution; an app distributed through the Store can
  exceed that. The same applies to the other free providers (OpenTopoMap, CARTO, terrestris).
  ❓ Choose a provider with a plan for application use, or serve tiles ourselves, and name it in
  the policy.
- **Accelerator points service** runs as an interactive routine that sleeps when idle (1-2 minutes
  to wake, 7-day limit per run): fine for a test, ❓ agree an operating arrangement with the
  Accelerator team before many users depend on it.

## Packaging

- The release is a signed one-folder PyInstaller build with a per-user Inno Setup installer
  (`PrivilegesRequired=lowest`, silent switches available): see `CWatM_GUI_Build.md`.
- ⬜ Store route: submit the installer as an **EXE/MSI app** (the installer must be signed with a
  certificate Microsoft trusts) or repackage as **MSIX**. ❓ Choose; either way the listing needs
  the policy URL (item 1), screenshots, an age rating and the support contact.
- ⬜ The in-app *Help ▸ Privacy policy* must match the published policy: publish the same file
  (`documentation/CWatM_GUI_Privacy.md`) and bump `account_config.PRIVACY_VERSION` with every
  change that matters.
