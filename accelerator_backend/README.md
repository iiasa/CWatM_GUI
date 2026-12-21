# Accelerator-backed points/badges ledger (in progress)

Replaces the Supabase-backed CWatM account (`supabase/`) entirely - login
moves to IIASA's Accelerator platform, and this becomes the new backend for
points/badges/shop/leaderboard/academy progress. Everything resets: no
migration of existing Supabase accounts (decided explicitly - a clean
cutover).

**Future direction (not scoped or built yet)**: once real accounts exist,
the same event-log design extends naturally to broader usage data beyond
points - anything that helps understand or improve the model, not just
gamification. Respecting the project's existing privacy stance matters
here: `CWatM_GUI_Privacy.md`/`account_config.PRIVACY_VERSION` already
spell out exactly what's collected today, and any new category of data
would need that notice updated and consent asked for, not just quietly
added. Revisit once the login/points migration itself is done.

## Current design: the points service (interactive routine)

Agreed with the Accelerator team (2026-11-30). A small HTTP service runs as an Accelerator
**interactive routine** in `cwatm-points-ledger`; the desktop GUI calls it with the user's
Accelerator access token. Anyone with the app can use it - no project membership, no stored
service login (an interactive routine is reachable by anyone with its address, and a plain
API call wakes it when it sleeps).

- `identity.py` - the caller is identified **only** by the token (`GET /user/me`, read-only,
  cached 5 min). Nothing identity-like in a request body is trusted.
- `points_service.py` - `GET /health`, `GET /me` (points, badges, next badge, the badge
  ladder, the caller's profile), `POST /claim` (`settings_hash`, `timesteps`),
  `POST /profile` (`show_on_leaderboard`, `display_name`, optional `country` - typed by the
  user, never read from Accelerator) and `GET /leaderboard` (only users who opted in, ranked
  by points, under the name/country they chose; no ids leave the service; rebuilt at most
  once a minute). Also: `GET /shop`, `POST /buy`, `POST /reward` (+ `/reward/reset`),
  `POST /academy` (+5 points once per level, `/academy/reset` keeps the points),
  `POST /feature` + `GET /feature_badges` (MoleFlow / pySnowClim / Glacier tiers),
  `GET|POST /field_test` and `GET /field_test/record` (public), `POST /location` +
  `GET /run_locations` (public): one anonymous count per 0.5° cell, only with the user's
  consent (profile `share_locations`, checked by the service), stored as +1 in one file
  (`ledger/run_locations.json`) with no user and no date; a per-user daily cap is kept in
  memory only. The "where users are" map layer is not offered.
  `POST /touch` (a login) settles the **point decay** (-3 % after one week without a login,
  then -5 % of the rest per week, never below 5; recorded as immutable `decay/` events; the
  balance shown, spent and ranked is earned - purchases - decay, earned points and badges
  never decay). `GET /export` returns everything stored for the caller; `POST /delete
  {"confirm": true}` removes the caller's whole `ledger/<uid>/` folder (the anonymous
  aggregates - location counts, Field Test record - contain no user and stay; the
  Accelerator account itself is Accelerator's). The leaderboard ranks by **earned** points (spending or decay never costs rank). In the GUI the delete route is "Reset my CWatM history" (the user stays logged in); deleting the Accelerator account itself is Accelerator's. Rules: `award_run.py`, `badges.py`,
  `game.py` (Shop prices, Academy, feature tiers, Field Test). Points = counted runs +
  5 per Academy level (rank, badges); the service's `balance` is what the GUI calls
  **droplets** 💧: points - purchases - decay (what is spent in the Shop).
- `event_store.py` - one tiny immutable file per event in the routine's read-write folder
  (`ledger/<uid>/runs/<date>-<settings_hash>.json`, `ledger/<uid>/badges/<code>.json`), created
  once, never overwritten; only filenames are ever read. The few mutable files, all the
  user's own state, are replaced atomically: `ledger/<uid>/profile.json` (leaderboard opt-in,
  name, country), `ledger/<uid>/field_test.json`, `ledger/field_test_record.json`, and the
  Academy progress list (`academy/`; its points live in the immutable `academy_points/`).
  Purchases are one file per item (`purchases/<code>.json`, with the price paid). Accelerator saves the folder when
  the app stops (also after a crash) and shows it again after the next wake.
- The service never dispatches jobs and never uses the platform's built-in service token
  (which cannot be restricted).
- `service.Dockerfile` - standard library only. Start the routine with
  `"interactive_socket": "0.0.0.0:8000"`, `"WDRV_ACCESS": "read-write"` (and a fixed
  `TUNNEL_NAME` so the address stays the same). A project admin must enable interactive
  routines first. Not build-tested yet (no Docker daemon where it was written); the same
  file set was run in an isolated folder.
- **The project folder `ledger` must exist** in the project's Files (create it once, empty, in
  the Accelerator web UI) *before* the routine is dispatched: Accelerator mounts only an
  existing folder at `/mnt/wdrv/ledger`. Without it the service writes to the container's own
  disk and **every point vanishes when the app restarts or sleeps**. The job log says at
  start whether `ledger` is a mounted project folder (`report_data_folder`).
