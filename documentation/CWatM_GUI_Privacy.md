# CWatM GUI - privacy policy

**Version 2026-12-26 (DRAFT 12)** - covers the whole application (Part A) and the optional
CWatM account (Part B)

> **Draft - not yet approved.** This policy describes what the CWatM GUI and the CWatM points
> service actually do. It must be reviewed and completed by IIASA (legal / data protection)
> before the application is published, also in the Microsoft Store. Parts in *[brackets]* still
> need to be filled in. **Public address of this policy:** *[URL to be published by IIASA]*.

## Who is responsible

International Institute for Applied Systems Analysis (IIASA),
Schlossplatz 1, 2361 Laxenburg, Austria.
Contact for questions about this policy and your data: *[contact address - to be filled in by
IIASA]*.

# Part A - the application

## In short

- CWatM GUI is a program that runs **on your computer**. It has **no telemetry, no analytics,
  no advertising, no tracking and no automatic crash reports**, and it does **not check for
  updates** on its own.
- Your settings files, input data, model results and run logs **stay on your computer**. Nothing
  of them is sent anywhere by the application.
- The application contacts the internet only for the things in *Connections the application
  makes* below - map pictures, and, **only if you choose to use it**, the CWatM account.
- It does not read your contacts, location, camera, microphone, files outside the folders you
  open, or other programs' data.
- It is a tool for scientists and water professionals and is **not directed at children**.

## What the application stores on your computer

