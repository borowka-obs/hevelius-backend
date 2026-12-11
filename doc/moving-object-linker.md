# Moving-object linker: design

Status: **draft, for review**. The on-site core (§4–5) is implemented in
hevelius-runner `src/linker.py` (`volumes link`). Living document: update it as
decisions are made and as validation numbers come in.

This is the detailed design for one stage of the automated asteroid search
pipeline: turning per-frame source detections into **tracklets** (one object,
one night, 3+ positions on a straight line) and deciding whether each tracklet
is a **known** asteroid or an **unknown candidate**. The overall pipeline
(campaign planning, image calibration, plate solving, source extraction,
reporting workflow, AAVSO photometry) is covered by the top-level asteroid
search design document; where the two disagree, fix one of them.

## 1. Scope

In scope:

1. Grouping frames into **field-nights**: 3+ frames of the same field, same
   telescope, same night.
2. Removing **stationary** sources (stars, galaxies, sensor artifacts).
3. **Linking** the remaining transients into straight-line tracklets.
4. **Classifying** tracklets: known match, known with poor orbit, unknown
   candidate, rejected artifact.
5. Database schema for the above.
6. **MPC ADES** export of selected tracklets (format and field mapping; the
   submission workflow itself is a later step).

Out of scope here (owned by other stages, but the linker defines the contract
it needs from them, see §3): calibration, plate solving, source extraction and
photometric zero points. Also deferred: fast-mover **streak** detection,
**multi-night** linking and orbit determination, and **shift-and-stack**
(synthetic tracking) for objects below single-frame detection limit (§11).

## 2. Instrument numbers that drive the parameters

Namibia setup: Takahashi Epsilon-180ED (180 mm, f/2.8, 500 mm focal length)
with ZWO ASI6200MM Pro (9576 × 6388 px, 3.76 µm pixels), LRGB filters.

| Quantity | Value |
|---|---|
| Pixel scale (bin 1) | 206.265 × 3.76 / 500 ≈ **1.55″/px** (3.10″/px at bin 2) |
| Field of view | 4.13° × 2.75° ≈ **11.3 deg²**, diagonal ≈ 4.96° |
| Main-belt rate near opposition | ~0.25°/day ≈ **0.6″/min** → 3″ (2 px) in a 300 s sub: point-like |
| Slow end (distant objects) | TNOs ~3″/h ≈ 0.05″/min |
| Fast end (close NEOs) | degrees/day; trailed in any long sub |

Consequences:

- At 1.55″/px the stars are likely undersampled-to-critically sampled
  (FWHM ~2–3 px). Centroid precision of ~0.1–0.3 px (0.15–0.5″) is realistic
  for SNR ≳ 20. The linker's tolerances are therefore set from **measured**
  per-detection errors, not fixed pixel values.
- An object stays point-like while its trail in one exposure is below ~1 FWHM.
  For a 300 s sub with FWHM ≈ 4″ that is ~0.8″/min; up to ~2 FWHM (≈1.6″/min)
  centroids are still usable but elongated. So for archival 300 s subs the
  point-source linker covers roughly **0.02–1.6″/min**. Faster objects need
  the streak detector (deferred) or shorter exposures in the dedicated
  campaign. `rate_max` is derived per group as
  `min(config_rate_max, k_trail × FWHM / exptime)` with `k_trail = 2`.
- A field-night of aesthetic subframes often has dozens of frames over
  several hours. That is great for recovery (long arcs) but the linker must
  tolerate gaps (filter changes, meridian flip, clouds, objects passing over
  stars).

## 3. Input contract (what upstream stages must deliver)

A frame is a row in the existing `tasks` table (the runner's `volumes` scan
already registers subframes there). Before a frame can enter the linker it
needs:

1. **Plate solution against Gaia DR3** with distortion terms (TAN-SIP or
   equivalent), astrometric RMS recorded. Frames with RMS > 0.5″ (config) are
   excluded. Over a 5° field, distortion matters: a pure CD-matrix solution
   (what `tasks.he_solved_*` stores today) is not good enough for MPC-grade
   astrometry, so the full WCS lives with the catalogue file (below).
2. **Mid-exposure time in UTC**, with known accuracy. Today `tasks.he_obsstart`
   + `he_exposure / 2`. We must verify what DATE-OBS means in NINA files
   (exposure start is expected) and how the observatory PC clock is
   synchronised. A 1 s timing error is 0.6″ along-track for a typical
   main-belter and much more for NEOs, so clock sync (NTP, ideally GPS) is a
   hard requirement for reporting, not for linking.
