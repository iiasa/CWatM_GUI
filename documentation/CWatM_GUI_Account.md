# CWatM GUI — account, points & Shop (developer internals)

Optional login + points for full runs + river badges + the Shop + the CWatM Academy
progress, on **IIASA's Accelerator**: the login is Accelerator's, the data lives in the
**points service** (`accelerator_backend/`, an Accelerator *interactive routine*). Service
routes and deployment: [`accelerator_backend/README.md`](../accelerator_backend/README.md).
The always-true invariants are in `CLAUDE.md` (*Gamification backend*); this file holds the
detail. What happened on the way (the Supabase account it replaced): `CWatM_GUI_History.md`.

## Architecture
```
GUI (AccountMixin) ── AccountWorker (QThread) ── AcceleratorAccountClient
                                                   │  login: accelerator_auth (device flow)
                                                   └─ HTTPS + x-authorization: <access token>
                                                        ▼
        points service (accelerator_backend/points_service.py, Accelerator interactive routine)
           identity.verify  → GET Accelerator /user/me  (read-only; uid + name, cached 5 min)
           game / award_run / badges  → the rules
           event_store      → one small file per event in the routine's read-write folder
```
- **No server key in the GUI.** The user's own access token proves who they are; the service
  identifies the caller **only** by it (`identity.py`), never by anything in a request body.
- The service never dispatches jobs and never uses the platform's built-in service token.
- A sleeping routine needs **1–2 minutes** to wake on the first call; `touch_activity` /
  `award_run` / `record_feature_run` wait up to 150 s (`_WAKE_TIMEOUT_S`), other calls 30 s;
  an unreachable service is `offline` (the queues retry at the next login).
- **Waking needs the gateway's start request.** A sleeping app (idle longer than the job's
  `IDLE_TIMEOUT_MINUTES`, default 1 h) gets an HTML 503 "Starting your app" page for every
  path; no plain request starts it. `_wake_service` does what that page's script does:
  `POST /_wkube/wake` with the page's `ticket` (form field) every 3 s, always with the newest
  ticket the answer returns, until `state` is `ready`; then it waits for `/health` → `{"ok":
  true}` and the request repeats once. `cooling_down` / `rate_limited` / `not_found` stop the
  wait at once; `bad_ticket` fetches a fresh page. Three answers in a row from the proxy in
  front of the gateway (502 / 504 / Cloudflare 52x, no start page) mean **down, not asleep**:
  no wait. `cancel_wake()` ends a running wait.
- **Logout never queues**: `AccountWorker.submit("logout")` cancels a running wait, forgets
  the login at once and answers on the next event-loop turn; the account window's *Log out*
  button stays enabled while another request waits. A routine ends
  after 7 days at the latest; the read-write folder is saved when it stops (also after a
  crash) and visible again after the next wake.
- Accelerator's firewall refuses Python's default `urllib` User-Agent, so the service sends an
  explicit one to `/user/me`; a refusal reaches the GUI with a `reason` (`accelerator_403 …`)
  and is shown as a session problem, never silently as "logged out".