| What | Where | Why |
|------|-------|-----|
| Window sizes and positions, Preferences, recent files, the tabs of the last session | the Windows registry (`HKEY_CURRENT_USER\Software\IIASA\CWatM_GUI`) | so the GUI looks as you left it |
| A diagnostic log (`gui.log`, rotating, a few MB at most): swallowed errors and Qt messages - it can contain **file paths** of the files you opened | `%LOCALAPPDATA%\CWatM_GUI\` | to find out why "nothing happened". It is never sent anywhere; delete it any time |
| The Journal of Runs (`run_ledger.json`) and a copy of the settings of every recorded run (`snapshots/`) | the Run History folder (Preferences ▸ Run History; default `%LOCALAPPDATA%\CWatM_GUI\`), kept for the number of days you set (default 60; 0 = forever) | the Journal of Runs window, Compare settings, re-run |
| A list of the model setups your CWatM account has counted (`account_points_log.json`): per setup the one-way settings fingerprint, the number of timesteps, the first gauge's coordinate and the time - what was sent to the points service anyway; **no paths, titles or settings** | the Run History folder, kept until you delete the file | so that points lost on the server (for example after a restart) can be sent again automatically |
| The output-box log of a run (`cwatm_out.txt`) | your PathOut folder, **only if** *Write output box* is ticked | your own record of the run |
| The Accelerator login token, if you log in to the CWatM account and *Stay logged in* is on | the Windows Credential Manager (on Linux the desktop keyring) | to keep you logged in |
| Temporary map and plot pages, tile cache | per-user temporary folders, removed when the window closes | to show maps and plots |
| **Only if you tick Preferences ▸ Claude ▸ *Allow Claude to control the CWatM GUI*** (off by default): `control.json` - the name of the local connection and a random password for it, readable by your user account only, deleted when the GUI closes - and `control_settings.json` (whether Claude may start the GUI, and the path of the GUI program) | `%LOCALAPPDATA%\CWatM_GUI\` | so that the CWatM MCP server started by Claude can reach the running GUI (see *Claude control* below) |

When you uninstall the application, the uninstaller **asks** whether to remove these as well
(the default answer keeps them): the settings in the registry, `%LOCALAPPDATA%\CWatM_GUI\`, and
the stored login (the CWatM account token). Answer *Yes* to
remove everything the application keeps on your computer; a Run History folder you chose
yourself, your settings files and your results are never touched. A silent uninstall keeps
everything unless `/REMOVEUSERDATA` is given. Your CWatM account data on the server is removed
separately, with *Reset my CWatM history* in the account window.

## Connections the application makes

All connections use **HTTPS** (encrypted). The application contains no other web servers or
listeners - with one exception you switch on yourself: the local Claude connection (see
*Claude control* below), which is not a network connection.

| To | When | What is sent | Why |
|----|------|--------------|-----|
| Map servers: `tile.openstreetmap.org`, `tile.openstreetmap.fr`, `tile.opentopomap.org`, `basemaps.cartocdn.com`, `ows.terrestris.de` (the one you choose in Preferences ▸ Display ▸ Default openstreet map) | while a map window is open (Show Basin, NetCDF, World Map, CWatM Academy maps) - and, **only if you tick Preferences ▸ Display ▸ Map background of the small map** (off by default), also whenever the main window shows the small map of your basin | the picture area and zoom of the map tiles needed, your **IP address**, and what every web request carries (such as the program name). For the small map picture the request is **one background map image (the map you chose as default) of the rectangle (longitude / latitude) around your basin**, so that server learns roughly where the basin is. **Not** your settings, gauge positions or model data - those are drawn on your computer | the background map. Each provider's own privacy policy applies to its server |
| The Accelerator login `accelerator.iiasa.ac.at` and the CWatM points service `*.wkube.iiasa.ac.at` | **only if you log in** to the optional CWatM account | see Part B | points, badges, Shop |
| Your web browser, for links you click: `cwatm.iiasa.ac.at`, `github.com` | when you click Help ▸ CWatM Homepage, Help ▸ CWatM GUI Forum or a link | nothing from the application - your browser opens the page | information |

The map libraries (Leaflet) and the plotting library are **shipped with the application**;
nothing is downloaded and run from the internet. The map page generator names the public
address of Leaflet (`cdn.jsdelivr.net`), but the application replaces it with its own copy
and **never contacts that address**; a script or style sheet it does not know is removed.

## Claude control (optional, off by default)

With Preferences ▸ Claude ▸ *Allow Claude to control the CWatM GUI* ticked, the AI assistant
Claude (the Claude Desktop or Claude Code application, if you use one and add the CWatM MCP
server to it) can work with the GUI: read and change the settings, save them, run CWatM, read
the output box, the Journal of Runs and result files, and take pictures of the GUI windows.

- The GUI opens a **local connection** for this (a named pipe; on Linux a local socket) - **no
  network port**. Only programs of **your own user account** on **this computer** can connect,
  and only with the random password in `control.json`.
- **The CWatM GUI itself sends nothing to the internet for this.** But what Claude reads through
  this connection - settings text and file paths, run output, journal entries, the content of
  result files and pictures of the GUI windows - becomes part of your conversation with Claude,
  and the Claude application sends it to Anthropic, under the terms and privacy policy of
  Anthropic that you accepted for Claude. Use it only with data you may share with that service.
- Untick the setting to close the connection at once; `control.json` is deleted then.

## Security

- Everything that leaves the computer goes over HTTPS.
- The CWatM account never stores your Accelerator password; the login token is kept in the
  operating system's credential store, not in a plain file.
- The application has no server key or password built in.
- Opening an output file hands it to your computer's normal program for that file type; programs
  and scripts are never opened.

## Children

CWatM GUI is a scientific tool and is not directed at children. The CWatM account needs an
IIASA Accelerator account. *[Minimum age and any parental-consent rule - to be confirmed by
IIASA.]*

---

# Part B - the optional CWatM account

## In short (the account)

- The CWatM account is **optional**. The CWatM GUI and the CWatM model work fully without it.
- You log in with your **IIASA Accelerator account**. The password, your email address and
  your real name stay with Accelerator - the CWatM points service **never stores them**.
- With the account, every **full CWatM run** you make while logged in earns a **point**
  and a **droplet**; points earn river badges and a place on the leaderboard, droplets are
  spent in the Shop.
- For a counted run we store **only** the day it was counted and a **fingerprint** of the
  model settings (a one-way hash - it tells whether two runs used the same setup, but the
  settings cannot be read back from it). **Never** file paths, settings files, model data
  or results.
- If you agree, the **location of the first gauge** of every run that earns a point
  (rounded to a 0.5° cell, about 50 km) is counted **anonymously** - without your name or
  account - to show where CWatM is used. See *Anonymous run locations* below.
- You can **see, export and reset** everything stored about you yourself in the account
  window. To delete the Accelerator account itself, contact Accelerator support.


## What is stored, and why

The CWatM points service keeps its data in a project folder on IIASA's Accelerator
platform, one small file per event, under your **Accelerator account number** (a number -
not your name or email address).

| Data | Why |
|------|-----|
| Your Accelerator account number | the key to all the data below. The service learns it by asking Accelerator "who is this?" with your login token (read-only). The number and your Accelerator display name are kept **in memory only**, for at most 5 minutes, and never written down; your email address is never kept |
| Profile: whether you show yourself on the leaderboard, the **display name** and the optional **country** you typed (not read from Accelerator), whether you agreed to the anonymous run locations | the leaderboard shows your display name, country, points and highest badge **only if you opt in**; the location choice is checked by the service before a location is accepted |
| The version of this notice you agreed to, and when | proof of your consent |
| Per counted run: the **day** and a **fingerprint** of the model settings (SHA-256 one-way hash; Title, PathOut and output settings left out) - nothing else | one point and one droplet per distinct model setup (the same settings run again earn no more); the day for the daily limit of counted runs |
| Badges: which river badge and when | the purpose of the account; badges follow your earned points and never go away |
| Per finished CWatM Academy level: which level it was (progress, which you can clear with Start Over) and, separately, that its points were paid | each level earns points once; you can continue the Academy on any computer. Only while *Link CWatM Academy to your login* is ticked (Preferences ▸ CWatM Academy, on by default) - unticked, the progress stays on your computer only |
| Shop purchases: what you bought (a skill level or an animal for the live discharge plot), when, and the droplets paid; a reward animal (the mole, given for your first successful run with coupled MODFLOW - which records that such a run happened, and when) is marked as given | so you can use what you bought on any computer |
| When you last used CWatM GUI (the time of your last login) and every point decay: the droplets taken, the weeks without use, your droplets before, and the date | your droplets shrink while CWatM GUI is not used (-3 % after one week, then -5 % a week, never below 5 droplets); points and badges never shrink |
| Per run counted for a feature badge (coupled MODFLOW, pySnowClim or glaciers): which feature, the same one-way settings fingerprint and the day - nothing else | the MoleFlow, pySnowClim and Glacier OGGM badges - bronze with the first such run, silver at 20, gold at 50; the same settings count once per feature, with a daily limit |
| CWatM Academy Field Test: your best score (one number) and the 2 to 3 initials you typed for it | shown in the Field Test window on any computer; it earns no points. While logged out it stays on your computer only |
| Sent with a run but **not stored**: the number of timesteps | checked once against the minimum run length |

**Kept without any link to you** (no account number, so they cannot be shown, exported or
reset per person):

| Data | Why |
|------|-----|
| The Field Test record of all users: the best score, the 2 to 3 initials its holder typed, and when it was set | shown to every GUI user as *Highscore*, only with the initials; it stays until someone beats it |
| Counts of runs per 0.5° map cell (about 50 km) - *if you agreed* - no user, no date | the world map, see below |

**Kept in memory only**, never written down: a daily counter per account of how many run
locations it sent (a number, never a place), so one account cannot flood the map; it
starts again whenever the service restarts.

**Not collected:** file paths, names or contents of settings files, input data, model
results, your email address, your real name, your own location, or any information about
your computer. The points service writes a one-line log per request (method, path, status)
- never tokens, request contents or IP addresses. The platform hosting it (IIASA
Accelerator) may keep its own technical logs, including IP addresses, under its own policy
*[to be confirmed by IIASA]*.

## Anonymous run locations

If you agreed, the GUI reports for every run that **earns a point** the **first coordinate
pair of `Gauges`** in the settings the run used (see the rules below). You are asked with a
one-time question after your first login (no answer preselected). You can change it at any
time in the account window or in Preferences ▸ Account.

- **Only runs that earn a point** are counted - long enough, a new model setup, within the
  daily limit. The location stays on your computer until the service has awarded the
  point, and is sent only then. The service refuses it unless your profile says you agreed.
- It is stored **without your account number, name or email** and without a date - only as
  *"one more run in this area"*, one number per **0.5° cell** (about 50 km). There is no
  list of single runs, so it cannot be traced back to you, not even by the time of the run.
- Nothing is sent when `Gauges` is a map file or not a geographic longitude/latitude.
- Each location is sent on its own, never together with the points of the run.
- **Shown to everyone**: the total per cell - the number of runs, no users and no dates -
  is shown to every CWatM GUI user on a world map (**Info ▸ World Map**), one circle per
  place, larger for more runs. The map does not need a login.

Because these counts are **anonymous**, they **cannot be shown, exported or deleted per
person** - nothing connects them to you, and they stay after you reset your history. Untick
*Count where my runs happen* in the account window or in Preferences ▸ Account to stop
further reports. Your own location is **not** stored or shown anywhere.

## What the account keeps on your computer

- If *Stay logged in on this computer* is on: the Accelerator login token in the **Windows
  Credential Manager** (on Linux the desktop keyring) - never in a plain file.
- The settings *Stay logged in* and *Count my full CWatM runs*, the version of this notice
  you agreed to, and the name of the last logged-in user (CWatM GUI settings).
- A copy of the profile choices you saved - leaderboard yes / no, display name, country, run
  locations yes / no (CWatM GUI settings) - so your ticks stay as you set them. If the points
  service has lost your profile, the copy is sent to it again. *Reset my CWatM history*
  deletes the copy on this computer.
- A copy of your last points, droplets, badges and purchases (CWatM GUI settings), shown
  after a login until the points service has answered.
- Your best Field Test score and its initials (CWatM GUI settings), sent again when the
  points service has lost them.
- A copy of the list of Shop items you own (CWatM GUI settings), so a missing connection
  does not take a bought level away. It is only a copy - the points service decides what
  you own.
- Whether a reward (the mole) was earned while logged out and still waits to be collected
  at the next login, and whether you were told about it (CWatM GUI settings) - no details
  of the run.
- Runs finished while the points service could not be reached, waiting to be sent
  (`account_pending.json` in the Run History folder): a random run number (only on your
  computer, to keep the list in order), the number of timesteps and the settings
  fingerprint. Removed when sent, at the latest after 30 days.
- Your own computer keeps a list of the setups the service counted for you
  (`account_points_log.json`, see the table above). It never leaves your computer by itself;
  after a login, if the service shows fewer counted runs than the list, the fingerprints and
  timesteps in it are sent again - the same data as when each run was first counted.

## Legal basis

Your **consent**, given with the tick box when you log in (*I agree that these data are
stored*). You can withdraw it at any time by resetting your CWatM history and logging out.
*[To be confirmed by IIASA with regard to its status as an international organisation and
its own data protection rules.]*

## Who processes the data

- **IIASA** runs the Accelerator platform that hosts the login and the points service with
  its storage. *[Location of the servers and backups - to be confirmed by IIASA.]*
- Nobody else: there is no third-party hosting, no email provider and no analytics for the
  CWatM account. Accelerator sends its own emails (registration, password reset) under its
  own policy.
- Other users see your display name, country, points and highest badge **only if** you
  switch on the leaderboard.

The data are not sold, not used for advertising and not passed on to anyone else.

## How long

As long as you do not reset them. When you reset your CWatM history, your profile, points,
badges, Shop purchases, point decays, Academy progress, feature runs and Field Test best
are deleted **immediately** from the service. Backups of the hosting platform may keep
copies for a short period *[number of days - to be confirmed by IIASA]*.

## Your rights

| You want to | How |
|-------------|-----|
| See everything stored about you | Account window ▸ **Export my data…** (a JSON file with all of the above that is linked to your account number) |
| Correct your data | Account window ▸ edit the name or country ▸ **Save changes** |
| Take yourself off the leaderboard | Account window ▸ untick *Show me on the leaderboard* ▸ **Save changes** (at once) |
| Delete the CWatM data | Account window ▸ **Reset my CWatM history…** (you stay logged in and start from zero) |
| Delete the Accelerator account itself | contact Accelerator support (accelerator.iiasa.ac.at) - the CWatM points service does not hold that account |
| Stop counting runs | Preferences ▸ Account ▸ untick *Count my full CWatM runs* |
| Stop recording run locations | Account window ▸ untick *Count where my runs happen* ▸ **Save changes**, or Preferences ▸ Account ▸ untick it (already recorded anonymous counts cannot be removed - see above) |
| Remove the login from this computer | Log out, or untick *Stay logged in on this computer* |
| Withdraw your consent | Reset your CWatM history, then log out |
| Complain | to the contact above, or to a data protection supervisory authority *[applicable authority - to be confirmed by IIASA]* |

# Changes

If this policy changes in a way that matters, the new version is shown with a new date, and
you will be asked to agree again at your next login to the CWatM account.