3. **Source catalogue** for the frame, one row per detection:
   `x, y` (px), `ra, dec` (deg, from the full WCS), `ra_err, dec_err` (″,
   centroid error, RA error already multiplied by cos δ), `flux, flux_err`,
   `mag, mag_err` (zero-point calibrated against Gaia G or the filter's
   transformed band), `fwhm`, `elongation`, `theta` (PA of major axis),
   `snr`, `flags` (saturated, near edge, blended).
4. **Frame summary**: zero point, limiting magnitude (5σ), median FWHM,
   source count, astrometric RMS, extractor name and version.

### Storage decision (agreed 2026-12-10)

A 61 MP frame yields tens of thousands to a few hundred thousand sources
(more for Milky Way targets). Thousands of archival frames would put
hundreds of millions of rows into Postgres, almost all of them stars we
immediately discard. Proposal:

- **Full catalogues are files**: one FITS binary-table sidecar per frame
  (`<stem>.cat.fits`, full WCS in the primary header), written next to the
  image by the runner. These are
  also the input for future variable-star photometry, so they are kept.
- **Only transients go into the database**: detections that survive the
  stationary filter for their field-night (typically ~1% of sources).
- `frame_analysis` (§6) records where the catalogue file is and its summary.

### Where it runs (decided 2026-12-10: on-site, bandwidth is limited)

The observatory PCs (Windows 10/11 with NINA) can run extra software. Upload
bandwidth from the site is limited, so catalogues do **not** leave the site.
Split:

- **On-site PC (runner)**: plate solving, source extraction and the sidecar
  `<stem>.cat.fits`; then, per field-night, grouping (§4), stationary
  removal (§5.1) and linking (§5.2–5.5). It also cuts small stamps
  (64 × 64 px, a few kB each) for every tracklet.
- **Upload** (kilobytes per field-night): frame summaries
  (`frame_analysis`), the field-night, its transient detections and its
  tracklets with their stamps. Detections not in any tracklet can be kept
  on-site only, with just a count uploaded, if even that is too much.
- **Backend**: known-object matching (§7), because it needs the full
  asteroid catalogue and SkyBoT, which would be a large weekly download to
  the site; plus review (§8) and ADES export (§9).

Consequences:

- The linker core (§4–5) must be a **DB-free Python module** (numpy, scipy,
  astropy) that runs on Windows: catalogue files in, field-nights and
  tracklets out as plain data. It lives with the runner (or in a small
  shared package both repos import). The backend side is the v29 tables,
  an upload endpoint and the matcher.
- Reruns with new linker parameters happen on-site, from the kept
  catalogues.
- A local queue of pending uploads (plain files or SQLite) rides out
  network outages. No local Postgres is needed.

## 4. Frame grouping (field-nights)

A **field-night** is a set of frames with:

- same `scope_id`;
- same observing night, using the existing `night.night_date()` rule in the
  telescope's time zone;
- overlapping footprints: field-centre separation ≤ 0.25 × the short FOV side
  (≈ 0.7°; config), which accepts dithering and small re-centring, and
  rejects mosaic panels (each panel becomes its own field-night);
- passing quality cuts: solved, astrometric RMS ≤ limit, FWHM ≤ limit,
  `n_sources` within a factor of the group median (rejects cloud-hit frames).

Filters may be mixed (L, R, G, B are all usable). Ha/OIII/SII frames are
excluded by default (config list), as they reach far too shallow for
asteroids.

Rules:

- A group needs **≥ 3 frames** and an arc (first to last mid-time) of at
  least `min_arc` (default 15 min) so that slow movers separate from stars.
- A frame belongs to **at most one** group. Grouping is deterministic and
  re-runnable; re-grouping a night deletes and recreates its groups and
  everything derived from them (unless tracklets were already reported, in
  which case it refuses).
- Long sequences are kept as one group; the linker splits them into windows
  internally (§5.3).

## 5. Linking algorithm

All geometry is done in a **tangent plane** (gnomonic projection, arcsec)
around the group's mean field centre. Over a few degrees, a constant-velocity
object moves along a near-straight line in this plane; the residual curvature
over a few hours is far below centroid error for everything except very
close NEOs (which are streak-detector territory anyway).

