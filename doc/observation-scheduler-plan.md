# Observation Scheduler — Design Plan

Status (2026-12-13): **implemented.** Every remaining task, OS-1 to OS-7 and
OS-11 to OS-15, is done (table in §7; OS-14 was folded into OS-13). On
2026-11-07 the scope was cut: the execution event log (`observation_events`),
statistics, and external telemetry / Grafana exports are **out of scope** (§6)
and belong to a separate future project, not to this plan. The three
components are:

1. Observation Planning (backlog UI: tasks + projects)
2. Night Plan (per-telescope, per-night subset; read API used by web + runner)
3. Runner support, including NINA sequence generation

Section numbers (`§N`) and task numbers (`OS-N`) are deliberately **stable**
across the cut, because GitHub issues in all three repos cite them. Removed
material leaves a stub rather than renumbering what follows, and OS-8, OS-9
and OS-10 are retired, not reused.

§9 recaps the answers to the general questions asked alongside the original
request (plan sanity check, night-date convention, naming, skeptical review).

Repos involved: `hevelius-backend` (this repo), `hevelius-web` (UI),
`hevelius-runner` (observatory-side client, in scope since 2026-08-04).

### Revision history

- **2026-08-03** — First draft. Feedback that weather/roof/sensor telemetry
  belongs in the picture led to a TimescaleDB recommendation (since cut, §6).
  §7 turned into numbered `OS-#` tasks.