- **When is the folder saved? (Accelerator, 2026-12-09)** Only when the app **goes to sleep**
  - a periodic sync is being considered, not available yet. So points earned since the last
  sleep live only in the running container: a crash, a kill or a re-dispatch of the job before
  it slept loses them. Keeping the app awake forever (possible now, harder later when many
  jobs run) therefore also means *never* syncing - which is why the GUI keeps its own durable list of counted setups (`account_points_log.json`) and, after a login, sends them again when the service shows fewer runs (the status field `counted_runs`, `account_ui._heal_lost_points`; purchases, profile and Academy progress are *not* healed this way). The job is re-dispatched at least every 7 days; `IDLE_TIMEOUT_MINUTES` (wkube.py; Accelerator accepts 15-1440 = at most 1 day, we use the maximum) is the
  trade-off between wake-up delay and how long data stays unsynced. Accelerator is working on
  the wake-up time.
- A sleeping app needs about 1-2 minutes to wake; a job ends after 7 days at the latest -
  the GUI's offline queue retries.

**Rules** (the old server's final `award_run`): a run's identity is the one-way fingerprint of
its model setup - one point per distinct setup (`same_settings` otherwise), at least 30
timesteps, at most 20 counted runs per UTC day. Stored per point: only the day and the
fingerprint (the file name). Badges follow the earned points (`badges.py`).

**Desktop GUI**: `accelerator_account_client.py` logs in through Accelerator and calls this
service (`award_run`, `get_status`, `touch_activity`; address from
`accelerator_config.points_service_url()`, override `CWATM_GUI_POINTS_URL`, default
`https://cwatm-points.wkube.iiasa.ac.at` - the name must match the `TUNNEL_NAME` used when
dispatching). Everything the old account did is built except the user-location map layer. The privacy policy (`documentation/CWatM_GUI_Privacy.md`, Part B) describes
exactly what this service stores; the tests tie them together.

The earlier GitHub-Actions validator, job-dispatch writer and manual probes were removed:
users cannot read or write the ledger project, and a refresh token is single-use.

## The job must not time out
`wkube.py` sets `timeout=604800` (7 days, the longest a job may live). With `timeout=3600` the service
was **killed after one hour** (job 26284: created 14:24, KILLED an hour later) and every run waited
in the GUI (`(+n)`); the GUI keeps trying (every 45 s, then every 5 min) and sends the runs when the
service is back. After 7 days at the latest the job ends: dispatch it again (`accli dispatch
cwatm-points-ledger points_service`), after stopping the old one if it still runs. Check with
`python -m accli jobs cwatm-points-ledger` and `python tools/points_check.py`.

### Starting it again by itself
`python tools/points_watchdog.py` asks `/health` and runs the dispatch only when the service is down
(it never starts a second one while the old job still answers "tunnel name in use"). Its `/health` request is a
visit, so run it **hourly** from the Windows Task Scheduler on a computer logged in to `accli` - the app then
never reaches its 24 h idle stop (where its data can be lost):

    schtasks /Create /SC HOURLY /TN "CWatM points watchdog" /TR "cmd /c cd /d <repo> && python tools\points_watchdog.py"

Each run adds one line to `tools/points_watchdog.log`.

## It sleeps - and only a visit wakes it
Measured from the job log (job 27372): **"This app stops after 1440 minutes with no connections
(IDLE_TIMEOUT_MINUTES) and restarts fresh on the next visit"**, and **"Stopping: idle, no visitor within
15 minutes of starting"**. So the service is an app **on demand**: it is *not* meant to be kept alive by
re-dispatching it (a dispatched job nobody visits stops after 15 minutes - `tools/points_watchdog.py` only
helps when the job has really ended). A plain request does **not** wake a sleeping app: the gateway answers
every path with an HTML 503 "Starting your app" page, and only that page's script starts the app - it POSTs
the page's one-time `ticket` to `/_wkube/wake` every 3 s until the answer's `state` is `ready`. So when a
request finds the service asleep, `AcceleratorAccountClient._call` does the same (`_wake_service`, up to three
minutes), waits for `/health` and repeats the request. The watchdog's plain `/health` request therefore
does not wake a sleeping app either.

**Open problem on Accelerator's side:** when an app stops, the agent tries to upload the files the job wrote
to `/mnt/wdrv` and then deletes them. In job 27372 the upload failed ("hf_xet upload failed ... No such file or
directory") and the files were deleted anyway - the ledger is lost. The GUI's local copy (`account_points_log.json`
+ the Journal) restores the points; purchases, profile and Academy progress are not restored.

### Measured: a plain request does not count as the first visitor
`tools/points_watchdog.log` (Dec 11-14): hourly `up` kept job 27373 alive for ~23 h (it had a browser visit
right after its start); from Dec 12 10:28 every watchdog-started job was answered at +20 s by a plain python
request and still stopped after **15 min 17 s** ("no visitor within 15 minutes of starting", job 27485 mail).
Accelerator wrote that any request counts; the log says a browser visit does. So the watchdog and the GUI's
wake-up visit send browser headers. A job also ended after ~24 h although `timeout=604800` - plan for a
daily restart. Each stop of an app without a successful upload loses its ledger (see above).