### 5.1 Stationary source removal

Three filters, applied in order:

1. **Sky-static**: cluster all detections of the group by sky position with
   radius `r_static = max(1.0″, 0.5 × FWHM)`. A cluster is static if it holds
   detections whose times differ by more than `r_static / rate_min`, i.e.
   anything slower than `rate_min` would have left the radius between them.
   This keeps slow movers in short close-spaced runs from being thrown out,
   and needs no external catalogue. All detections in a static cluster are
   dropped. If the arc is shorter than `r_static / rate_min`, each frame is
   compared only with its most distant frames, so in practice the slowest
   linkable rate is about `2 × r_static / arc` (≈ 0.1″/min for a 40-minute
   run, ≈ 0.02″/min for 3 hours).
2. **Sensor-static**: the same clustering in pixel coordinates (`x, y`). With
   dithering, hot pixels, amp glow features and dust artifacts stay fixed on
   the sensor but move on the sky. Clusters present in ≥ 3 frames are
   dropped.
3. **Masks**: detections inside bright-star halos and spikes (radius from
   Gaia magnitude), near frame edges, flagged saturated, or with FWHM well
   below the PSF (cosmic rays, hot pixels) are dropped or down-weighted.
   Satellite/plane trails are detected as many collinear detections in a
   **single** frame and masked for that frame.

What remains are **transients**, inserted into `detections`. Expected count:
a few hundred to a few thousand per frame.

### 5.2 Candidate generation (per window)

For a window of frames `F_1 … F_n` sorted by time (n ≥ 3):

1. Build a KD-tree of transients for each frame.
2. Choose an **anchor pair** of frames `(a, b)`, initially first and last.
   For each transient `p` in `a`, query the tree of `b` for neighbours in the
   annulus `rate_min·Δt ≤ r ≤ rate_max·Δt`. Each pair `(p, q)` defines a
   velocity `v = (q − p) / Δt`.
3. For every other frame `k`, predict `p + v·(t_k − t_a)` and look for the
   nearest transient within
   `r_tol = n_σ · √(σ_k² + σ_v²·(t_k − t_a)²)`, where `σ_v` is propagated
   from the anchor centroid errors (default `n_σ = 3`).
4. Keep the candidate if it has hits in at least `min_det` frames in total
   (default 3, including anchors). After extension (§5.3) the tracklet must
   also have hits in at least `min_frac` (default 0.6) of the frames where
   it should have been on the chip, counting frames within its arc plus
   `window_minutes` either side. This last rule removes nearly all chance
   3-point alignments of noise.
5. To tolerate a missing anchor (object on a star, frame gap), repeat with
   alternative anchor pairs: (first, second-to-last), (second, last), etc.,
   up to `max_anchor_pairs` (default 3).

Cost: with the 11.3 deg² field and 2 000 transients per frame, transient
density is ~4×10⁻⁶ per arcsec². For a 60 min window and `rate_max` = 1.6″/min
the search radius is ~96″, so each `p` sees ~0.1 random partners on average.
Even at 20 000 transients per frame, this is milliseconds to seconds per
window in numpy/scipy. No HelioLinC/THOR-style machinery is needed for
single-night linking.

### 5.3 Windows for long sequences

A sequence of 40 frames over 5 hours is split into overlapping windows of
`window_frames` (default 6) or `window_minutes` (default 60), whichever is
shorter, overlapping by half. Per-window tracklets are then **chained**:
two tracklets merge when one's linear (or, for arcs > 2 h, quadratic)
prediction hits the other's detections within `r_tol` and their rates agree.
The merged tracklet is refitted.

Slow movers barely move inside a 60-minute window, so the window list also
has long-baseline windows: `window_frames` frames spread evenly over the
whole arc and over each half of it. Every tracklet is then **extended**: the
fit is used to look for detections in all other frames of its arc (and up to
`window_minutes` beyond), which fills gaps and chains windows together.

### 5.4 Fit and vetting

For each candidate:

1. Weighted least squares: `ξ(t) = ξ₀ + ξ̇·t`, `η(t) = η₀ + η̇·t`, `t`
   relative to the tracklet's mean time. One round of outlier rejection
   (drop the worst point if > 3σ, keep it only if ≥ `min_det` remain).
2. Accept if reduced χ² ≤ `chi2_max` (default 3) **and** RMS ≤
   `rms_max` (default 1.0″).