## The service (`accelerator_backend/`)
Standard library only (`service.Dockerfile`). Start: `python -m accli dispatch
cwatm-points-ledger points_service` from `accelerator_backend/` (`wkube.py`: interactive
socket `0.0.0.0:8000`, fixed `TUNNEL_NAME` = the address in `accelerator_config`, `WDRV_ACCESS`
read-write, `selected_foldernames` = the project's `ledger/` folder, `LEDGER_DIR=/mnt/wdrv`).

| Route | Purpose |
|-------|---------|
| `GET /me` | points, droplets, badges, next badge, the badge ladder, purchases, profile, last decay |
| `POST /claim` | `{settings_hash, timesteps}` — one counted run (`award_run.decide`) |
| `POST /touch` | a login: settles the decay due, restarts the clock; carries `privacy_version` |
| `POST /profile` | any of `show_on_leaderboard`, `display_name`, `country`, `share_locations`, `privacy_version` — **only the keys sent change** |
| `GET /leaderboard` | opted-in users by **earned points**; rows carry `is_me`, never an id |
| `GET /shop`, `POST /buy` | the price list; a purchase (`game.decide_buy`) |
| `POST /reward`, `/reward/reset` | the free reward items (the mole); reset removes only items given for free |
| `POST /academy`, `/academy/reset` | a finished level (+5 points once, ever); Start Over keeps the points |
| `POST /feature`, `GET /feature_badges` | MoleFlow / pySnowClim / Glacier runs and tiers |
| `GET/POST /field_test`, `GET /field_test/record` | own best + record (the record is **public**) |
| `POST /location`, `GET /run_locations` | one anonymous run location (needs consent); the counts (**public**) |
| `GET /export`, `POST /delete {confirm:true}` | everything stored for the caller; reset of it |
| `GET /health` | no login |

Only `/health`, `/run_locations` and `/field_test/record` answer without a token (anonymous
totals). **Storage** (`event_store.py`, all under `ledger/`): one small file per event, created
exclusively and never overwritten — `<uid>/runs/<day>-<fingerprint>.json`,
`<uid>/badges/<code>.json`, `<uid>/purchases/<item>.json` (price paid, given or bought),
`<uid>/academy/<n>.json` (progress, clearable) and `<uid>/academy_points/<n>.json` (paid once),
`<uid>/features/<feature>/<day>-<fingerprint>.json`, `<uid>/decay/<time>.json`. Only **file
names** are read for the rules (a half-written file cannot corrupt anything). The few mutable
files are the user's own state, replaced atomically: `<uid>/profile.json`,
`<uid>/field_test.json`, `<uid>/activity.json`, and the two anonymous aggregates
`run_locations.json` (counts per 0.5° cell) and `field_test_record.json`. The leaderboard is
rebuilt at most once a minute (and after a point, a profile change or a reset).

## Client layer (`src/gui/utils/`)
`accelerator_auth.py` — device flow: the user opens the Accelerator login page, gets a short
code, types it into the GUI; the **refresh token is single-use and rotates** (reuse = 401), the
access token goes in the bare `x-authorization` header; a thread-safe cache avoids a second
refresh. The refresh token lives only in the **OS keyring** (`accelerator_store.py`, never
QSettings). `accelerator_account_client.py` — `AcceleratorAccountClient`: every
`AccountWorker` op is one method (the test checks `OPS ⊆ methods`), failures surface as
`AccountError(code, message)` (`account_errors.py`; codes `offline`, `session_expired`,
`not_logged_in`, `invalid_code`, Shop refusals …); public reads send the token only when there
is one (`public=True`). `account_worker.py` creates the client lazily **on its own thread** —
never call it from the GUI thread.

## UI (`account_ui.py` = `AccountMixin`, `account_dialogs.py`)
The mixin owns the **one** worker and the login state (`logged_out`/`restoring`/`logged_in`/
`offline`); dialogs only `submit` and react to the answer for **their own pending op** — never
set the login state themselves. The startup re-login runs only when `account/remembered` says a
login is stored. At exit the worker is stopped, and **terminated** if still inside a request.
`_STATUS_OPS` are the ops whose answer is a status dict (the mixin takes it over): `restore`,
`login`, `get_status`, `update_profile`, `buy`, `touch_activity`, `reset_history`.

**Consent**: `AcceleratorLoginDialog` has a required, never pre-ticked tick; it stores
`PRIVACY_VERSION` in QSettings `account/privacy_agreed`, and the first `touch_activity` after
the login sends it (the service keeps version + time in the profile as the proof). A `restore`
of a stored login whose agreed version is not the current one **logs out** with a note, so a
changed notice is agreed to again.

**Tests:** `QSettings("IIASA", "CWatM_GUI")` is **always the registry** — a test must give its
host an explicit ini file; a test must close its dialogs and flush `DeferredDelete` itself
(`_dispose` in `test_account_ui.py`). The service has its own tests (`accelerator_backend/tests/`),
and `tests/test_points_service_integration.py` runs the **real GUI client against the real
service** on a local port (only the Accelerator identity check is faked) — the contract test.

## Points and droplets
**Points** = counted runs + 5 per Academy level: earned for good, they decide the **badges**
(`badges.py`, 12 river badges Breg 5 … Amazonas 10000) and the **leaderboard**. **Droplets**
(the service's and the status' `balance`) = points − purchases − decay: shown on the account
button, spent in the Shop, shrinking while the GUI is unused. Both are computed from the files,
never stored. Spending never removes a badge nor moves a badge goal.

## Points for runs
The one hook is `run_ledger.add_entry` — it tells its **listeners** about every recorded run;
all three run paths (main, Windowed, Batch) record through it, so a new run path is counted by
recording it in the journal. `make_entry` stores **`timesteps`** (`settings_timesteps(content)`:
StepStart..StepEnd read the way CWatM's `Calendar` does) and the settings fingerprint.
`account_runs.qualifies` = success + kind run/hidden/batch + a `settings_hash`; `run_meta` sends
only `settings_hash` + `timesteps`. Logged out → not counted; logged in → `award_run`; a
stored-but-unreachable login or a failed send → **`account_pending.json`** (next to
`run_ledger.json`), tagged with the user and sent at **that** user's next login, capped 100
entries / 30 days. Award answers are matched **in submit order** (`_award_fifo`).

**One point per distinct setup**: `settings_hash` = `run_ledger.settings_fingerprint` — SHA-256
over the settings read like CWatM with **`Title`, `PathOut` and every `OUT_*` key left out**.
`award_run.decide` checks, in order: `no_settings_hash` → `too_short` (< 30 timesteps) →
`same_settings` → `daily_limit` (20 counted runs per UTC day) → `awarded`.

## The Shop (`game.py`)
Items and prices live in `game.ITEMS` (`advanced` 20, `expert` 40 *requires* `advanced`; animals
`trout` 10, `catfish` 30, `salmon` 20, `otter` 20, `clownfish` 30, `beaver` 30, `octopus` 20,
`bottle` 2; a test ties them to the GUI's codes). **`/buy` is the only buyer**: it settles the
decay first, then `decide_buy` checks the Breg badge, not owned, the `requires` item and the
droplets; a refusal is an `AccountError` carrying its message (`account_errors.shop_refusal`).
A row with a `reward` (the **mole**, `modflow_first_run`) is never sold (`reward_only`) — it is
given once by `/reward`: `run_ledger.make_entry` marks `entry["modflow"]`,
`AccountMixin._check_modflow_reward` claims it when logged in, else keeps
`account/reward_pending/…` and claims at the next login. The service cannot verify the run — it
only opens an animal, no points. GUI side: pure rules in `account_shop.py`;
`AccountMixin.owned_items()` / `level_allowed()` / `owned_animals()` drive the levels and the
sparkline animal; purchases are **cached** per user in QSettings `account/owned/<user>` for
`offline`/`restoring` — and while no cache exists yet nothing is locked.

## Point decay
−3 % of the droplets after the first week without a login, then −5 % of what is left every
further week, rounded, **never below 5**; points and badges never decay (`game.decay_due`).
"Used" = **a login**: after every `_LOGIN_OPS` answer the mixin submits `touch_activity`; the
service records the decay due (an immutable `decay/` event) and restarts the clock
(`activity.json`). Status, leaderboard and Shop show the **current** balance (the decay due
included); a recorded decay is noted in the output box (`account_ui.decay_message`), and the
account window states the rule (`account_ui.DECAY_RULE` — the privacy test ties it to the notice).

## Academy, feature badges, Field Test
- **Academy**: with *Link CWatM Academy to your login* the progress is the service's
  `profile.academy_completed`; a level pays 5 points once, ever (`academy_points/`); Start Over
  clears only the progress. Local progress and the account's are **never merged**.
- **Feature badges** (MoleFlow = coupled MODFLOW, pySnowClim, Glacier OGGM): `run_ledger.make_entry`
  flags the run (`FEATURE_OPTIONS`); `_check_feature_runs` sends it under the same rules as a
  point (the same settings count once **per feature**, 20 a day); tier = bronze 1, silver 20, gold
  50 (`game.feature_tier` = `account_shop.moleflow_tier`); each tier replaces the one before.
- **Field Test**: own best (`field_test.json`) + the record of all users with its holder's
  initials (`field_test_record.json`, **no user in it**, public); the service keeps the greater of
  each. The Field Test badge is computed from the scores (`account_shop.field_test_tier`).

## Anonymous run locations
With consent (`profile.share_locations`: the one-time question after an interactive login — **No**
the default —, a tick in the account window and in Preferences ▸ Account; **default no
everywhere**) every run that **earned a point** reports its **first gauge**
(`run_ledger.settings_gauge`: first lon/lat pair of `Gauges`, None for a map file or projected
x/y; kept locally as `entry["gauge"]`) via its **own** request `record_location`, **never inside
`award_run`** (`run_meta` must not carry it — tested). The service **checks the consent against
the profile**, rounds to a **0.5° cell** (`game.location_cell`) and adds +1 to one aggregate file
with **no user and no date**; a per-user daily cap (20) is kept **in memory only**. The World Map
reads the counts without a login. The user's own location is not stored at all.

## Export and reset
`export_data` = `GET /export`: the profile, runs (day + fingerprint), badges, purchases, Academy,
feature runs, Field Test best, activity, decay events — all that is linked to the account number.
`reset_history` = `POST /delete {confirm: true}`: removes the user's whole `ledger/<uid>/` folder,
the user stays logged in and starts from zero. The anonymous aggregates stay. Deleting the
**Accelerator account itself** is Accelerator's: the account window and the confirmation say
*contact Accelerator support*.

## Privacy (S6)
The policy `documentation/CWatM_GUI_Privacy.md` (Part B is the account) must describe what the code does —
`tests/test_account_privacy.py` ties its version line, **every kind of data the service stores**
(the export's keys, the profile's fields), the decay/tier/cell/cache numbers, the offline-queue
facts and the run fields to the code, so changing what is stored or sent means changing the
notice and `account_config.PRIVACY_VERSION`.

## Badge images
`assets/badges/<badge code>.png`, drawn by `badge_images.badge_pixmap(code, size, faded, dpr)`:
it **finds the medal in the square image** (middle row/column vs the corner colour), crops and
clips it round, so backgrounds/watermarks never show; a new river needs only a PNG named after
its code. No image → 🏅 + name. 88 px in the account window (earned + next faded), 32 px in the
leaderboard (the row carries `top_badge_code`). Present: amazon, breg, danube, drava, elbe,
ganges, inn, mekong, morava, nile, rhine, thames; feature and Field Test badges as
`<prefix>_<tier>_badge.png`.

## Points the service forgot
The service's folder is saved by Accelerator only when the app sleeps, so a restart can lose
recent points. After every login (once per start) `AccountMixin._heal_lost_points` compares
the service's counted runs (the status field `counted_runs`; for an older service without it,
`earned_points` minus 5 per completed Academy level) with what this
computer remembers - the durable list
`account_points_log.json` plus the qualifying runs of the Journal of Runs - and, when the
service shows fewer, sends the missing setups again (one point per distinct setup, daily limit
applies, so a long backlog finishes over the following starts). **Preferences ▸ Account ▸
Re-send my runs from the Journal** does the same on demand. The own best **Field Test** score
(`account/field_test/<user>`, `_heal_field_test`) is sent again the same way, and with it the
record of all users when that is lower. The remembered score is **signed**
(`_field_test_signature`, HMAC over user + score + initials): an entry without a valid signature
counts as none, so a number typed into the registry is not sent. The key is in the code - this
stops a simple edit, not someone who reads the source. Purchases and Academy
progress are not healed this way.

A login answer (`restore` / `login`) only names the user (`identity_only`) and is filled with the
last known points (`account/last_points/<user>`, `_last_points` - display only); the service's first
answer is `touch_activity`, so healing and earlier locations wait for it. The **profile choices**
(leaderboard, name, country, run locations) are remembered per user in QSettings
`account/profile_choice/<user>` (`AccountMixin._apply_saved_choice`): shown until the service has
answered, and sent again when it lost the profile (`profile_forgotten`, read **before** `/touch`
writes the privacy version) or never got the last change (`pending`). Otherwise the service's
profile wins, so a consent withdrawn on another computer is never switched on again.
