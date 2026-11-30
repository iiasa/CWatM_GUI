# CWatM GUI — Microsoft Store: privacy and submission checklist

Working list for publishing CWatM GUI in the Microsoft Store. **Checked on 2026-11-30 against
the live *Microsoft Store Policies*** (learn.microsoft.com/en-us/windows/apps/publish/store-policies):
10.2.9 (EXE/MSI submission), 10.3 (testable), 10.5 (Personal Information), 10.7 (localization),
10.8 (financial transactions / virtual currency), 10.14 and 11.11 (account type, age ratings).
Re-read them before each submission - they change. Status: ✅ done in the code or docs · ⬜ open ·
❓ decision or confirmation needed from IIASA.

## What the policies require, and where we stand

| Policy | Requirement | Status |
|--------|-------------|--------|
| **10.5.1** | A **privacy policy is mandatory for Win32 products** (they "inherently have access to Personal Information"), entered as a **URL in Partner Center**; may also be linked in the product. It must say what Personal Information is accessed/collected/transmitted, how it is used, stored and secured, **the types of parties it is disclosed to**, what **controls** users have and how they **access** their information, comply with law, and be **kept up to date** with new features | ✅ content: `documentation/CWatM_GUI_Privacy.md` (Part A the application, Part B the account), tied to the code by tests · ⬜ **the public URL**: IIASA must publish the file (cwatm.iiasa.ac.at or GitHub Pages) and fill in its bracketed parts · ✅ linked in the app (Help ▸ Privacy policy, login dialog, account window) |
| **10.5.2** | Publishing a customer's Personal Information to a third party needs **opt-in consent in the product UI** after describing how it is shared and **with what types of parties**, and a UI mechanism to **rescind** it | ✅ the leaderboard (name, country, points shown to other users) is an unticked opt-in tick box with that description in its tooltip, and *Save changes* with it unticked withdraws it at once · anonymous run locations: opt-in too, and contain no Personal Information |
| 10.5.3 | Another person's Personal Information must not be published without their written consent | ✅ not applicable: users see only what other users chose to show |
| **10.5.4** | Personal Information collected, stored or transmitted **securely, with modern cryptography** | ✅ HTTPS only (test fails on a plain `http://` URL) · ❓ encryption at rest on Accelerator: IIASA to confirm and state it in the policy |
| 10.5.5 | No highly sensitive data (health, financial) without need and express consent | ✅ none is collected |
| 10.5.7 | Device location needs a location setting and consent | ✅ the app never reads the device location; the "run location" is the basin's gauge coordinate from the settings file, rounded to 0.5° and anonymous (the policy says so) |
| 10.5.8 | Laws on children's data | ✅ not directed at children · ❓ minimum age for the Accelerator account |
| **10.7** | **Localize the product for all languages it supports**; the experience must be "reasonably similar in all languages" or the limits stated in the description | ⬜ 13 GUI languages are offered: the untranslated backlog (`translations/untranslated_baseline.txt`, shrinking; a test stops new gaps) must reach zero for the languages we list, or the listing must say what is English-only. The store description must be written in each listed language |
| **10.8** | Virtual currency / in-product purchases | ✅ droplets are **earned by use, never bought with money** and cannot be exchanged for money or goods, so no payment API is involved - keep it that way (no real-money path) |
| 10.2.9 | EXE/MSI submission: HTTPS **versioned download URL** (unchanging binary), **the installer and all its PE files digitally signed** by a CA in the Microsoft Trusted Root Program, a **silent install**, a standalone (not web-stub) installer, PC only | ✅ Inno Setup, standalone, per-user, silent switches · ⬜ the **signing covers `CWatM_GUI.exe`, `CWatM_model.exe` and the setup only** (`build_release.ps1`): the policy needs **every PE file** (the PyInstaller `_internal` DLLs/PYDs) signed too, or an MSIX package instead · ⬜ host the setup at a versioned HTTPS URL · ❓ a code-signing certificate |
| 10.2.x | The user must be able to **cleanly uninstall** | ⬜ the uninstaller leaves the user's folders and registry keys (`%LOCALAPPDATA%\CWatM_GUI`, `HKCU\Software\IIASA\CWatM_GUI`, the keyring login): offer to remove them in the uninstaller and say so in the policy |
| 10.3.1 / 10.3.2 | A **working demo account** for certification; any **server must be functional** | ⬜ the account is optional, but give the testers an Accelerator demo account in *Notes for certification* · ❓ the points service sleeps when idle (1-2 minutes to wake): agree an operating arrangement with Accelerator so a tester never meets a dead service |
| 11.11 | **Age rating** (IARC questionnaire), kept accurate | ⬜ answer it; the leaderboard shows an optional self-chosen name and country; no chat, no purchases with money |
| 10.14 | **Company account** if the publisher name is a business entity; support contact shown on the product page | ❓ IIASA is an organisation: use a company account, supply the support contact |

## Other points before a wide release

- **CWatM AI** talks to Google NotebookLM through an **unofficial client** (`notebooklm-py`,
  undocumented endpoints, the user's own Google session in `%USERPROFILE%\.notebooklm`). That may
  conflict with Google's terms. ❓ Leave CWatM AI out of the Store build, or move to an officially
  supported API.
- **Map tiles**: the standard OpenStreetMap tile servers are for light use and need an identifying
  `User-Agent` (done) and attribution; a Store app can exceed that, and the other free providers
  (OpenTopoMap, CARTO, terrestris) have their own limits. ❓ Choose a provider with a plan for
  application use, or serve tiles ourselves, and name it in the policy.