3. **Photometric consistency**: after per-filter zero points, magnitude
   scatter ≤ `mag_std_max` (default 0.4 mag; asteroids rotate, so not too
   tight). Big jumps flag a blend.
4. **Shape consistency**: FWHM matches the frame PSF within tolerance; if the
   source is elongated, its PA must agree with the motion direction and its
   length with `rate × exptime`. This is a strong artifact killer.
5. **Score** = f(n_det, SNR, χ², fraction of expected frames hit). Used for
   ranking and for resolving conflicts.

### 5.5 Conflict resolution

Sort accepted candidates by score; assign greedily so each detection belongs
to at most one tracklet. A candidate that loses detections is refitted and
re-vetted, or dropped if it falls below `min_det`.

### 5.6 Parameters (defaults, all in config)

| Parameter | Default | Note |
|---|---|---|
| `min_frames` / `min_det` | 3 / 3 | MPC wants ≥ 3 positions per night for new objects |
| `min_arc` | 15 min | per group |
| `rate_min` | 0.02″/min | also bounded by ≥ 5σ total motion over the arc |
| `rate_max` | 10″/min, clipped by trailing | §2 |
| `r_static` | max(1.0″, 0.5 FWHM) | |
| `n_sigma` | 3 | prediction tolerance |
| `chi2_max`, `rms_max` | 3, 1.0″ | |
| `mag_std_max` | 0.4 mag | |
| `window_frames`, `window_minutes` | 6, 60 | |
| `max_anchor_pairs` | 3 | |

## 6. Database schema (proposed)

`frame_analysis` is created in **v28** by the frame-processing work (runner
`volumes process`, endpoint `GET/POST/DELETE /api/tasks/{task_id}/analysis`),
with a few more columns than shown here (solver, calibration, centre,
pixscale, rotation, FOV, WCS as jsonb, background). It is shown below for
reference. Everything else in this section is **v29**.