- **2026-08-04** — Runner implementation brought into scope (§5.6–§5.11).
  GitHub issues opened for OS-1, 2, 3, 6, 7 and 11; OS-4, 5, 12 and 13
  already existed (`backend#46`, `web#164`, `runner#1`/`#2`) and were
  updated in place. OS-2
  ([#115](https://github.com/borowka-obs/hevelius-backend/pull/115)) and OS-1
  ([#116](https://github.com/borowka-obs/hevelius-backend/pull/116))
  implemented; real telescope timezones backfilled in production.
- **2026-08-05** — OS-3 implemented
  ([#118](https://github.com/borowka-obs/hevelius-backend/pull/118)); the SQL
  pre-filter stays with the caller (§4.2). OS-4 implemented
  ([#119](https://github.com/borowka-obs/hevelius-backend/pull/119)):
  `strategy` ordering parameter, `missing_coordinates` reason,
  `night.night_window()` fix (§4.3–§4.4).
- **2026-08-08** — OS-5 implemented
  ([hevelius-web #173](https://github.com/borowka-obs/hevelius-web/pull/173)).
- **2026-11-07** — Scope reduced: `observation_events` (OS-8), statistics
  (OS-9) and telemetry / Grafana (OS-10) removed (§6); OS-14 rescoped
  (§5.10). OS-6 found open as
  [PR #120](https://github.com/borowka-obs/hevelius-backend/pull/120).
- **2026-12-12** — Status sync: OS-6 recorded as implemented
  ([#120](https://github.com/borowka-obs/hevelius-backend/pull/120), merged
  2026-11-07). Suggested order (§7) updated. OS-12 implemented
  ([hevelius-runner #27](https://github.com/borowka-obs/hevelius-runner/pull/27)).
  OS-7 implemented
  ([backend #129](https://github.com/borowka-obs/hevelius-backend/pull/129),
  [hevelius-web #209](https://github.com/borowka-obs/hevelius-web/pull/209)):
  decided two sections (§3.1) and hard task delete (§3.3).
- **2026-12-13** — Runner side done. OS-11 findings
  ([runner #28](https://github.com/borowka-obs/hevelius-runner/pull/28)),
  OS-13 with OS-14 folded in
  ([runner #29](https://github.com/borowka-obs/hevelius-runner/pull/29)),
  OS-15 ([runner #30](https://github.com/borowka-obs/hevelius-runner/pull/30)).
  §5.6–§5.11 now say what was built where it differs from the design (the
  "As built" notes). Statistics and telemetry, including the nightly report
  draft ([#128](https://github.com/borowka-obs/hevelius-backend/pull/128)), are
  left to a separate future project (§6).

---

## 0. Current state (grounding)

A snapshot of the codebase on **2026-08-03, before any implementation**,
so reviewers don't have to re-derive it. OS-1–OS-5 have since changed several
of these points (Night Plan, project constraint columns, telescope timezone);
what shipped is recorded in §4.2–§4.4 and §7.

- **Tasks** (`tasks` table, `db/07-init.psql`): one-shot "take one image"
  requests. Relevant columns: `scope_id`, `ra`/`decl` (RA in **hours**,
  0–24; see `TaskAddRequestSchema` in `hevelius/api/schemas/__init__.py`),
  `exposure`, `filter` (free varchar, not FK'd to `filters`), `min_alt`,
  `moon_distance`, `max_moon_phase`, `max_sun_alt`, `skip_before`/`skip_after`,
  `min_interval`, `state`. States in use today: `1` NEW, `3` IN QUEUE, `6`
  DONE (per `db/03-state-table.mysql`); `2`/`4` are legacy and unused; `-1`
  DELETED / `-2` DELETED TEMPLATE / `0` TEMPLATE exist but nothing in the API
  currently sets or filters them (no `task-delete` endpoint exists — deletion
  today would have to mean setting `state=-1` via `task-update`, untested).
  `skip_before`/`skip_after`/`created`/`activated`/`performed` are naive SQL
  `timestamp` (no time zone), not `timestamptz`.

- **Projects** (`projects`, `project_subframes`, `task_projects`,
  `project_users`; `db/15…21`, `23`): a project is a fixed RA/Dec target plus
  a set of "subframes" — `(filter_id, exposure_time, goal_count, count)`
  rows. A project is "done" when every active subframe has `count >=
  goal_count`. Crucially, **projects have no observing constraints today** —
  no `min_alt`, `moon_distance`, `max_moon_phase`, `max_sun_alt`, no
  `min_interval`. Only `start_date`/`end_date` exist as coarse date bounds.
  `count` is set by the runner via absolute-value `PATCH
  /api/projects/{id}/subframes/{id}` (`hevelius/api/routes/projects.py`).
  The runner's `volumes` scan recounts the frames on disk and sends that
  total, so the number is recomputed from the files each time rather than
  incremented (§5.1).

- **Night plan** (`GET`/`POST /api/night-plan`,
  `hevelius/api/routes/tasks.py:575-673`): this is the "existing, never
  fully implemented" endpoint referenced in the request. It **only** filters
  `tasks` (projects are entirely absent), and the filter is: `scope_id`
  matches, `state IN (1,2,3)`, and `skip_before`/`skip_after` bracket the
  given date. **It does not look at `ra`/`decl` at all** — no altitude, sun,
  or moon check, so it is not actually a visibility filter, just a
  date/state filter. The web client
  (`hevelius-web/src/app/components/night-plan/`,
  `services/night-plan.service.ts`) hard-codes `defaultScopeId = 3`, has no
  date picker, and posts to `/night-plan` with just `scope_id`. The runner
  (`hevelius-runner/src/api_client.py:get_night_plan`) calls the GET variant
  and hands the result to `TaskManager.prepare_sequence_file`
  (`hevelius-runner/src/task_manager.py`), which builds a NINA-style
  sequence from a `{name, ra, dec, filters: [...], exposures: [...]}` shape
  that **does not match the actual `Task` schema** (a task has one filter
  and one exposure, not lists). Per `hevelius-runner/AGENTS.md`: *"The `run`
  automation loop is outdated and may not work — do not treat it as the main
  product path."* This confirms the whole night-plan → sequence pipeline is
  a stub, on both ends, exactly as described in the request.

- **Asteroid visibility** (`hevelius/asteroid.py`,
  `doc/asteroids.md`) is the one place real observability math already
  exists and is battle-tested against ~1M rows: a staged filter (cheap →
  expensive) — SQL magnitude pre-filter, transit-altitude check (one
  subtraction), night hour-angle overlap (trig, no frame transform), apparent
  magnitude, then a precise `astropy` `GCRS → AltAz` transform only for
  survivors. This is the pattern §4.2 below reuses (by extraction into a
  shared module, not by copy-paste).

- **Statistics** (`hevelius/stats.py`): only a sky-density histogram
  (1°×1° bins of completed, plate-solved tasks) and simple `COUNT(*) …
  GROUP BY state/user`. There is no per-night or time-series data.
  Extending that is out of scope for this plan (§6).

- **User preferences** (`db/25-user-preferences-rework.psql`,
  `hevelius/api/routes/auth_users.py`): `GET`/`PATCH /api/users/me/preferences`
  already exists and includes `default_scope` (nullable FK to
  `telescopes`). This is what the Night Plan and Observation Planning UIs
  should read for "pick the default scope."

- **Telescopes** (`telescopes` table): has `lat`/`lon`/`alt` (already used
  by asteroid visibility) and `min_dec`/`max_dec` (mount declination
  limits, currently unused by *any* visibility computation — asteroid
  visibility ignores them too). No time zone field exists.

---

## 1. Terminology and conventions (decided here, used throughout)

### 1.1 Night identity — the NINA "date − 12h" rule

A night is identified by a single calendar date, computed the same way NINA
does it:

```
night_date(scope, t) = date( to_local(t, scope.timezone) − 12h )
```

i.e. convert the instant to the telescope's local civil time, subtract 12
hours, take the date. Worked example (site in `Europe/Warsaw`, no DST
subtlety for simplicity):

| Local time | − 12h | Resulting date | Night label |
|---|---|---|---|
| 2026-08-03 22:00 | 2026-08-03 10:00 | 2026-08-03 | "night of Aug 3" |
| 2026-08-04 03:00 | 2026-08-03 15:00 | 2026-08-03 | "night of Aug 3" |
| 2026-08-04 13:00 | 2026-08-04 01:00 | 2026-08-04 | "night of Aug 4" |

Both the evening and the small-hours-of-the-morning parts of the same
observing session collapse onto one date, which is exactly the property we
want for grouping tasks and the UI by "night."

**This requires a per-telescope time zone**, which does not exist in the
schema today (see §2). NINA can get away without one because it runs on a
single PC with one system time zone; Hevelius is explicitly multi-site
("up to 10 telescopes, multiple locations"), so the same trick needs an
explicit IANA zone (e.g. `Europe/Warsaw`, `Africa/Windhoek`) per telescope
rather than the server's own local time. IANA zones are used (not a fixed
UTC offset) so DST transitions are handled correctly without extra logic.
All *astronomical* math (sunset/sunrise/altitude) stays UTC-internal via
`astropy`, exactly as `hevelius/asteroid.py` does today — the time zone is
used **only** for labeling/bucketing a night by date, never for the physics.

The *window* a `night_date` covers, for querying purposes, is
`[local(night_date 12:00), local(night_date+1 12:00))` converted to UTC.
The actual sunset/sunrise (used for the real visibility computation) is a
strict subset of that window and is computed with the existing
`_get_night_times`-style search seeded near local midnight.

### 1.2 Units — a real gotcha to design around

`tasks.ra` and `projects.ra` (via the `objects` catalog it's resolved from,
see `hevelius/catalogs.py`'s `ra_hours` parameter) are stored in **hours**
(`0–24`), matching `TaskAddRequestSchema`'s
`validate.Range(min=0.0, max=24.0)`. Meanwhile `hevelius/asteroid.py` and
`he_solved_ra` (plate-solve results) work in **degrees** (`0–360`). Any
shared visibility code must convert at the boundary (`ra_deg = ra_hours *
15`) and this needs a unit test guarding it — mixing them up silently
mis-places every target by a factor of 15, not an out-of-range error you'd
notice immediately.

### 1.3 Naming

Settled, not up for further debate: **"Observation Planning" and "Night
Plan"** stay as-is (already load-bearing in route names and client code
across all three repos), and **"runner"** is the one formal name for the
observatory-side software — matches the repo, CLI, and its own docs
already. "Agent" stays fine as an informal word in prose (§5's title keeps
it only because that's how the original request phrased the section), but
it's not a second proper noun in code, config, or API docs.

---

## 2. Data model changes

| Table | Change | Why |
|---|---|---|
| `telescopes` | `+ timezone varchar(64) NOT NULL DEFAULT 'UTC'` (IANA name) | Night-date labeling (§1.1); required once sites span time zones. **Done**: deployed (PR #115) and existing rows backfilled by hand with real per-site values in production. |
| `projects` | `+ min_alt float`, `+ moon_distance float`, `+ max_moon_phase int`, `+ max_sun_alt int`, `+ min_interval int` (all nullable) | Mirrors the same columns on `tasks` so both can go through one visibility engine (§4.2). Today projects have **no** observing constraints at all. |
| `projects`, `tasks` | `+ priority int NOT NULL DEFAULT 0` | *Recommended, not required.* Night Plan and Observation Planning both need *some* ordering signal beyond "visible y/n"; see §8 "no ordering/priority field" for why this is flagged separately rather than assumed. |
| `tasks` | `skip_before`, `skip_after`, `created`, `activated`, `performed` : `timestamp` → `timestamptz` | These are naive today (§0). Fine as long as everything writing them is disciplined about UTC, but that's an invariant enforced by convention only, not the type system — a real footgun across multi-timezone sites. Values are assumed already UTC; migration is a type change, not a value change. |

Shipped as schema v26 (`db/26-os2-scheduler-data-model.psql`, PR #115). No
further schema changes are planned: the `observation_events` and telemetry
tables this section used to list were cut on 2026-11-07 (§6).

---

## 3. Component 1 — Observation Planning

**Goal** (from the request): a UI showing the full backlog — every
task and project — with the ability to edit it. "100s, maybe 1000s of
tasks, 10 or more projects."

### 3.1 Unified list — recommended approach

The request asks for a UI showing "a unified list of tasks and projects."
Given the stated scale (tasks: hundreds–thousands; projects: ~10), I'd
**merge on the frontend, not the backend**:

- Projects: fetch the whole list in one call (existing `GET /api/projects`,
  default page size already 100, ≫ 10-ish projects per scope) — no
  pagination concern.
- Tasks: keep using the existing paginated/filtered/sorted `GET /api/tasks`
  unchanged.
- The Angular component interleaves them for display (e.g., projects
  pinned as their own rows/section, or a real merge-sort client-side since
  project count is trivially small).

The alternative — a single backend endpoint that `UNION`s two
structurally-different row shapes (a task row vs. a project-with-subframes
row) into one polymorphic schema — is more backend machinery for a merge
that's cheap to do client-side at this cardinality, and it forces an
awkward "lowest common denominator" response shape. I'd only reconsider
this if project counts grow far past "10 or more," which the request's own
numbers don't suggest. **This is a judgment call, flagged explicitly for
review** — if the desired UX is a single sortable-by-RA table interleaving
both types row-by-row (not two sections), the client-side merge still
works, it just does the interleave in JS instead of SQL.

**Decided (2026-12-12): two sections**, projects above tasks. Tasks are
paginated server-side, so one interleaved table would only sort within a page.
Implemented in OS-7.

### 3.2 Backend additions (small)

- `projects` list/detail: add a computed `subframes_remaining` /
  `is_complete` field (derivable from existing `count`/`goal_count`, no
  schema change) so the UI doesn't have to recompute completion client-side
  per subframe.
- Wire `priority` (§2) into `task-add`/`task-update`/`tasks` list
  sort options, and into `ProjectCreateSchema`/`ProjectUpdateSchema`, if
  adopted.
- No change needed to the core CRUD — `task-add`, `task-update`,
  `task-get`, `/tasks`, `/projects*` already cover it.

### 3.3 Web UI

- Rework the existing `tasks` + `projects-list` components into one
  "Observation Planning" screen (nav grouping), sections for tasks and
  projects as above, filters (scope, user, state/completion, object name),
  existing `MatTableModule`/`MatSort`/`MatPaginator` pattern reused.
- Task deletion: there is currently no delete path (§0). Decide during
  implementation whether "delete" means a hard DB delete or `state=-1`
  (soft delete) — the `states` table already has a `-1 DELETED` row that
  nothing currently uses. **Decided (2026-12-12): hard delete**, via a new
  `POST /api/task-delete`
  ([backend #129](https://github.com/borowka-obs/hevelius-backend/pull/129)).

---

## 4. Component 2 — Night Plan

**Goal**: read-only (mostly), telescope+date parameterized, used by both
the web client and the runner; "multiple discriminating factors,"
"expensive checks" solved the way `hevelius asteroid visible` does it.

### 4.1 Remove the leftover

`hevelius/api/routes/tasks.py:_get_night_plan` (lines ~595–673) is deleted
outright and replaced — it doesn't do visibility filtering at all (§0), so
there's nothing worth preserving. It moves out of `tasks.py` into its own
`hevelius/api/routes/night_plan.py` (that file's docstring literally says
"Task, night-plan, and version API routes" — three unrelated concerns in
one file; splitting it is a small, uncontroversial cleanup while we're in
there). `NightPlanRequestSchema`/response schemas get replaced with the
richer shape in §4.4. `tests/test_api.py`'s existing
`test_night_plan_*` tests (lines 596–813) get rewritten for the new
contract — they currently assert the old date/state-only behavior.

The web `NightPlanComponent`/`NightPlanService` (§0) get rewritten against
the new contract: real telescope selector (default from
`users/me/preferences.default_scope`, per the request — "honour the user
preferences... but the API must allow using any scope," which the query
param already does since `scope_id` stays a required, explicit parameter,
independent of any user's preference), a date picker, and rendering of the
visibility metadata below.

The runner-side leftover (`TaskManager`/`prepare_sequence_file`, the `run`
loop) is **not touched in this session** (out of scope, per the request)
but is flagged here for the record: it's dead/mismatched code per the
runner's own `AGENTS.md`, and will need a rewrite against the contract in
§4.4/§5 in a future runner-focused session.

### 4.2 Shared observability engine

Extract the reusable astronomy primitives out of `hevelius/asteroid.py`
into `hevelius/night.py` (pure refactor, no behavior change for the
asteroid feature — same functions, just importable elsewhere):

- `get_night_times(location, obs_time) -> (sunset, sunrise)` (was
  `_get_night_times`)
- `moon_rise_set(location, night_start, night_end)`
- `moon_separation_deg(ra_deg, dec_deg, time, location)`
- `moon_illumination_pct(time)`
- `sun_altitude_deg(time, location)`
- `transit_altitude_deg(dec_deg, lat_deg)` — `90 − |lat − dec|`
- `ha_window_visible(ra_deg, dec_deg, lat_deg, lst_mid_deg, night_half_h, alt_min_deg)`
  (was `_night_visible`)

Then a new `hevelius/observability.py` with the actual staged pipeline,
operating on generic `(ra_deg, dec_deg, constraints)` — deliberately
**not** task/project-specific, so both this and (optionally, later) an
`asteroid`-style CLI command for tasks/projects can share it:

```
Stage 0 (SQL, cheap, big rejection rate):
  scope_id match; state IN (1,3) for tasks / active+incomplete subframes
  for projects; decl within telescope.min_dec/max_dec; date window
  (skip_before/skip_after, or start_date/end_date) brackets the night;
  for project subframes, filter_id must be in telescope_filters for scope.

Stage 1 (one subtraction, per item):
  alt_max = 90 - |lat - dec|; reject if below the item's effective min_alt.

Stage 2 (trig, no frame transform):
  night hour-angle overlap — does the object spend any time above
  min_alt during the *actual* sunset->sunrise window (not the item's own
  sun-altitude constraint yet)?

Stage 3 (representative-moment check, survivors only):
  pick a check time = transit time if it falls inside the night window,
  else astronomical midnight (mirrors asteroid.py's transit-refinement
  logic). At that moment: sun altitude vs item's max_sun_alt, moon
  separation vs item's moon_distance, moon illumination vs
  item's max_moon_phase.

Stage 4 (precise AltAz, survivors only):
  real astropy GCRS->AltAz transform to confirm altitude/azimuth for the
  response payload.
```

**As implemented in OS-3** (PR #118): Stage 0 lives in the *caller*, not
inside `hevelius/observability.py` — it's inherently table-specific (tasks
vs. projects need different `WHERE` clauses) and doesn't generalize the
way stages 1–4 do. `observability.py` exports the generic
`(ra_deg, dec_deg, constraints)` pipeline for stages 1–4 only; OS-4 does
its own SQL pre-filtering before calling into it per surviving row.

At the scale involved (thousands of tasks + tens of project-subframe rows
per scope — nowhere near the ~1M-row asteroid catalogue), raw performance
of a full 4-stage pass per request is not a real concern; the staged
structure is adopted for **consistency and correctness discipline** (cheap
filters first, exact math only for survivors, one shared place all the
sun/moon/altitude formulas live) rather than because a naive approach would
be too slow. No caching layer in v1 — computed on demand, so a task edited
five minutes before the runner asks is reflected immediately; revisit only
if profiling says otherwise.

**Scoping note**: v1 answers "is this doable at some point tonight, and
roughly when" (one representative check moment), not "what is the full
valid start/end interval." A full interval sweep is a natural v1.1
enhancement once real sequencing needs it (§8).

### 4.3 A concrete, valuable addition: explain mode

**Implemented** in
[PR #119](https://github.com/borowka-obs/hevelius-backend/pull/119)
(merged), matching the plan below almost exactly. Without a way to see
*why* something didn't make the cut, users will file confused bug reports
every time a target silently doesn't show up. `?explain=true`: the
response includes an `excluded` list alongside `items`, each tagged with a
reason code — as shipped:

`wrong_state`, `outside_date_window`, `outside_mount_dec_range`,
`filter_not_on_scope`, `already_complete`, `missing_coordinates`,
`below_min_altitude`, `sun_too_high`, `moon_too_close`,
`moon_phase_too_bright`.

Two differences from the original list above, both deliberate calls made
during implementation, not oversights: **`missing_coordinates`** was
added (`ra`/`decl` are nullable on both `tasks` and `projects`, and such a
target can't be checked at all), and **`min_interval_not_elapsed` is not
raised** — nothing records *when* a target was last shot precisely enough to
measure an interval since (the event log that would have, OS-8, was cut, §6),
so rather than fake the check it's left unimplemented; whether `min_interval`
should be enforced at all is an open question (§8). DONE tasks are deliberately excluded even from
`explain=true` — nobody asks why a finished task isn't in tonight's plan,
and on a real archive they'd drown out everything worth reading.

### 4.4 API

**Implemented** in PR #119. `GET`/`POST /api/night-plan` (both verbs kept,
matching the existing GET+POST-for-the-same-semantics pattern already used
elsewhere in this codebase, e.g. `TasksResource`):

Query/body: `scope_id` (required, always explicit — the "API must allow
any scope" requirement), `date` (optional, default = current night per
§1.1 using the scope's own time zone), `user_id` (optional filter, kept
for parity with the old endpoint), `explain` (optional bool), and one
addition beyond the original plan — **`strategy`** (optional, default
`priority`):

| `strategy` | Ordering |
|---|---|
| `priority` (default) | `priority` descending, tasks before projects, newest id first — what the old endpoint always returned, so existing callers see no change unless they opt in |
| `setting_first` | Sky order: targets about to set come before ones still climbing, using each target's transit-time offset from the night's own midpoint (the value `hevelius/observability.py` already computes to pick its check moment, now public as `transit_offset_h`). A westerly object left for later is simply gone; an easterly one only gets better — so this order fits the most targets into one night. Correctly handles the wrap at the anti-meridian rather than breaking at raw RA 0h/24h, which would cut the sky in the wrong place on most nights. |

Unknown telescope → 404; telescope with no `lat`/`lon` or an invalid time
zone → 400 with a reason; unknown `strategy` → 422.

```jsonc
{
  "scope_id": 3,
  "night_date": "2026-08-03",
  "night_start_utc": "2026-08-03T19:42:00Z",   // sunset
  "night_end_utc":   "2026-08-04T04:58:00Z",   // sunrise
  "moonrise_utc": "...", "moonset_utc": "...", "moon_illumination_pct": 12,
  "generated_at": "2026-08-03T18:00:11Z",
  "strategy": "priority",
  "items": [
    {
      "kind": "task",
      "task": { /* existing Task schema */ },
      "visibility": {
        "check_time_utc": "2026-08-03T23:10:00Z",
        "altitude_deg": 47.2, "azimuth_deg": 210.1,
        "moon_separation_deg": 55.3, "sun_altitude_deg": -18.4
      }
    },
    {
      "kind": "project",
      "project": { /* Project schema, subframes filtered to pending ones only */ },
      "visibility": { /* same shape */ }
    }
  ],
  "excluded": [ /* only present when explain=true */
    { "kind": "task", "task_id": 512, "reason": "moon_too_close" }
  ]
}
```

**Breaking change from the old endpoint**: the response is no longer a
bare `{"tasks": [...]}` list. OS-5 (web) and OS-12 (runner) are written
against the old shape and need updating in their own repos against this
one — expected and sequenced, not a surprise.

CLI counterpart shipped in the same PR: `hevelius night-plan show --scope
ID [--date] [--user-id] [--strategy] [--explain]`, matching the existing
convention that most API features have a CLI twin (`asteroid visible`,
`asteroid show --telescope`) — the fastest way to answer "why isn't my
target in tonight's plan" without going through the UI.

**Bug fix along the way, worth knowing about**: sunset/sunrise search now
has a second entry point, `hevelius.night.night_window()`, anchored at the
site's own *local* noon rather than 12:00 UTC. The old anchor
(`get_night_times()`, kept unchanged and still used by asteroid
visibility, so no behavior change there) would lock onto the wrong evening
entirely at a site near UTC+12. Anything using night boundaries going
forward should reach for `night_window()`, not `get_night_times()`.

**Flagged during implementation, not addressed**: with no reachable IERS
server, `astropy` retries the download on *every* coordinate transform,
turning a ~30ms visibility check into ~8s. Harmless with network access
(the table ends up cached), but would be felt by a fully offline
observatory deployment. `night._configure_iers_for_planning()` (OS-3)
would be the place to also stop retrying after one failure — left alone
as a possible future OS-3 follow-up, not part of this task.

---

## 5. Component 3 — Runner support

Runner-side implementation is in scope (since 2026-08-04). §5.6 onward is the
design, including the sequence-generation problem flagged as the hard part.

### 5.1–5.4 Removed: the execution event log

These four subsections proposed an `observation_events` table, a
`POST /api/observation-events` endpoint, subframe counts derived from it, and
idempotency keys for it. **Cut on 2026-11-07**, together with statistics (§6),
which was the main reason for it. The full text is in git history:
`git show 593137c:doc/observation-scheduler-plan.md`. Numbering from §5.5
onward is unchanged on purpose — GitHub issues cite §5.7, §5.8 and §5.9.

Reporting stays on the **existing** endpoints: `task-update` (`state=6` plus
`imagename`) for tasks, and the subframe `PATCH` for projects.

One correction to the reasoning behind the original proposal, made after
reading the runner code more closely. It argued that the absolute-count
`PATCH` is racy and can silently corrupt a count after a crash. That
overstated it: the runner's `volumes` scan (`src/cmd_volumes.py`) recounts the
frames *on disk* per project, filter and exposure and sends that total, so the
count is recomputed from the files every time and heals itself. The disk is
the source of truth, which is a sound design. What genuinely goes missing
without an event log is *history* — when a frame was taken, by which run, with
what quality — and anything that needs it (per-night statistics, enforcing
`min_interval`). Both are out of scope.

### 5.5 Explicitly flagged, not solved here

- **Failure semantics**: with no event log there is no `failed` record. A
  capture that doesn't yield a usable frame simply leaves the task in state
  `1`/`3` (so it reappears in the next Night Plan) and the project subframe
  count short (so it stays pending) — which is the behavior we want, for
  free. Still undecided: whether a task that fails *repeatedly* should be set
  aside rather than retried every night. That needs sign-off from whoever
  runs the observatories; it's a behavioral decision, not a schema one.
- **Auth for unattended operation**: the runner logs in with a real human
  username/password (`APIClient.login`). Workable, but a human-owned
  password used by a 24/7 unattended process is an operational smell
  (rotation, "whose account is this," blast radius on compromise). A
  per-telescope API key/service-account is a reasonable future hardening
  step — not blocking a first version, but worth deciding before "no
  manual actions" is taken literally.
- **Runner liveness**: not part of the requested components, but
  directly relevant to "long term goal: no manual actions" — the backend
  currently has no idea whether a runner is online, stuck, or has been
  silent for six hours. A lightweight heartbeat
  (`POST /api/scopes/{id}/heartbeat` or similar) is worth a line item in
  whatever session actually builds runner automation. **Still open after
  OS-15:** the runner keeps a per-night record on the observatory PC (§5.11),
  but the backend still doesn't hear about runner liveness or night outcomes.

### 5.6 Runner architecture — what's already there, what's actually broken

`hevelius-runner` already has the right shape for this, once its two stub
pieces are replaced — it doesn't need a rebuild:

- **`NINAController`** (`src/nina_controller.py`) launches NINA as
  `nina.exe -s <sequence_path>` and monitors the process tree. That matches
  a "hand NINA one sequence file, let its own Advanced Sequencer execute
  the whole night" model — which is also the model recommended below
  (§5.9), for the same reason NINA already owns meridian flips, autofocus,
  guiding, and (if configured) safety-monitor/weather stops: those are
  mature, hardware-tested behaviors inside NINA that Hevelius has no
  business reimplementing.
- **`FileMonitor`** (`src/file_monitor.py`) already watches configured
  volumes for new FITS/XISF files via `watchdog`, calls back per file, and
  can catch up on pre-existing files on startup (`process_existing_files`).
  Alongside it, the `volumes` scan (`src/cmd_volumes.py`) already matches
  captured frames to tasks and project subframes and syncs them to the
  server — `task_update`/`task_add` for tasks, a subframe `PATCH` with the
  recounted total for projects (creating the subframe if none matches). So
  the reporting loop exists today, in batch form (§5.10).
- **What's actually broken**: `TaskManager.prepare_sequence_file` (§0)
  builds a JSON shape (`Targets: [{Filters: [...], Exposures: [...]}]`)
  that matches neither the real `Task`/`Project` schema nor NINA's actual
  Advanced Sequencer file format — it's replaced outright, not patched
  (§5.9). And `APIClient.get_night_plan` still reads `response_json["tasks"]`,
  which no longer exists since OS-4 changed the response shape (§4.4); that
  only goes unnoticed because the `run` loop calling it was already
  non-functional. OS-12 replaces it.
- **What's unverified**: the `-s` CLI flag and the assumption that a
  loaded sequence starts executing unattended (vs. loading into the UI for
  a human to press play) are both asserted by existing code, not confirmed
  against a real NINA install. Confirming this is cheap and blocking —
  see §5.7.

**As built:** the broken pieces are gone. `TaskManager.prepare_sequence_file`
was replaced by the skeleton-based generator (`src/nina_sequence.py`, OS-13),
`get_night_plan` reads the OS-4 shape (OS-12), and the `-s`-only start was
replaced by `NinaLauncher` (`src/nina_controller.py`), which starts
`NINA.exe -p <profile> -s <file> -r -x` and follows NINA's log. `FileMonitor`
is not used by the night: frames are found from NINA's log instead (§5.10).

### 5.7 First step: an empirical NINA integration spike (before writing the generator)

NINA's Advanced Sequencer `.json` format is an internal, versioned
serialization of a live object tree (`$type`-tagged for .NET
deserialization), not a stable published API, and it can be influenced by
which plugins are installed. I have reasonable *conceptual* confidence in
its shape (a root container holding Start/Targets/End sections; each
target is its own sub-container with its coordinates and a set of
switch-filter/loop/expose instructions) but not confidence in exact class
names or field names from memory — and asserting fabricated specifics here
would be worse than admitting the gap. The fix is cheap: a short, timeboxed
spike against a real NINA install (one representative telescope profile is
enough to start) that answers, empirically:

1. Build one target with a couple of filters/exposures/loops in NINA's own
   Advanced Sequencer UI, export it, and read the resulting JSON — this
   becomes the literal template §5.9 clones from, so its exact schema
   doesn't need to be reverse-derived from documentation at all.
2. Does `nina.exe -s <path>` actually auto-start execution, or only load
   the sequence for a human to press play? (There is reportedly a
   profile-level "auto start sequence" option — confirm it, and confirm
   the CLI flag name/behavior against the actual installed NINA version,
   not older docs.)
3. Does the target's `Name`/`TargetName` field flow through into the
   captured FITS `OBJECT` header and into the default filename pattern
   (`$$TARGETNAME$$`)? This is the carrier §5.9's identifier scheme relies
   on.
4. What altitude/time-gating condition types are available on a target
   container (needed for §5.9's per-target visibility window), and do they
   behave as "skip if not currently valid" or "block until valid"?

This is **OS-11** below — small, and everything else in this section
should treat its findings as authoritative over anything asserted here.

**As found** (runner `doc/nina-integration.md`, NINA 3.2.0.9001):

1. The sequence format was taken from NINA-saved files; the runner never
   builds a tree from scratch.
2. `-s <file>` alone only **loads** the sequence. Unattended start needs
   `-p <profile id> -s <file> -r -x` (run, then exit), with no other NINA
   running (a second NINA can't take the profile and drops the sequence).
3. The target name reaches the FITS `OBJECT` header and, through
   `$$TARGETNAME$$` in the profile's file pattern, the folder and file names.
4. Conditions **skip** a target that isn't valid when it starts (they don't
   wait); a condition that stays true loops the target. *Wait for…*
   instructions are the ones that block.

### 5.8 Night plan consumption

Unremarkable by comparison: the runner polls `GET /api/night-plan` (§4.4)
for its configured `scope_id`, on a schedule (e.g. once at dusk to build
the night's sequence, per §5.9's "static per-night snapshot" v1 scoping —
see the tradeoff called out there) rather than continuously. Response is
cached locally so a transient network blip doesn't stall sequence
generation. This is **OS-12**.

**As built:** `night-plan` command and a per-night cache
(`paths.night_plan_cache_dir`, 14 days kept). The plan is fetched once in the
afternoon (for sunset and sunrise) and again when the night starts (§5.11).

### 5.9 NINA Advanced Sequencer generation — the hard part

The recommended approach is **template cloning, not schema generation
from scratch**: don't try to hand-build a valid Advanced Sequencer tree
from a reverse-derived schema (fragile against NINA version drift, and per
§5.7, not something to assert exact specifics about from memory anyway).
Instead:

1. **A human observatory operator builds and exports one real template per
   telescope profile**, in NINA's own UI, containing exactly one example
   target with the switch-filter/loop/expose instructions they want (their
   real autofocus triggers, meridian-flip settings, guiding start, dither
   behavior, safety-monitor wiring — all of it already correctly
   configured for that specific hardware, because a human who runs that
   telescope built it and can see it execute correctly before it's ever
   templated). This sidesteps Hevelius needing to know or encode any
   hardware-specific NINA behavior at all.
2. **The runner treats that exported JSON as an opaque tree it walks
   generically**, locating only a small number of known nodes by `$type`
   suffix and a naming convention (the operator names the one example
   target something recognizable, e.g. `__HEVELIUS_TEMPLATE__`):
   - the single template target container → **cloned once per Night Plan
     item** for the night (tasks and projects alike);
   - within each clone, the **target's name/coordinates/rotation** →
     overwritten with the real values;
   - the **target's name specifically encodes a stable identifier**
     (`HEV-T512` for task 512, `HEV-P42-S7` for project 42 / subframe 7)
     rather than the free-text object name — per §5.7 item 3, this is what
     flows into the FITS `OBJECT` header and default filename, and it's
     what makes §5.10's correlation step a direct parse instead of fuzzy
     name matching (today's `task-find-by-filename` approach, kept as a
     fallback for older data, not the primary path going forward);
   - the **per-filter switch/loop/expose block inside the template target**
     → cloned once per relevant filter: once for a task (its one filter,
     count 1), or once per pending subframe for a project (each
     subframe's filter, exposure time, and `goal_count − count` remaining
     iterations) — a project with three incomplete subframes produces
     three of these blocks inside its one cloned target container;
   - a **per-target altitude/time condition** (§5.7 item 4) set from the
     Night Plan response's own visibility metadata (§4.4 — `check_time_utc`
     and the underlying rise/set window), so NINA only actually attempts a
     target during the window Hevelius already computed as valid, rather
     than duplicating that visibility logic inside the sequence itself.
   - target containers ordered by `priority` (OS-2/OS-6) descending, so if
     the night doesn't have room for everything, higher-priority items are
     attempted first.
3. Generic tree substitution, sketched (not literal — the real node-finding
   predicate depends on §5.7's findings):
   ```
   template = load_json(template_path)
   target_template = find_node(template, name == "__HEVELIUS_TEMPLATE__")
   for item in night_plan.items (ordered by priority desc):
       clone = deepcopy(target_template)
       set_target_fields(clone, name=identifier_for(item), ra=..., dec=..., rotation=...)
       set_visibility_condition(clone, item.visibility)
       exposure_template = find_node(clone, type_suffix == "SmartExposure")  # or equivalent
       replace_with(clone, [exposure_template.clone_for(filter, exposure_s, count)
                             for filter, exposure_s, count in exposure_blocks_for(item)])
       insert_into(targets_container, clone)
   write_json(output_sequence_path, template)
   ```
   This keeps the generator's surface area small and testable — it doesn't
   need to understand or reconstruct NINA's full grammar, only locate and
   patch a handful of known leaf fields inside a tree it never has to fully
   model. This is **OS-13**, and it depends on §5.7's findings (OS-11) landing
   first — writing this against guessed field names would very likely need
   a rewrite once the real template is in hand.

**Scoping decision, stated explicitly**: v1 generates one static sequence
per telescope per night (built once, e.g. at dusk, from that moment's
Night Plan) rather than live-editing a running NINA sequence when the plan
changes mid-evening (a new task added at 11pm doesn't retroactively appear
in an already-generated, already-running sequence). This is a real
limitation against "no manual actions," but re-editing a *running* NINA
sequence via its Advanced API is a materially harder and less-verified
problem than generating a fresh file before NINA starts — worth revisiting
as a v2 enhancement once §5.7's spike clarifies what the Advanced API
plugin actually supports for live sequence mutation, rather than guessing
now.

**As built (OS-13)**, the same idea with these differences:

- **One skeleton per site** (`nina.skeleton_sequence`), saved from NINA by the
  observatory owner: its Start and End areas are kept as they are, and the
  **first target** in its Targets area is the template, so no
  `__HEVELIUS_TEMPLATE__` name is needed.
- **Target names** are `<name> HEV-T<task_id>` / `<name> HEV-P<project_id>`
  (e.g. `omega centauri HEV-P2`): readable, one folder per project across
  nights, and the `HEV-` id at the end is what the runner parses.
- **A project is one target** with one exposure block per pending subframe
  (`goal_count − count` frames), not one target per subframe: one slew and
  centring instead of one per filter. The subframe is recovered from the
  frame's filter and exposure time, so `HEV-P42-S7` was dropped.
- **No generated time condition.** Each copy keeps the template target's own
  conditions (Hakos: above horizon +15°, Sun below −18°, safety monitor) and
  gets *Loop For Iterations* = 1, so it runs once and is skipped or stopped
  when it isn't observable. The plan's `check_time_utc` is not turned into a
  NINA condition.
- **Order** is the plan's order (`strategy`, §4.4).
- Filters must match the NINA profile's filter wheel names exactly; items in
  other filters are left out and listed.

### 5.10 Execution correlation & reporting (rescoped, small)

Originally: parse the `HEV-…` identifier out of each new FITS file and
`POST /api/observation-events`. With the event log cut, **reporting is the
existing `volumes` reconciliation** (§5.6), which already matches frames to
tasks and projects and syncs the result through `task-update` and the
subframe `PATCH`. What remains is making the frames the generated sequence
produces *matchable by it*:

- If OS-11 shows the target name reaches the FITS `OBJECT` header and the
  filename (§5.7 item 3), teach the matcher to recognize the `HEV-T512` /
  `HEV-P42-S7` identifiers from §5.9 — a direct parse instead of the fuzzy
  name / `regexps` matching it uses today.
- If the identifier doesn't survive, name the NINA targets with the task or
  project name the matcher already understands, and drop the `HEV-` scheme.
- Run the reconciliation when the night's sequence ends (§5.11) rather than
  building a per-file, real-time reporter.

Either way it is a small change on top of OS-13, not a task of its own.
**OS-14** keeps its number as "rescoped"; whether it survives as a separate
item should be decided after OS-11.

**As built (folded into OS-13):** the identifier survives (§5.7), so both
happened. While NINA runs, the runner follows NINA's log and reports each
target's frames **as the target finishes**: a task gets `imagename` and
state 6 through `task-update`, a project subframe its `count` raised by the
frames taken (subframe `PATCH`). NINA saves images in the background, so the
last frames are reported after NINA exits. `nina report <log>` replays a log
after a runner crash, and `volumes --tasks --projects` matches `HEV-T…` /
`HEV-P…` names directly, so a later rescan recounts from disk.

### 5.11 Process lifecycle & scheduling

Ties §5.8–§5.10 together into the thing that actually runs unattended each
night: at a configured time before sunset (or driven by the Night Plan's
own `night_start_utc`, §4.4), fetch the plan (OS-12), generate the sequence
(OS-13), launch NINA via the existing `NINAController` (confirmed, not
assumed, per §5.7), and when the sequence ends run the `volumes`
reconciliation so the night's frames are reported (OS-14). New behavior the
current `NINAController` doesn't have: detect NINA exiting **before** the
sequence's expected end (crash, hardware fault, a weather closure NINA's own
safety monitor already handled correctly) and record a partial-night outcome
rather than assuming full completion or, worse, blindly relaunching NINA
into a crash loop. This is **OS-15**; the §5.5 heartbeat idea is where that
outcome would be surfaced if it is ever built.

**As built (OS-15):** `run` (or `run --once` from Windows Task Scheduler)
fetches the plan, waits until its `night_start_utc` (sunset) plus
`run.start_after_sunset` minutes, fetches the plan again, writes the sequence,
runs the `before_sequence` hook, NINA, the per-target reporting and the
`after_sequence` hook. Darkness is left to the skeleton: its Start area has
*Wait if Sun Altitude* (−18°), because a target started in twilight would be
skipped by its Sun condition rather than wait (§5.7). NINA that never starts
the sequence is retried a few times; NINA that quits early is **not**
restarted that night. Each attempt is added to a night record on the
observatory PC (`output/night-<date>-scope<id>.json`: `finished`,
`ended_early`, `not_started`, `nothing_to_observe`, `missed`, `interrupted`,
with times and frames per target), which also stops a restarted runner from
running a night twice. Every step is also a command of its own (`night-plan`,
`nina sequence`, `nina run`, `nina report`, `volumes`); the runner's
`doc/night-operation.md` describes the night both ways.

---

## 6. Out of scope: statistics, telemetry, Grafana

**Cut on 2026-11-07.** Three things this plan used to cover are no longer
part of the feature. They are a goal for a **separate future project**, with
its own plan; this plan is complete without them. The nightly observatory
report draft ([#128](https://github.com/borowka-obs/hevelius-backend/pull/128))
belongs there too.

| Was | Task | Status |
|---|---|---|
| `observation_events` execution log (`POST /api/observation-events`, subframe counts derived from it) | OS-8 | Removed. Its main purpose was feeding statistics; reporting works through existing endpoints (§5.1–5.4). |
| Statistics API (per-night observing time, tasks vs. projects) | OS-9 | Out of scope. |
| External telemetry (weather, roof state, sensor temperatures, ASCOM state), TimescaleDB, Grafana dashboards and exports | OS-10 | Out of scope. |

None of it had been built, so there is nothing to remove from any codebase.
The numbers OS-8, OS-9 and OS-10 are retired, not reused.

**Where the design went.** The full analysis — event-log schema, the
Postgres vs. InfluxDB / Prometheus / TimescaleDB comparison and its
recommendation (plain Postgres for the event table, TimescaleDB on the same
instance for telemetry, Grafana's native Postgres data source), the telemetry
table sketches and ingestion payloads — stays in git history at commit
`593137c`: `git show 593137c:doc/observation-scheduler-plan.md` (§5.1–5.4,
§6 and the two appendices). Start there if any of it returns.

**Issues that already existed and are untouched by this plan:**
`hevelius-backend#78` "Scope, project statistics", `hevelius-web#122`
"Statistics" and `hevelius-backend#103` "Telescope state reporting". They are
the natural home for this work if it comes back.

**What the cut changes elsewhere in the plan**

- `night_date()` (OS-1) now has one consumer, Night Plan, instead of three.
  It is already built and still in the right place.
- `min_interval_not_elapsed` can't be implemented as planned (§4.3).
- No schema changes remain (§2).
- OS-14 shrinks to a small matching change (§5.10).

---

## 7. Task breakdown

Numbered `OS-#` ("Observation Scheduler") so each task has one stable
reference distinct from GitHub issue/PR numbers, which are per-repo and
would collide across `hevelius-backend`/`hevelius-web`/`hevelius-runner`
(this plan itself lives under PR #110 in `hevelius-backend`). Most of these
are now real GitHub issues (`OS-#` in the title as a cross-repo anchor) —
see the Issue column. Several turned out to already exist, filed by the
project owner before this plan (`backend#46`, `web#164`,
`runner#1`/`#2`) — those were updated in place (retitled, design appended)
rather than forked into duplicates, preserving their original scope notes
and any completed checklist items.

**On "is night identity a good separate task?"** — yes, worth pulling out.
The `night_date(scope, t)` rule (§1.1) is pure logic (not a schema change),
it's small and precisely testable in isolation (the worked examples in
§1.1 basically *are* the test cases), and it was meant to be called from
three places: Night Plan (OS-4), `observation_events.night_date` (OS-8) and
nightly Statistics grouping (OS-9). The latter two were cut (§6), so it now
has a single consumer, but it is built, tested and in the right place
(`hevelius/night.py`), so nothing changes. It was listed separately (OS-1)
rather than folded into the schema task (OS-2), since OS-2 is schema-only and
this is application code.

| ID | Title | Repo | Depends on | Size | Status | Issue |
|---|---|---|---|---|---|---|
| **OS-1** | Night identity (`night_date` computation) | backend | — | S | **Implemented** ([PR #116](https://github.com/borowka-obs/hevelius-backend/pull/116), merged) | backend#111 (closed) |
| **OS-2** | Data model: telescopes, projects, tasks | backend | — | M | **Implemented** ([PR #115](https://github.com/borowka-obs/hevelius-backend/pull/115), merged) | backend#112 (closed) |
| **OS-3** | Shared observability engine | backend | OS-1, OS-2 | M | **Implemented** ([PR #118](https://github.com/borowka-obs/hevelius-backend/pull/118), merged) | backend#113 (closed) |
| **OS-4** | Night Plan API rewrite | backend | OS-3 | M | **Implemented** ([PR #119](https://github.com/borowka-obs/hevelius-backend/pull/119), merged) | backend#46 (closed) |
| **OS-5** | Night Plan web UI | web | OS-4 | S–M | **Implemented** ([PR #173](https://github.com/borowka-obs/hevelius-web/pull/173), merged) | web#164 (closed) |
| **OS-6** | Observation Planning — backend additions | backend | OS-2 | S | **Implemented** ([PR #120](https://github.com/borowka-obs/hevelius-backend/pull/120), merged) | backend#114 (closed) |
| **OS-7** | Observation Planning — web UI | web | OS-6 | M–L | **Implemented** ([web PR #209](https://github.com/borowka-obs/hevelius-web/pull/209) + [backend PR #129](https://github.com/borowka-obs/hevelius-backend/pull/129), merged) | web#170 (closed) |
| **OS-8** | ~~Observation events (execution log)~~ | — | — | — | **Removed** (§6) | — |
| **OS-9** | ~~Statistics API~~ | — | — | — | **Removed** (§6) | — |
| **OS-10** | ~~Telemetry (weather / roof / sensors / ASCOM)~~ | — | — | — | **Removed** (§6) | — |
| **OS-11** | NINA integration spike (empirical verification) | runner | — | S | **Implemented** ([runner PR #28](https://github.com/borowka-obs/hevelius-runner/pull/28), merged) | runner#25 (closed) |
| **OS-12** | Runner — night plan consumption | runner | OS-4 | S | **Implemented** ([runner PR #27](https://github.com/borowka-obs/hevelius-runner/pull/27), merged) | runner#1 (closed) |
| **OS-13** | Runner — NINA Advanced Sequencer generation | runner | OS-11, OS-12 | L | **Implemented** ([runner PR #29](https://github.com/borowka-obs/hevelius-runner/pull/29), merged) | runner#2 (closed) |
| **OS-14** | Runner — execution correlation & reporting | runner | OS-13 | S | **Implemented**, folded into OS-13 ([runner PR #29](https://github.com/borowka-obs/hevelius-runner/pull/29), merged) | — |
| **OS-15** | Runner — process lifecycle & scheduling | runner | OS-11, OS-12, OS-13 | M | **Implemented** ([runner PR #30](https://github.com/borowka-obs/hevelius-runner/pull/30)) | — |

**OS-1 — Night identity (`night_date` computation). Implemented** in
[PR #116](https://github.com/borowka-obs/hevelius-backend/pull/116)
(merged): `hevelius/night.py` → `night_date(t, tz_name)`, the §1.1 rule as
a pure, `zoneinfo`-based function with no DB dependency, plus a test suite
covering the worked examples and local-noon boundary cases. This is the
same module OS-3 (shared observability engine) extends with the rest of
the night/sun/moon helpers, not a separate file to reconcile later.

**OS-2 — Data model: telescopes, projects, tasks. Implemented** in
[PR #115](https://github.com/borowka-obs/hevelius-backend/pull/115)
(merged to `master`, schema bumped to 26 —
`db/26-os2-scheduler-data-model.psql`): `telescopes.timezone`; `projects`
observing-constraint columns (`min_alt`, `moon_distance`, `max_moon_phase`,
`max_sun_alt`, `min_interval`) + `priority`; `tasks.priority`; and the
`tasks` naive-`timestamp` → `timestamptz` conversion (§2), all wired
through create/update/list/get and documented in OpenAPI, with tests.
The one loose end — the manual timezone backfill for existing telescope
rows, since it's not automatable from lat/lon reliably — is **done**:
deployed to production with real per-site IANA values set. Nothing left
outstanding from this task. The `observation_events` and telemetry
tables were deliberately **not** in this task, and were later cut altogether
(§6).

**OS-3 — Shared observability engine. Implemented** in
[PR #118](https://github.com/borowka-obs/hevelius-backend/pull/118)
(merged): `hevelius/night.py` extracted from `hevelius/asteroid.py` (pure
refactor, no behavior change for the asteroid feature) — `get_night_times`,
`moon_rise_set`, `transit_altitude_deg`, `ha_window_visible`, plus new
`sun_altitude_deg`, `moon_separation_deg`, `moon_illumination_pct` — and
`hevelius/observability.py` added with the staged pipeline, generic over
`(ra_deg, dec_deg, constraints)`. The RA hours→degrees boundary conversion
(§1.2) has its own dedicated test.

**Scoping refinement from implementation** (carries forward to OS-4): the
SQL pre-filter stage (scope match, state/date window, mount `min_dec`/
`max_dec`) stayed the **caller's** responsibility rather than living inside
`observability.py` — it's inherently table-specific (tasks vs. projects
need different `WHERE` clauses) and doesn't generalize the way the
astronomy stages do. OS-4 does its own SQL pre-filtering, then calls this
engine per surviving row, rather than delegating that stage to it.

**Also worth knowing**: implementation surfaced a real astropy pitfall in
`moon_separation_deg` — comparing a distance-less ICRS `SkyCoord` directly
against a finite-distance GCRS body via `.separation()` gave wildly wrong
results (tens of degrees) on the installed astropy version; fixed by
transforming both into the same `AltAz` frame first. Worth remembering for
any other moon-related code.

**OS-4 — Night Plan API rewrite. Implemented** in
[PR #119](https://github.com/borowka-obs/hevelius-backend/pull/119)
(merged): `hevelius/night_plan.py` (planning logic, shared by the route and
the CLI) + `hevelius/api/routes/night_plan.py`; old `_get_night_plan` stub
deleted out of `tasks.py`; `explain=true` shipped with one added reason
code and one deliberately unimplemented one (§4.3); a new `strategy`
ordering parameter not in the original plan (§4.4); `hevelius night-plan
show` CLI shipped in the same PR. 21 new tests in
`tests/test_api_night_plan.py` replace the old date/state-only tests.
**Response shape is a breaking change** from the old endpoint — OS-5 and
OS-12 (both written against the old bare `{"tasks": [...]}` shape) need
updating against the new one, exactly as sequenced.

**OS-5 — Night Plan web UI. Implemented** in
[PR #173](https://github.com/borowka-obs/hevelius-web/pull/173) (merged):
`NightPlanComponent`/`NightPlanService` rewritten against the OS-4
contract — telescope selector defaulted from
`users/me/preferences.default_scope` (falling back to the first active
telescope), date picker with a "Tonight" shortcut, visibility metadata
(max altitude, Moon separation, best time) for both tasks and projects,
explain-mode toggle. New `src/app/models/night-plan.ts` for the
request/response types. One fix beyond the brief: Night Plan is now linked
from the main menu — the route existed before but wasn't reachable from
the nav.

**OS-6 — Observation Planning: backend additions. Implemented** in
[PR #120](https://github.com/borowka-obs/hevelius-backend/pull/120) (merged
2026-11-07): computed `is_complete` / `subframes_remaining` on
every project the API returns (list, detail, create, update, and the Night
Plan's project items), from one completion rule moved to
`hevelius/projects.py` and shared with Night Plan so the numbers can't
disagree with each other. The `priority` half of this task
(`task-add` / `task-update` / `tasks` sort, project create / update) already
landed with OS-2 in #115. No schema change, no new endpoint.

**OS-7 — Observation Planning: web UI. Implemented** in
[hevelius-web PR #209](https://github.com/borowka-obs/hevelius-web/pull/209)
and [backend PR #129](https://github.com/borowka-obs/hevelius-backend/pull/129)
(both merged 2026-12-12). Both open decisions were settled: **two sections**
(projects above, tasks below; §3.1) and **hard delete** through a new
`POST /api/task-delete` (§3.3). The `/planning` screen has filters (telescope,
name, state, completion, mine only, active projects), priority by drag and
drop, and bulk priority changes for your own tasks; other bulk actions were
left out until needed.

**OS-8, OS-9, OS-10 — Removed** on 2026-11-07 (observation events,
statistics, telemetry / Grafana). See §6.

**OS-11 — NINA integration spike. Implemented** in
[hevelius-runner PR #28](https://github.com/borowka-obs/hevelius-runner/pull/28)
(merged; runner#25): findings in the runner's `doc/nina-integration.md`
(summary in §5.7), NINA-saved reference sequences in
`templates/nina-hevelius/` and the spike helper `tools/nina_os11_spike.py`.
Decided after it: the runner starts NINA itself and refuses when NINA is
already open (the Advanced API plugin is not used), one skeleton sequence
per site, the profile's file pattern is a deployment step, and two runner
hooks (`before_sequence`, `after_sequence`).

**OS-12 — Runner: night plan consumption. Implemented** in
[hevelius-runner PR #27](https://github.com/borowka-obs/hevelius-runner/pull/27)
(merged): `get_night_plan` fixed for the OS-4 response shape (`items`, not
`tasks`) and now sends `date`; each fetched plan is cached per scope and night
(`paths.night_plan_cache_dir`) with a fallback to it when the backend is
unreachable; new `night-plan` CLI command. The night is labelled by the §1.1
"local time − 12h" rule.

**OS-13 — Runner: NINA Advanced Sequencer generation. Implemented** in
[hevelius-runner PR #29](https://github.com/borowka-obs/hevelius-runner/pull/29)
(merged; runner#2): `nina sequence` writes the NINA 3.2 sequence for the
night plan from the site skeleton, `nina run` also starts NINA, follows its
log and reports per target, `nina report <log>` replays a log, `nina
profiles` lists profiles, and `doctor` checks the NINA setup. Differences
from §5.9 are listed there under "As built". `TaskManager.prepare_sequence_file`
is gone.

**OS-14 — Runner: execution correlation & reporting. Implemented, folded
into OS-13** ([runner PR #29](https://github.com/borowka-obs/hevelius-runner/pull/29)):
the `HEV-…` id survives into `OBJECT` and file names, so the runner reports
per target from NINA's log while the night runs, and `volumes` matches
`HEV-T…` / `HEV-P…` directly (§5.10).

**OS-15 — Runner: process lifecycle & scheduling. Implemented** in
[hevelius-runner PR #30](https://github.com/borowka-obs/hevelius-runner/pull/30):
`run` waits for the plan's sunset, runs the night once, retries a NINA that
won't start, doesn't restart a NINA that quit early, and records each night's
outcome locally; `run --once` for a daily Task Scheduler job. The Hakos
skeleton waits for darkness in its Start area. Details in §5.11 and in the
runner's `doc/night-operation.md`, which also gives the step-by-step
commands.

### What's left

Nothing in this plan. Not built, and not part of it:

- statistics, telemetry and the nightly report: a separate future project
  (§6);
- the open items in §5.5 (repeated-failure policy, a service account for the
  runner, a runner heartbeat) and the risks in §8 (weather awareness,
  live-editing a running sequence, cross-target scheduling, ACLs);
- a first real night at Hakos with real gear: the runner was verified with
  NINA's simulators only.

---

## 8. Risks, flaws, and omissions (the skeptical pass you asked for)

- **Two execution models, bridged not unified.** Tasks are a one-shot state
  machine; projects are an aggregate goal/count target. This plan keeps
  them structurally distinct (different backend rows, different UI
  sections) and bridges them only where it's cheap to do so: one shared
  visibility engine (§4.2) and the same reporting path (§5.10). Don't let a
  future "let's unify tasks and projects into one entity" refactor sneak
  in scope-creep — the request doesn't ask for that, and the two models
  serve genuinely different use cases (single-shot vs. accumulate-until-
  goal).
- **Schema gaps that block a "real" night plan today**: projects have no
  observing constraints, telescopes have no time zone, and the old
  night-plan endpoint doesn't even look at RA/Dec. None of this is
  optional groundwork — the night plan literally cannot be correct without
  §2.
- **`tasks` datetime columns are naive `timestamp`, not `timestamptz`** —
  a latent correctness bug once sites span time zones; low cost to fix now
  (§2), expensive to discover later as a "why did this task activate at
  the wrong time" bug report.
- **No horizon mask.** Both the existing asteroid visibility feature and
  this plan's engine treat the horizon as geometrically flat (0° altitude,
  no airmax/obstruction model). A tree, dome slit limit, or neighboring
  building can make a "visible" target actually unobservable. Worth a
  per-telescope horizon-mask feature eventually; explicitly not in this
  plan.
- **No weather/cloud awareness at all.** This is probably the single
  biggest gap relative to the stated long-term goal ("automate observations,
  no manual actions each evening"). Night Plan answers "what *could* be
  observed tonight" as a static, pre-computed list — it says nothing about
  live sky conditions at the moment of execution. Storing weather / roof /
  sensor telemetry was planned and has been cut (§6), so there is also no way
  to look back and ask "was this abort caused by clouds?". The runner is left
  relying on whatever NINA itself is configured to do (a safety monitor or
  weather-stop integration, if the observatory has wired one in). That is a
  legitimate division of labor (§5.6), but it should be a conscious choice
  verified per observatory, not an assumption.
- **Ordering is priority + per-target visibility windows, not real
  scheduling.** Night Plan (§4.2) tells you *what's possible*; §5.9's
  generator keeps the plan's order and gates each target with the
  skeleton's altitude / Sun / safety conditions, and NINA's own engine executes them — but
  none of that optimizes *across* targets (meridian-flip cost,
  filter-change cost, squeezing the most out of a night by re-ordering
  around transit times). That's a genuinely harder scheduling problem,
  deliberately not attempted here; a backend "smart sequencer" is a
  plausible future phase, not part of this plan.
- **The generated sequence is a static per-night snapshot (§5.9).** A task
  or project added mid-evening doesn't retroactively appear in an
  already-running NINA sequence; it shows up in the following night's
  generation. Live-editing a running sequence via NINA's Advanced API is a
  real possibility but a materially less-verified one — explicitly deferred
  to v2 pending §5.7's spike findings, not assumed solved.
- **NINA's Advanced Sequencer JSON format is asserted at a conceptual
  level only.** §5.9's design deliberately avoids needing an exact schema
  (clone-and-patch a real exported template rather than generate one from
  a hand-derived spec), but that's precisely *because* the exact
  `$type`/field names in this document are not to be trusted — OS-11's
  spike is a hard prerequisite for OS-13, not a nice-to-have.
- **No access control beyond a flat permission bitmask.** Any authenticated
  user can currently submit tasks/projects to any `scope_id` and read any
  telescope's night plan. Fine for one trusted team; "multiple observatory
  owners" sharing one deployment is exactly the scenario where that stops
  being fine (private allocations, who can queue time on whose telescope).
  Not blocking a first internal rollout, but decide this before opening
  the system to more than one owner.
- **Unattended auth uses a human account/password** (§5.5) — a hardening
  gap, not a blocker.
- **No idempotency anywhere in the write API** — every existing POST /
  PATCH assumes exactly-once delivery. With the event log cut, nothing new
  is added that would need it, and the calls the runner relies on
  (`task-update`, the subframe `PATCH`) are naturally idempotent in practice:
  repeating the same recounted total, or the same move to state 6, leaves the
  same result. A note, not a problem.
- **`min_interval`'s exact intended semantics are unclear.** It exists on
  `tasks` (and would be mirrored onto `projects` per §2), but nothing in
  the current codebase enforces it, and it isn't obvious from the schema
  alone whether it means "don't resurface within N seconds of last
  `performed`" or something else (e.g., variable-star cadence). Confirm the
  intended meaning with whoever actually uses it before the new engine
  starts enforcing it — better to ask than to guess and silently change
  behavior for existing tasks that set it. With the event log cut (§6), the
  only signals available to enforce it are `tasks.performed` and
  `project_subframes.last_updated`; the simplest honest answer may be to
  leave it unenforced and say so.
- **Scale check, stated explicitly so nobody over-builds**: 10 telescopes,
  thousands of tasks, tens of projects. This does not justify message
  queues, Redis caches, a second database, or a distributed scheduler. Every
  recommendation above is sized for "small self-hosted system," not
  "cloud-scale" — if a future reviewer proposes infrastructure beyond what's
  here, ask what problem it solves at *this* scale first.

---

## 9. Recap: answers to your specific questions

1. **Does the plan make sense?** Directionally yes — backlog (Planning) →
   nightly filtered subset (Night Plan) → execution + reporting (Runner) is a
   sound pipeline, and it matches how the codebase already thinks about
   tasks / projects. After the 2026-11-07 cut it is also a smaller one: no
   event log, statistics or telemetry. The schema gaps (§2) are closed; the
   concrete risks are the automation-adjacent gaps in §8 (weather, ACLs,
   unattended auth, sequencing) that this plan deliberately does not attempt
   to solve, so they don't get assumed-solved by omission.
2. **Night-date convention**: adopted NINA's "local time − 12h, take the
   date" rule exactly, detailed with a worked example in §1.1. The one
   addition beyond NINA's own approach is a per-telescope IANA time zone,
   which NINA doesn't need (single PC, single system clock) but this
   multi-site system does.
3. **Naming**: settled — "Observation Planning," "Night Plan," and
   **"runner"** stay as the formal names (§1.3).
4. **Skeptical review**: §8, in full.

