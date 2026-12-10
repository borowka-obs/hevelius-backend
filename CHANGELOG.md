# Hevelius Backend Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project versioning adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## 0.7.0 (unreleased)

- New `GET /api/tasks/{task_id}/asteroids`: lists catalogue asteroids
  (MPCORB, `asteroids` table) predicted inside a plate-solved frame, using
  the stored WCS (`he_solved_*`, `he_resx`/`he_resy`) and mid-exposure time
  (`he_obsstart` + exposure/2). Returns astrometric RA/Dec (light-time
  corrected, topocentric when the site is known), 0-based pixel x/y, HG
  apparent magnitude, distances, phase angle and sky motion. Optional
  `mag_max` and `margin_px`. Falls back to a half-diagonal cone when the
  frame has no CD matrix. New `hevelius.frame_asteroids` module.
- Fixed asteroid positions in `asteroid visible` and
  `GET /api/asteroids/{id}/visibility`: two bugs made every prediction wrong.
  (1) MPC packed epochs (e.g. `K2555` = 2025 May 5) were parsed as
  half-month designations, failed, and silently fell back to J2000, so orbits
  were propagated from the wrong epoch by ~25 years. (2) Earth's position came
  from `get_body("earth")`, which is the GCRS origin (0,0,0), so "geocentric"
  directions were really heliocentric. Both are fixed; altitudes, best times
  and magnitudes from those commands will change.

- Rewrote `GET /api/tasks/histogram` (schema v27) as a real SQL-side
  aggregation instead of fetching every matching row into Python - the old
  version (added but never wired up to the frontend) hardcoded 1° bins and
  `state=6` plate-solved frames only, and wouldn't have scaled past ~1M rows.
  It now accepts `resolution_deg` (1/2/5/10), `mode` (`all` or `completed`),
  an optional `scope_id` filter, and `include_projects` (adds a per-bucket
  distinct project count). A task's bucket is always
  `COALESCE(he_solved_ra, ra*15)`/`COALESCE(he_solved_dec, decl)` regardless
  of mode, so a task's cell never moves when switching modes. New indexes on
  `tasks.state`, `tasks.scope_id`, `tasks.he_solved_ra`/`he_solved_dec` and
  `tasks.ra`/`decl` (none existed before) keep the underlying filter cheap
  as the table grows. New generic `hevelius.sky_grid` module backs both this
  endpoint and the `hevelius task groups` CLI command.