```sql
-- Per-frame analysis results (1:1 with tasks that were analysed).
CREATE TABLE frame_analysis (
    task_id         integer PRIMARY KEY REFERENCES tasks(task_id) ON DELETE CASCADE,
    status          varchar(16) NOT NULL,      -- ok, failed, rejected
    mid_time_jd     double precision NOT NULL, -- UTC JD of mid-exposure
    time_err_s      real,                      -- best estimate of clock error
    catalog_path    varchar(512),              -- sidecar file (full catalogue + WCS)
    extractor       varchar(64),               -- name + version
    n_sources       integer,
    fwhm_arcsec     real,
    astrom_rms      real,                      -- arcsec, vs Gaia DR3
    zero_point      real,
    lim_mag         real,                      -- 5 sigma
    phot_band       varchar(8),                -- band the mags are calibrated to (e.g. G)
    analysed_at     timestamptz NOT NULL DEFAULT now()
);

-- Field-night: frames of one field, one telescope, one night.
CREATE TABLE frame_groups (
    group_id        serial PRIMARY KEY,
    scope_id        integer NOT NULL REFERENCES telescopes(scope_id),
    night           date NOT NULL,             -- night.night_date() rule
    ra_center       double precision NOT NULL,
    dec_center      double precision NOT NULL,
    t_start_jd      double precision NOT NULL,
    t_end_jd        double precision NOT NULL,
    n_frames        integer NOT NULL,
    filters         varchar(32),
    status          varchar(16) NOT NULL,      -- new, linked, matched, reviewed, failed
    linker_version  varchar(32),
    params          jsonb,                     -- parameters actually used
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX frame_groups_scope_night_idx ON frame_groups (scope_id, night);

CREATE TABLE frame_group_members (
    group_id        integer NOT NULL REFERENCES frame_groups(group_id) ON DELETE CASCADE,
    task_id         integer NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, task_id),
    UNIQUE (task_id)                           -- a frame is in at most one group
);

-- Transient detections only (static sources stay in the sidecar catalogue).
CREATE TABLE detections (
    detection_id    bigserial PRIMARY KEY,
    task_id         integer NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
    group_id        integer REFERENCES frame_groups(group_id) ON DELETE CASCADE,
    x               real NOT NULL,
    y               real NOT NULL,
    ra              double precision NOT NULL, -- deg, ICRS (Gaia DR3 frame)
    dec             double precision NOT NULL,
    ra_err          real,                      -- arcsec, includes cos(dec)
    dec_err         real,
    mag             real,
    mag_err         real,
    snr             real,
    fwhm            real,
    elongation      real,
    theta           real,
    flags           integer NOT NULL DEFAULT 0
);
CREATE INDEX detections_task_idx ON detections (task_id);
CREATE INDEX detections_group_idx ON detections (group_id);

CREATE TABLE tracklets (
    tracklet_id     serial PRIMARY KEY,
    group_id        integer NOT NULL REFERENCES frame_groups(group_id) ON DELETE CASCADE,
    status          varchar(16) NOT NULL,      -- known, known_poor, unknown, rejected
    review          varchar(16) NOT NULL DEFAULT 'pending', -- pending, confirmed, artifact
    epoch_jd        double precision NOT NULL, -- reference time of the fit
    ra              double precision NOT NULL, -- position at epoch
    dec             double precision NOT NULL,
    rate_ra         real NOT NULL,             -- arcsec/min, includes cos(dec)
    rate_dec        real NOT NULL,
    pa              real,                      -- motion position angle, deg
    n_det           integer NOT NULL,
    arc_min         real NOT NULL,
    rms_arcsec      real NOT NULL,
    chi2            real,
    mag_mean        real,
    mag_std         real,
    score           real,
    asteroid_id     integer REFERENCES asteroids(id) ON DELETE SET NULL,
    match_sep       real,                      -- arcsec, O-C at epoch
    match_rate_diff real,                      -- arcsec/min
    match_source    varchar(16),               -- local, skybot
    digest2         real,                      -- NEO score for unknowns (later)
    trk_sub         varchar(8),                -- our temporary designation for MPC
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tracklets_group_idx ON tracklets (group_id);
CREATE INDEX tracklets_status_idx ON tracklets (status, review);
CREATE INDEX tracklets_asteroid_idx ON tracklets (asteroid_id) WHERE asteroid_id IS NOT NULL;

CREATE TABLE tracklet_detections (
    tracklet_id     integer NOT NULL REFERENCES tracklets(tracklet_id) ON DELETE CASCADE,
    detection_id    bigint NOT NULL REFERENCES detections(detection_id) ON DELETE CASCADE,
    resid_ra        real,                      -- arcsec, fit residual
    resid_dec       real,
    for_report      boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tracklet_id, detection_id),
    UNIQUE (detection_id)
);

-- Telescope's MPC observatory code (NULL until assigned).
ALTER TABLE telescopes ADD COLUMN mpc_code varchar(4);
```

Submission tables (`mpc_submissions`, `mpc_submission_obs` with ADES text,
submission id, status, acknowledgement) are added with the export step (§9),
not in v29.

Spatial lookup across nights (needed later for multi-night linking) can use an
integer HEALPix index column on `tracklets`; no extension (q3c/pgsphere) is
needed for the per-group work in this design.

## 7. Known-object identification

Builds on `hevelius/frame_asteroids.py` (PR 127), which already screens the
whole catalogue vectorised and returns topocentric, light-time corrected
positions, magnitude, rate, motion PA and `epoch_age_days` for one frame
time. The linker adds `find_asteroids_in_footprint(conn, ra, dec, radius_deg,
times, location)`: screen once per field-night with a margin wide enough for
the night's motion, then refine per frame time. PR 127 also fixes two
`asteroid.py` bugs (packed-epoch fallback, Earth position), so the linker
depends on it being merged.

For each field-night:

1. **Coarse selection.** Propagate every asteroid in `asteroids` to the
   group's mid time with the existing two-body code, **vectorised** across
   the whole table in numpy (one array Kepler solve for ~1.4 M objects is
   about a second, versus the current per-object loop). Keep objects within
   the footprint plus a margin (`rate × half-span` + ephemeris uncertainty,
   default 10′). Prefilter on H vs the group's limiting magnitude first.
2. **Precise positions.** For survivors, compute **topocentric** RA/Dec at
   each frame's mid time with light-time correction, using the telescope's
   lat/lon/elevation. Topocentric parallax is up to about 9″ for main-belters at opposition and
   much more for NEOs, so geocentric positions are not good enough for
   matching at the arcsecond level. Also predicted V and rate.
