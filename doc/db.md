# Setting up Postgres database

Setting up a new database goes the usual way. Do `sudo -u postgres psql postgres`, then:

```sql
CREATE USER hevelius WITH PASSWORD 'secret1';
CREATE DATABASE hevelius;
GRANT ALL PRIVILEGES ON DATABASE hevelius TO hevelius;
```

# Database migration (from iteleskop)

Then run the following command to import iteleskop schema with Hevelius changes:

```python
python bin/hevelius migrate
```

## Schema info

he_solved_ra - Right Ascension, from the plate solving, in degrees (0-359)

### Schema version 28 (frame analysis)

First building block of the asteroid search pipeline. Filled by hevelius-runner's
`volumes process` step through `POST /api/tasks/{task_id}/analysis`.

- **frame_analysis** (new, one row per analysed task) – **status** (ok, unsolved, failed,
  rejected), **mid_time_jd** (UTC mid-exposure), sidecar **catalog_path** on the observatory
  PC and **catalog_server_path** of the uploaded copy, **extractor**, **n_sources**,
  **fwhm_arcsec**/**fwhm_px**, plate solution (**ra_center**/**dec_center**, **pixscale**,
  **rotation**, **fov_x**/**fov_y**, full **wcs** as JSONB), which solver and calibration
  masters were used, background median/rms and extraction threshold. **astrom_rms**,
  **zero_point**, **lim_mag** and **phot_band** stay NULL until astrometric/photometric
  calibration against Gaia exists. Re-processing a frame replaces the row; it
  cascade-deletes with its task.
- Per-source data is **not** in the database: each frame's full source list is a FITS
  catalogue (`<frame>.cat.fits`) next to the image, and a gzipped copy uploaded through
  `PUT /api/tasks/{task_id}/analysis/catalog` is kept under `paths.catalog-path`
  (default `<repo-path>/catalogs`) as `<scope_id>/<task_id>.cat.fits.gz`. Transient
  detections, frame groups and tracklets come with the moving-object linker (v29).

### Schema version 27 (sky grid indexes)

- **tasks** – Added indexes on **state**, **scope_id**, the combined **(state, scope_id)**,
  **(he_solved_ra, he_solved_dec)** (partial, where `he_solved_ra IS NOT NULL`), and
  **(ra, decl)** (partial, where `ra IS NOT NULL`). None of these columns were indexed
  before; they keep `tasks.*` filters and the sky density grid (`GET /api/tasks/histogram`)
  fast as the table grows toward ~1M rows.

### Schema version 26 (OS-2: telescope timezone, project constraints, priority)

Part of the observation scheduler plan (OS-2).

- **telescopes** – Added **timezone** (varchar 64, NOT NULL, default `'UTC'`): IANA
  timezone name (e.g. `Europe/Warsaw`) used to compute the observing night boundary
  (local time − 12h). Existing rows default to `UTC` on migration; the real per-site
  value must be backfilled by hand afterwards (5–10 rows, not reliably derivable from
  `lat`/`lon` alone).
- **projects** – Added the same observing-constraint columns `tasks` already has, all
  nullable: **min_alt**, **moon_distance** (float); **max_moon_phase**, **max_sun_alt**,
  **min_interval** (int). Projects previously had no observing constraints at all.
- **projects**, **tasks** – Added **priority** (int, NOT NULL, default 0): ordering
  signal for Night Plan and Observation Planning.
- **tasks** – **skip_before**, **skip_after**, **created**, **activated**, **performed**
  changed from naive `timestamp` to `timestamptz`. Existing values are assumed already
  UTC (the prior convention), so this is a type change only, not a value change.

### Schema version 24 (asteroid tags + proper names)

- **asteroids** – Added optional **name** (varchar 64): proper name parsed from the
  MPCORB readable designation field (e.g. `Ceres` from `(1) Ceres`). NULL for
  unnamed / provisional objects. Index on `lower(name)` for exact lookups.
- **asteroid_tags** – Shared tag vocabulary for asteroids (`name` unique, optional
  `description` / `color`). Examples: neo, pha, amor, fast rotator.
- **asteroid_tag_map** – Many-to-many link (`asteroid_id`, `tag_id`) with cascade
  deletes; index on `tag_id` for reverse lookups and multi-tag list filters.

### Schema version 23 (project rotation, optical params, telescope default rotation)

- **projects** – Added **rotation** (float, degrees East of North, nullable; user-supplied or defaulted
  from the telescope, see below) and **focal**, **resx**, **resy**, **pixel_x**, **pixel_y** (optical
  parameters, copied from the telescope's attached sensor at creation time, all nullable).
- **telescopes** – Added **default_rotation** (float, degrees East of North, nullable). When a new
  project is created on a telescope without an explicit `rotation`, it is copied from the telescope's
  `default_rotation` (if set); otherwise the project's `rotation` stays NULL.

### Schema version 22 (asteroids)

- **asteroids** – MPC orbital elements for visibility planning (`designation`, epoch, Keplerian
  elements, absolute magnitude / slope). Used by asteroid night-visibility queries and the
  REST asteroid list/detail/visibility API.

### Schema version 18 (users cleanup, audit, password reset)

- **users** – **ftp_login** and **ftp_pass** removed. Non-empty **login** values are unique (partial unique index where `login IS NOT NULL`). Empty-string logins are normalized to NULL before the constraint is applied.
- **user_admin_audit** – Append-only log: `channel` (`api` / `cli`), `actor_user_id`, `action`, `target_user_id`, `details` (JSONB), `created_at`.
- **password_reset_tokens** – One-time hashed tokens for password reset; `expires_at`, `consumed_at`.

### Schema version 16 (projects scope, subframe goal_count)

- **projects** – Added **scope_id** (integer NOT NULL, FK to telescopes). Each project is tied to one telescope.
- **project_subframes** – Column **count** renamed to **goal_count** (target number of subframes).

### Schema version 15 (filters, sensors, projects)

- **filters** – Optical filters: filter_id (PK), short_name (≤8 chars), full_name, url, active (default true). Many-to-many with telescopes via **telescope_filters**.
- **sensors** – Extended with vendor, url, active (default true). Telescope uses at most one sensor (camera); the same sensor can be used on multiple telescopes.
- **projects** – name, description, scope_id, ra, decl, active (default true). **project_subframes**: filter_id, exposure_time, goal_count (integer), active (default true). **project_users**: many-to-many with users. **task_projects**: tasks can belong to zero or more projects.