- Rewrote `GET`/`POST /api/night-plan` (OS-4, #46) as a real visibility
  endpoint. It used to filter tasks by telescope, state and date only - it
  never looked at `ra`/`decl`, so nothing about it was actually about
  observability. It now runs every candidate through the OS-3 engine
  (mount declination limits, minimum altitude, maximum sun altitude, minimum
  moon distance, maximum moon phase) and covers **projects** as well as
  tasks, returning per-item altitude/azimuth and sun/moon geometry plus the
  night's own sunset, sunrise, moonrise, moonset and moon illumination. The
  night is identified with OS-1's `night_date()` rule in the telescope's own
  time zone, so `date` means "the night of", not "the calendar day".
  New `explain=true` mode returns everything that was left out and why
  (`wrong_state`, `outside_date_window`, `outside_mount_dec_range`,
  `filter_not_on_scope`, `already_complete`, `missing_coordinates`,
  `below_min_altitude`, `sun_too_high`, `moon_too_close`,
  `moon_phase_too_bright`) - previously there was no way to tell why a target
  didn't show up. Tasks already in the DONE state are not reported there, so
  the answer stays proportional to the backlog rather than to the archive.
  Projects carry only the subframes still to shoot whose
  filter this telescope actually has. The item order is selectable with
  `strategy`: `priority` (default, the order this endpoint has always
  produced) or `setting_first`, which runs the sky west to east so targets
  about to set come before ones still climbing - the order that fits the most
  targets into a night. It sorts on transit time relative to the night rather
  than on raw RA, so the 0h/24h wrap is handled correctly.
  The response shape changed: it is no longer a bare `{tasks: [...]}`
  list. Moved out of
  `hevelius/api/routes/tasks.py` into `hevelius/api/routes/night_plan.py`,
  with the planning logic itself in `hevelius/night_plan.py`.
- Every project the API returns (`GET /api/projects`, `GET /api/projects/{id}`,
  the create/update responses and the night plan's project items) now carries
  computed `is_complete` and `subframes_remaining` fields (OS-6, #114), so the
  Observation Planning UI can tell at a glance what is still owed instead of
  re-deriving it from `count`/`goal_count` per subframe. No schema change and
  no new endpoint. Both fields cover the *active* subframes only; a subframe
  with no `goal_count` is open-ended, so it keeps a project incomplete while
  adding 0 to the count. The definition of "complete" now lives in one place,
  `hevelius/projects.py`, which the night plan's `already_complete` test also
  uses - a project the API calls complete is exactly one the night plan skips.
- API: `POST /api/projects/{id}/subframes` no longer mirrors `count` and
  `goal_count`. They are independent on create (as they already were on PATCH):
  omitted `count` defaults to 0; omitted `goal_count` stays open-ended. Projects
  API subframe `count` also no longer falls back to `goal_count` when the DB
  value is missing - it uses 0, matching the night plan.
- Added `hevelius night-plan show --scope ID [--date YYYY-MM-DD] [--user-id ID]
  [--strategy priority|setting_first] [--explain]`, the CLI twin of the endpoint above - the quickest way to answer
  "why isn't my target in tonight's plan" without going through the web UI.
- Added `hevelius.night.night_window()`: the sunset/sunrise search anchored at
  the site's *local* noon rather than 12:00 UTC. `get_night_times()` keeps its
  existing behavior; the new function is correct at any longitude, which
  matters once telescopes are far from the Greenwich meridian.
- Added `hevelius.observability` (OS-3, observation scheduler plan): a
  generic, staged target-visibility engine operating on plain
  `(ra_deg, dec_deg, constraints)` rather than task/project rows, so it's
  reusable by both. Mirrors `hevelius asteroid visible`'s cheap-filters-first
  structure - transit-altitude check, night hour-angle overlap, a
  representative-moment sun/moon check, then a precise `astropy`
  GCRS/ICRS → AltAz confirm for survivors - and will be the engine behind
  the Night Plan rewrite (OS-4, #46). Also extracted the underlying
  astronomy primitives (`get_night_times`, `moon_rise_set`,
  `transit_altitude_deg`, `ha_window_visible`, plus new `sun_altitude_deg`,
  `moon_separation_deg`, `moon_illumination_pct`) out of
  `hevelius/asteroid.py` into `hevelius/night.py` so they're shared rather
  than asteroid-specific; no behavior change for the existing asteroid
  visibility feature.
- CLI: `hevelius telescope add`/`edit` accept `--timezone` (IANA name, e.g.
  `Europe/Warsaw`; rejected up front, before any DB write, if not a name the
  interpreter's `zoneinfo` recognizes). `telescope show`/`list` display it.
  New `hevelius telescope timezones [--filter TEXT]` lists/searches valid IANA
  names so users don't have to guess the exact spelling.
- Added `hevelius.night.night_date()` (OS-1, observation scheduler plan): computes
  the observing night for a UTC instant using the NINA "date - 12h" rule (convert
  to the site's local civil time via its IANA timezone, subtract 12 hours, take
  the date), so a night session spanning local midnight collapses onto a single
  calendar date. Pure function, no DB dependency; shared by Night Plan (OS-4),
  `observation_events.night_date` (OS-8), and nightly Statistics grouping (OS-9).
- DB: schema bumped to 26 (OS-2, observation scheduler plan): `telescopes.timezone`
  (IANA name, default `UTC`; existing rows need the real value backfilled by hand);
  `projects` gains the same observing-constraint columns `tasks` has (`min_alt`,
  `moon_distance`, `max_moon_phase`, `max_sun_alt`, `min_interval`, all nullable);
  `projects`/`tasks` gain `priority` (int, default 0); `tasks.skip_before`,
  `skip_after`, `created`, `activated`, `performed` are now `timestamptz` (values
  assumed already UTC).
- API: telescope create/update/response expose `timezone` (validated as an IANA
  name). Project create/update/response expose the new observing-constraint
  columns and `priority`. Task create/update/response expose `priority`.
  Tasks and projects lists accept `sort_by=priority`; night plan returns tasks
  ordered by `priority` DESC (then `task_id` DESC).
- API: `GET`/`PATCH /api/users/me/preferences` for favourite telescope/filter
  and task defaults. Preference row is created lazily on first access.
- DB: schema bumped to 25: `user_preferences` reworked (one row per user,
  renamed defaults/limits columns, `default_filter`/`default_scope` FKs with
  `ON DELETE SET NULL`). Existing preference rows are migrated; legacy varchar
  filter names map via `filters.short_name`.
- CLI: `hevelius db backup` accepts `--skip-tasks`, `--skip-minor-planets`,
  and `--skip-projects` (schema kept, data excluded), prints backup size and
  `pg_dump` version, removes incomplete dumps, and exits non-zero on failure.
- Bug: Fixed hevelius db migrate command - it does not throw anymore.
- CLI: `hevelius doctor` checks whether the tool starts, where the config was
  loaded from, DB connectivity and schema version (against `db/*.psql`),
  presence of and recent errors in the gunicorn access/error logs, and
  whether `jwt.secret-key`, `web.base-url`, and `smtp.*` were changed from
  their example/default values. `hevelius doctor --mail-check EMAIL` sends a
  real test email through the configured SMTP server. New `logs.path` config
  section (`HEVELIUS_LOG_PATH` env var, default `/var/log/hevelius`).
- Bug: `hevelius.config.load_config()` deep-copies its defaults now, so an
  env var override no longer leaks into later `load_config()` calls in the
  same process after the env var is unset.
- Bug: `bin/hevelius` now propagates command exit codes via `sys.exit()`
  instead of always exiting 0.
- CLI: Custom host and port are now configurable (`--host`, `--port`)

## 0.6.0 (2026-07-24)

Asteroids
- API: asteroid list/detail (`GET`/`POST /api/asteroids`, `GET /api/asteroids/{id}`),
  per-asteroid night visibility curve (`GET /api/asteroids/{id}/visibility`), and
  tag CRUD plus attach/detach endpoints. List/detail expose `name`; list accepts
  `name` filter and `sort_by=name`.
- CLI: asteroid download/load from MPCORB and bulk night visibility listing.
- CLI: `hevelius asteroid list` prints catalogue rows (default: first 100 by
  increasing MPC number) with `--sort-by` / `--sort-order` and filters for name,
  designation, number, numbered/unnumbered, H magnitude range, and tags.
- CLI: `hevelius asteroid show <query>` looks up by proper name, MPC number, or
  packed designation and prints a detailed (optionally colored) summary.
  With `--telescope` / `--telescope-id`, also prints a night altitude chart for
  that site (`--date`, `--step-minutes` optional), including sunset/sunrise and
  moonrise/moonset; chart markers are yellow while the Moon is above the horizon.
- Fix: MPCORB permanent-number unpacking (plain, letter-coded, and tilde/base-62 forms).
- CLI: `hevelius asteroid download` skips MPC when the local cache is younger than 7 days
  (prints the reason); use `--force` to re-download. Download failures are logged clearly.
- CLI: `hevelius asteroid status` reports MPCORB cache location/age and DB asteroid counters.
- CLI: `hevelius asteroid load` upserts orbital elements from the cached MPCORB file into the DB.
- DB: schema bumped to 22: asteroids data now available.
- DB: schema bumped to 23: camera rotation, camera details in the projects.
  families / NEO / PHA / etc., with list filtering by tag (`any` / `all`); asteroids
  gain optional proper `name` (from MPCORB readable designation).
- DB: schema bumped to 24: asteroid tags (`asteroid_tags`, `asteroid_tag_map`) for

SkyMap

- API: `PATCH /api/users/me` now also accepts `phone`, so users can self-edit
  firstname, lastname, phone, email, and aavso_id (previously phone was
  admin-only).
- API: self-service forgot-password flow. `POST /api/auth/forgot-password`
  looks up an account by login or email and, if found, emails a one-time
  reset link (same token mechanism as the existing admin-issued reset,
  completed via `POST /api/auth/password-reset`). The response is always a
  generic success message so the endpoint cannot be used to enumerate
  accounts. New `smtp` / `web.base-url` config sections control mail delivery
  and the link's frontend URL; without an `smtp.host` configured, the
  reset email is logged instead of sent.
- CLI: It's possible to specify default rotation for a telescope, and an image rotation for
  a project.
- API: The telescopes now have a default camera rotation. The projects now have camera rotation.
  If not specified, the default from the telescope is copied.

User details

- CLI: `hevelius user profile-edit` gained `--phone`.

Commands clean-up

- Docs: `api/openapi.yaml` now documents `PATCH /api/users/me`,
  `POST /api/users/me/password`, and `POST /api/auth/forgot-password`.
- CLI: plural list commands folded into singular noun + `list`
  (`catalog list`, `filter list`, `sensor list`, `project list`,
  `telescope list`, `user list`). Catalog object search is now
  `hevelius catalog search`.
- CLI: `hevelius data groups` renamed to `hevelius task groups`.
- CLI: `hevelius data catalog` renamed to `hevelius task search` (frame search
  only; nearby catalog object listing removed). `hevelius catalog search`
  remains the catalog object search.
- CLI: `hevelius task list` lists tasks (default: latest 100) with filters,
  sorting, and pagination footer (`--offset` / `--limit`).
- API: `GET /api/tasks/histogram` returns a sparse 1° sky density histogram of
  completed plate-solved frames (replaces CLI `hevelius data distrib`).
- CLI: removed `hevelius data` / `data distrib` (use `GET /api/tasks/histogram`).
- API: removed legacy `/histo` Plotly HTML page.
- Auth: drop legacy MD5 `pass_d` login/change support; argon2id only.
- Refactor: REST API moved to `hevelius.api` (run with `python -m hevelius.api`);
  CLI handlers under `hevelius.cli`; shared domain modules (`passwords`, `equipment`,
  `catalogs`, `asteroid`, `stats`). Removed top-level `heveliusbackend` package.

## 0.5.1 (2026-05-26)

- CLI: `hevelius catalogs` lists installed catalogs with object counts (`--sort entries|name`).
- CLI: `hevelius catalog` searches catalog objects by name, catalog, constellation,
  and optional coordinates (`--ra`/`--dec`, `--radius`, `--sort`, `--limit`).
- API: `GET /api/catalogs` lists installed catalogs with object counts (`sort=entries|name`).
- API: `GET/POST /api/catalogs/list` supports coordinate proximity search (`ra`, `decl`,
  `proximity`) and matches object `name` or `altname` when filtering by `name`.
- API: `PATCH /api/projects/{project_id}/subframes/{subframe_id}` now updates only
  the columns supplied in the body. `count` and `goal_count` are no longer mirrored,
  so the runner can bump captured-frame counts without disturbing the user-defined
  goal_count or active flag.
- API: project subframes now expose `last_updated` (UTC). The server stamps it on
  every successful PATCH so callers can detect stale rows and skip no-op writes.
- DB: Schema bumped to 21: added `project_subframes.last_updated`.
- API: project publications mechanism added.
- API: projects can be deleted.
- CLI: projects can be deleted.

## 0.5.0 (2026-04-27)

- CLI: User management implemented
- API: Argon2id password hashing implemented
- API: /api/task-find-by-filename call to attempt to find a task by its
  filename
- API: /api/tasks-filename-list paginated list of tasks with bare bones
  info (task id, filename)
- API: /api/task-add can now take optional parameters: project-id, filter-id.
  task can be in DONE state, possible to specify a filename.
- API: /api/task-update supports project_id alias, filter_id, imagename
- API: Projects now support optional `regexps`; subframes support optional `count`
  (backward-compatible with `goal_count`, defaults to 0 when omitted).
- DB: Schema bumped to 19: added `regexps` and `count` to projects.
- DB: Schema bumped to 20: added `last_updated`, `start_date`, `end_date`, `total_integration_time`
  to projects.
- DB: New catalogs available:
  - Gum (diffuse southern H-alpha nebulae)
  - RCW (H-alpha emission regions)
- Tasks list now returns usernames and telescope-id details
- Dependencies updated

## 0.4.0 (2026-03-21)

- Projects support added
  - CLI: list projects (`hevelius projects`)
  - CLI: add new project (`hevelius project add`)
  - CLI: edit existing project (`hevelius project edit`)
  - CLI: get project details (`hevelius project show`)
  - CLI: manage subframes within a project (`project subframe add/edit/remove`)
  - API: list projects (`GET /api/projects`)
  - API: get specific project (`GET /api/projects/{project_id}`)
  - API: add new project (`POST /api/projects`)
  - When adding new project, RA/dec coords are optional. If not specified, a catalog
    lookup will try to resolve them.
  - API: edit existing project (`PATCH /api/projects/{project_id}`)
  - API: add new subframes to a project (`POST /api/projects/{project_id}/subframes`)
  - API: edit or delete existing frames in a project (`PATCH/DELETE subframes`)
  - API: (`POST /api/task-update`) now accepts optional project_ids
  - API: (`POST /api/task-add`) now accepts optional projects_ids
  - API: (`DELETE /api/projects/{project_id}/tasks/{task_id}`) can now remove a task from a project.
  - CLI: (`hevelius project task-remove <project_id> <task_id>`) can now remove a task from a project.
- Project statistics added
  - API: (`GET /api/projects/{project_id}/stats`) added, it lists total tasks, number of incomplete and
    complete tasks.
  - CLI: (`hevelius project stats <project_id>`) added, shows statistics for a project.
- Filters support added
  - CLI: list filters (`hevelius filters`)
  - CLI: add, edit filters (`hevelius filter`)
  - API: GET /api/filters
  - CLI: added --active-only for filters (omits inactive filters)
- Sensors support added
  - API: GET /api/sensors
  - CLI: list sensors (`hevelius sensors`)
  - CLI: added --active-only for sensors (omits inactive sensors)
- Telescopes list can now be filtered
- Tasks list can now be filtered by project_ids
- Tasks list and task-get include project_ids.
- DB: Schema bumped to 16: Projects scope and subframe goal
  - projects: added scope_id (NOT NULL, FK to telescopes).
  - project_subframes: renamed count to goal_count.
- DB: Schema bumped to 15: Filters, sensors, and projects
  - filters: New entity with short_name (8 chars or less), full_name, filter_id, url,
    active (default true). Many-to-many with telescopes via telescope_filters.
  - sensors: Extended with vendor, url, active (default true). Telescope uses at most one camera;
    same camera can be used on multiple telescopes.
  - projects: name, description, ra, decl, scope_id; project_subframes
    (filter, exposure_time, goal_count, active);
    project_users (many-to-many); task_projects (task ↔ project many-to-many).
- API: fixed catalog sorting by magnitude, constellation
- API: fixed catalog filtering
- API: added catalog tests
- DB: New catalogs available:
  - Cederblad (Ced) catalog of bright diffuse Galactic nebulae added
  - van den Bergh (vdB) catalog of reflection nebulae added
  - Sharpless-2 (Sh-2) catalog of H II regions added
  - Lynd's Bright Nebulae (LBN) catalog added
  - Lynd's Dark Nebulae (LDN) catalog added
  - Barnard catalog of dark objects added
  - Collinder (Col) catalog of open star clusters, updated added

## 0.3.0 - 2025-04-22

- Pagination added for tasks
- Sorting added for tasks
- Filtering added for tasks
- Telescopes list added
- Catalogs list and object search added

## 0.2.0 - 2025-03-09

- Added support for `hevelius version` command
- Added /api/version endpoint (for getting version information)
- Added /api/task-get endpoint (for getting task details)
- Added /api/task-update endpoint (for updating task state)
- Corrected new tasks to be in state 1 (new), not 0 (template)
- Added /api/night-plan endpoint (generates observation plan for the night)

## 0.1.0 - 2025-03-02

- ChangeLog added
- Implemented REST API
- Implemented Haversine formula for calculating proper spherical distance calculation (#10)
- Added missing dependency: astropy (#34)
- Schema version updated to 12 (removed vphot, defocus columns in tasks table)
- JWT authentication implemented
- Implemented /api/task-add call that adds new observation task
- First config file support (hevelius.yaml)
- Config handling fixed
- Postgres password is now passed properly during schema updates
- Schema version updated to 12
- Support for gunicorn added
- Many bug fixes

## 0.0.3 - release date unspecified

- Imported data from now defunct iteleskop.org project
- Added catalogs (NGC, IC, Caldwell, Messier)
- Added configuration (hevelius config)
- Added ability to scan FITS files in a repository
- Added data analysis (all sky chart, groups)