3. **Match.** A tracklet matches an object if, at the tracklet epoch, the
   separation is ≤ `match_sep` and the rate vector differs by ≤
   `match_rate` (defaults 30″ and 0.1″/min + 10%). Best score wins; both
   values are stored.
   - match on rate but separation 30″–5′ → `known_poor` (worth reporting:
     these improve orbits);
   - no match → `unknown`.
4. **Forced recovery.** For predicted objects with no tracklet, look for
   single detections near each predicted position (including the
   static-filtered set, since an object on a star merges with it). Record
   recovered / not recovered with predicted mag. This gives the
   **completeness curve** (recovery fraction vs predicted magnitude), our
   main health metric.

**Accuracy caveat.** The local propagator is two-body from the MPCORB epoch
(no planetary perturbations). Close to the epoch it is fine for
identification; years away, Jupiter perturbations push errors to arcminutes
and beyond. Archival frames are often years old, so:

- frames with `epoch_age_days` within `local_epoch_window` (default ±180 days, to be tuned in
  validation) of the MPCORB epoch use the local propagator;
- older frames, and any `unknown` tracklet before it is promoted for review,
  are checked against **IMCCE SkyBoT** cone search, which takes an epoch and
  an observer location/code and does full integration
  ([SkyBoT API](https://ssp.imcce.fr/webservices/skybot/api/conesearch),
  also available through `astroquery.imcce.Skybot`). Results are cached per
  group. `match_source` records which was used.

An `unknown` from recent frames is additionally checked against the current
**NEOCP** list before review.

## 8. Review

Nothing is reported without a human look. For every non-rejected tracklet,
the pipeline produces cutout stamps (e.g. 64 × 64 px) at each detection and an
animated blink. The CLI/API lists tracklets by status and lets a reviewer mark
`confirmed` or `artifact`. Artifact verdicts are kept: they are the training
set for tuning the vetting cuts.

Proposed CLI (names to be aligned with existing `hevelius` commands):

```
hevelius frames group --scope 3 --night 2026-12-09     # build field-nights
hevelius linker run --group 42 | --night 2026-12-09    # static filter + link + match
hevelius tracklets list --status unknown --review pending
hevelius tracklets show 1234                           # fit, residuals, match, stamps
hevelius tracklets review 1234 --confirm | --artifact
hevelius ades export --tracklets 1234,1235 --out obs.psv
```

## 9. MPC ADES export

Format: **ADES PSV** (simpler to eyeball; XML is equivalent), **ADES version 2022**, which the MPC requires from 30 Dec 2026. The MPC also rejects duplicate timestamps from 12 Nov 2026 onward, so two rows of one object must never share an `obsTime`. Submission goes
to `https://minorplanetcenter.net/submit_psv` (test endpoint
`submit_psv_test` first), and the returned submission id is checked with the
MPC submission status API
([MPC submission tutorial](https://docs.minorplanetcenter.net/tutorials/notebooks/mpc_tutorial_api_submission_submission/)).
Field values must come from the MPC's list of valid values or the whole batch
is rejected ([valid ADES values](https://docs.minorplanetcenter.net/mpc-ops-docs/observations/valid-ades-values/)).

Header block:

| ADES | Source |
|---|---|
| `observatory/mpcCode` | `telescopes.mpc_code` |
| `submitter`, `observers`, `measurers` | config |
| `telescope/design` | `Reflector` (Epsilon is a hyperbolic reflector with corrector) |
| `telescope/aperture` | 0.18 (m) |
| `telescope/detector` | `CMO` |
| `telescope/fRatio` | 2.8 |

Observation rows (3–5 per tracklet per night, chosen with `for_report`,
spread over the arc and favouring high SNR; MPC discourages long runs of
near-identical positions):

| ADES | Source |
|---|---|
| `permID` / `provID` | from matched asteroid (numbered / provisional) |
| `trkSub` | `tracklets.trk_sub` for unknowns (≤ 8 chars, unique for our station) |
| `mode` | `CMO` |
| `stn` | `telescopes.mpc_code` |
| `obsTime` | mid-exposure UTC, ISO 8601, precision matching `time_err_s` |
| `ra`, `dec` | detection, decimal degrees |
| `rmsRA`, `rmsDec` | centroid error ⊕ astrometric solution RMS, arcsec |
| `astCat` | `Gaia3` |
| `mag`, `rmsMag` | detection mag |
| `band` | band the mags are calibrated to; `G` for L/clear frames calibrated to Gaia G. `C`, `L`, `R`, `V` are deprecated and must not be used. |
| `photCat` | `Gaia3` |
| `exp` | exposure time, s |
| `logSNR`, `seeing` | from detection / frame FWHM |

### 9.1 Stations without an MPC code

Neither the Namibia telescope nor Borówka has an observatory code yet. The
MPC assigns one only after astrometry is submitted under the placeholder code
`XXX` and an Observatory Code Request Form is filed with that submission's
id ([MPC observatory codes](https://docs.minorplanetcenter.net/mpc-ops-docs/observatory-and-program-codes/observatory-codes/)).
Current requirements:

- at least **10 numbered NEAs, each fainter than mag 16** (no comets, no
  unnumbered objects);
- each object on **two distinct nights**, preferably < 1 week apart;
- **3–5 positions per object per night** (single positions get the whole
  batch rejected), at least one with a magnitude per object per night;
- ADES PSV or XML with `stn = XXX` in header and rows, plus a header
  comment giving longitude, latitude, altitude and their source, matching
  the request form exactly.

Implications for this design:

- `telescopes.mpc_code` stays NULL until assigned; the exporter then writes
  `XXX` and the site-coordinates comment (needs telescope altitude above
  sea level and the coordinate source stored alongside lat/lon).
- The code-request campaign is a targeted run, not a search: pick numbered
  NEAs (tag `neo`) fainter than 16 using the existing `asteroid visible`
  machinery, image each on two nights, and run them through this linker as
  **known** tracklets. It doubles as the end-to-end astrometry validation
  (§10) before any unknowns are reported. Campaign planning itself belongs in
  the top-level design document.
- Codes must not be shared by telescopes more than 100 m apart (closer for
  NEO work), and hosting facilities can hold one shared code. If the
  Namibia telescope sits within that distance of a neighbouring Hakos code,
  using that code may be an option worth asking the MPC or the host about.
- Borówka needs its own code and its own campaign once that scope is
  running.

### 9.2 Reporting known objects

Known objects are worth reporting too (especially `known_poor`), but only
after the astrometry is validated against known objects (§10) and the clock
accuracy is established.

## 10. Validation plan

1. **Unit tests on synthetic catalogues**: inject fake movers (linear motion
   with noise, missing points, objects crossing stars) into real catalogue
   files and check recovery and false links. No pixels needed.
2. **Archive run**: process a set of archival field-nights. Report:
   - completeness vs predicted magnitude for known objects (§7.4);
   - O−C residual distribution for matched known objects; the mean should be
     ≈ 0 (checks timing and WCS systematics), RMS should be < 0.5″;
   - false candidates per field-night after review.
3. **Pixel-level injection** (later): add synthetic PSFs into calibrated
   frames to measure end-to-end completeness, extractor included.
4. **Propagator check**: compare local two-body positions against SkyBoT for
   a sample of objects at various distances from the MPCORB epoch to set
   `local_epoch_window`.

## 11. Later extensions

- **Streak detector** for fast movers (single-frame trails, matched filter or
  Hough on the residual image), feeding tracklets of their own.
- **Multi-night linking**: the same aesthetic target is often imaged on
  consecutive nights, so tracklets of one field across 2–4 nights can be
  linked and given a preliminary orbit (e.g. with Find_Orb), which is what
  makes an unknown designatable.
- **Shift-and-stack** along trial velocities to reach 1–2 mag below
  single-frame limits.
- **digest2** scoring of unknowns to flag NEO candidates for urgent follow-up.

## 12. Open questions

1. ~~MPC observatory codes?~~ Answered: neither site has one; see §9.1.
2. ~~Storage split?~~ Answered: extra files are fine; see §3.
3. ~~Clock sync?~~ Plain Windows NTP. The default Windows time service is
   often only good to around a second, which is ~0.6″ along-track for a
   main-belter. Before reporting, tighten it (a proper NTP client, or a
   GPS time source) and check the along-track O−C mean of known objects
   (§10). `time_err_s` defaults to 1 s until that is measured. Still to
   check: DATE-OBS in NINA files marks the exposure start.
4. ~~Exposures?~~ Archive: 180–300 s, bin 1. At 300 s and FWHM ≈ 4″,
   point-source linking covers up to ~1.6″/min (§2); 600 s halves that and
   gains ~0.4 mag. Recommendation for dedicated search runs: ≤ 300 s.
5. ~~Where does processing run?~~ On-site; see §3.
