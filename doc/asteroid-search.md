# Automated Asteroid Search — Design Document

Status: **living draft, v0.1 (2026-12-10)**. This document is meant to be refined
over time. Every section marks its **assumptions** (A-n) and **open questions**
(Q-n); the full lists are collected at the end. When a question is answered,
update the text and move the item to the decision log.

## 1. Goals and non-goals

Goals, in priority order:

1. **Extract science from data we already have.** Thousands of LRGB subframes
   taken for astrophotography with the Namibia Epsilon 180ED. Identify known
   asteroids in them, measure them, and look for unknown movers.
2. **Become a recognised MPC station.** Obtain an observatory code for the
   Namibia site (and later Borówka) and submit good astrometry routinely.
3. **Run a dedicated, automated observing programme** (NEO follow-up, targeted
   recovery, and a modest search) scheduled by Hevelius and executed by NINA via
   hevelius-runner.
4. **Automated analysis and reporting pipeline** from raw frame to an ADES file
   submitted to the MPC, with a human-review gate that is relaxed as trust grows.
5. **Bonus:** reuse the same frames for variable star photometry (AAVSO) and
   asteroid light curves.

Non-goals (for now): spectroscopy, occultations, competing head-on with
professional surveys for main-belt discoveries (see §3.1 on why).

## 2. Equipment and what it can do

### 2.1 Namibia rig (primary)

| Item | Value | Source / note |
|------|-------|---------------|
| Telescope | Takahashi Epsilon 180ED, 180 mm, f = 500 mm, f/2.8 (T/3.1) | Takahashi spec |
| Central obstruction | 80 mm secondary, 44 % linear (≈19 % area) | Takahashi spec |
| Image circle | 44 mm (full-frame covered) | Takahashi spec |
| Camera | ZWO ASI6200MM Pro, Sony IMX455, 9576 × 6388 px, 3.76 µm, 16-bit | ZWO spec |
| **Pixel scale** | **206.265 × 3.76 / 500 = 1.551 ″/px** | computed |
| **Field of view** | **4.12° × 2.75°, diagonal 4.96°, area 11.35 deg²** | computed |
| Frame size | 122 MB per raw 16-bit frame | computed |
| Filters | L, R, G, B (+ Hα, OIII, SII, not useful here) | Tomek |
| Site | Hakos area, Namibia, ≈ −23.2°, 16.3° E, ≈1800 m (from test fixtures) | A-1 |

The "about 5 degrees" Tomek remembered is the diagonal.

**Sampling.** At 1.55″/px a 2.0–2.5″ star is only 1.3–1.6 px FWHM. The system is
**undersampled** in good seeing. Consequences: centroids show pixel-phase bias
(dithering between subs helps, and PSF fitting beats simple centroiding), and
aperture photometry needs care. Binning is never useful here.

**Limiting magnitude (estimate, A-2).** Simple SNR model: L filter (≈400–700 nm),
system throughput 45 % incl. QE, effective area 206 cm², sky 21.6 mag/arcsec² in
L (SQM ≈ 21.9 V at a Namibian dark site), read noise 1.4 e⁻, aperture radius =
FWHM. Sky background is ≈1.5 e⁻/px/s, so even 30 s subs are firmly
sky-limited; there is no penalty for short subs.

| Exposure | SNR 10 (good astrometry) | SNR 5 (detection) |
|----------|--------------------------|-------------------|
| 1 × 30 s | 18.3 – 18.6 | 19.2 – 19.5 |
| 1 × 60 s | 18.8 – 19.1 | 19.6 – 19.9 |
| 1 × 300 s | 19.7 – 20.1 | 20.5 – 20.8 |
| 5 × 60 s stacked on the mover | 19.7 – 20.0 | 20.5 – 20.8 |
| 20 × 60 s stacked on the mover | 20.5 – 20.8 | 21.3 – 21.6 |
| 60 × 60 s stacked on the mover | 21.1 – 21.5 | 21.9 – 22.2 |

Range = FWHM 3.5″ … 2.5″. Treat as ±0.5 mag until calibrated on real frames
(task in Phase 1: measure the actual limiting magnitude from detected known
asteroids vs. predicted V).

**Trailing limits.** A mover trails noticeably once it moves more than ~1 FWHM
(≈2.8″) during one exposure.

| Object class (typical rate) | Rate | Max untrailed exposure |
|-----------------------------|------|------------------------|
| Main belt at opposition | 0.25°/day ≈ 0.6″/min | ~5 min |
| Main belt at quadrature / Hildas / Trojans | 0.1–0.4″/min | > 5 min |
| Typical NEO on the NEOCP | 1–10″/min | 15 s – 3 min |
| Close-approach NEO | 10–100+″/min | trailed regardless; measure as trail |

### 2.2 Borówka rig (planned)

Unknown yet (Q-1). The design keeps all optics-dependent numbers in the
`telescopes`/`sensors` tables so the same pipeline serves both sites. Northern
latitude (≈ +50°) complements Namibia: different weather, the far-north sky
that Rubin does not cover, and an independent second station for confirming
discoveries.

## 3. Landscape: where a 5° amateur field still adds value

### 3.1 The survey competition (as of Dec 2026)

* **Rubin Observatory LSST** started steady-state survey operations around
  10 July 2026 from Chile. It images the southern sky to r ≈ 24 every few
  nights and reported over 11,000 new asteroids from its first weeks of
  commissioning data alone. It will discover the large majority of main-belt
  objects brighter than our limit in the southern sky.
* Catalina, Pan-STARRS, ATLAS (incl. southern units in South Africa and
  Chile) and ZTF continue NEO surveys to V ≈ 19.5–22.

So **blind main-belt discovery at V < 21 is unlikely to yield much**, especially
from the south. That does not make the project pointless; the realistic
contributions, roughly in order of value, are:

1. **NEO Confirmation Page (NEOCP) follow-up.** New NEO candidates need
   confirming astrometry within hours. Many have ephemeris uncertainties of
   tens of arcminutes to degrees; **a 4° × 2.75° field covers such uncertainty
   regions in one or two pointings**, which narrow-field amateurs cannot do.
   This is the strongest niche for this instrument.
2. **Recovery / arc extension** of poorly observed NEOs and unusual objects
   (one-opposition objects, objects on MPC "critical list" / NEO observing
   lists), again aided by the wide field.
3. **Fast movers and low-elongation sky.** Objects moving > 10″/min trail and
   are harder for survey pipelines; twilight and low solar elongations are
   under-covered. Synthetic tracking at specific rate grids can target these.
4. **Northern sky from Borówka** (Dec > +30°, not covered by Rubin).
5. **Photometry**: asteroid light curves (rotation periods, ALCDEF), comet
   activity, and variable stars (AAVSO), see §7.
6. **Incidental astrometry** of known objects in every frame. Individually low
   value, but it is "free", exercises the pipeline, and is what earns the
   observatory code and MPC's trust.

A-3: Rubin will not systematically report the fast/low-elongation objects above
within hours. Revisit annually as Rubin's solar-system processing matures.

## 4. Area 1 — Mining the existing astrophotography subframes

### 4.1 Why the archive is a good starting point

Astrophoto sessions typically stare at one target for hours with many 60–300 s
subs, often across several nights. That is exactly what moving-object
detection wants: many epochs of the same field. A 4° field near the ecliptic
will typically contain tens to hundreds of known asteroids brighter than V ≈ 20
(A-4; the first deliverable of Phase 0 is the real number, computed from the
Hevelius asteroid DB).

Caveats:

* Archive subs are **180–300 s, bin 1** (Tomek, 2026-12-10). A single sub
  reaches V ≈ 20.2–20.8 (SNR 5), deeper than the 60 s subs planned for new
  campaigns. 300 s trails anything faster than ~0.6″/min by more than 1 FWHM:
  fine for main-belt objects near opposition (≈3″ trail), smears NEOs. Trailed
  movers need trail-fitting rather than PSF centroids (§6.2 stage 4).
* Narrowband (Hα/OIII/SII) frames are mostly useless for asteroids (sun-like
  spectra, 3–7 nm bandwidth). Skip them in Phase 0; they may still be useful as
  astrometric epochs for bright objects later.
* **Timing.** DATE-OBS comes from the NINA PC clock, which is synced by the
  stock Windows Time service (w32time) over NTP. Out of the box w32time on a
  stand-alone PC polls rarely and keeps time only to roughly a second or worse,
  and the offset was never logged. The MPC needs mid-exposure UTC
  (DATE-OBS + EXPTIME/2 if DATE-OBS is shutter open; verify for NINA).
  Impact: an error of 1–2 s moves a main-belt object (0.6″/min) by only
  ~0.02″, so **archive astrometry of main-belt objects is fine**; a 10″/min NEO
  moves 0.17″/s, so **archive NEO positions need a timing check** (compare O–C
  along the direction of motion against JPL Horizons; a systematic along-track
  residual reveals a clock offset). For new data, see §5.4 Time sync.
* Frames may have been calibrated only as masters in PixInsight; individual
  subs may lack matching darks/flats (Q-3).

### 4.2 Archive pipeline (offline, batch)

1. **Inventory.** hevelius-runner `volumes` already registers FITS/XISF frames
   as tasks with header metadata. Add a report: frames per field, filter,
   exposure, nights, ecliptic latitude, solar elongation at time of capture.
   Rank fields by "expected known asteroids × number of epochs".
2. **Known-object prediction per frame.** Use the backend component *"list
   known asteroids in a frame"* (being built in a separate thread) on the
   frame's WCS footprint and mid-exposure time. Two-body propagation from
   MPCORB is good to arcseconds near the elements' epoch but degrades over
   months/years; for archive frames from previous years use a coarse two-body
   pass with a generous radius (e.g. 2′) then refine candidates with an
   n-body ephemeris (JPL Horizons/ IMCCE SkyBoT queries, or a local
   ASSIST/REBOUND integration), A-5.
3. **Calibrate, solve, extract** (shared with §6, stages 2–5).
4. **Match and measure** predicted known objects against extracted sources;
   record O–C residuals against the precise ephemeris. This is our quality
   yardstick: target **RMS O–C < 0.3″** per axis with Gaia DR3 before any
   submission.
5. **Unknown movers.** Run the moving-object detection from §6 stage 7 on the
   long stares. Anything not matching a known object is a candidate; check it
   against MPChecker/SkyBoT for the frame epoch (objects discovered *after* the
   archive was taken are "known" now but weren't in an old MPCORB snapshot —
   always check against the *current* catalogue).
6. **Report?** Archive astrometry of known objects is acceptable to the MPC if
   timing and quality are verified; it is lower priority but contributes
   precoveries. A potentially new object from archive data alone is rarely
   reportable (single night, no follow-up possible); keep it as an internal
   candidate and check if it was later discovered.

Deliverable of this area: a quantified picture of what our data quality is
(astrometric RMS, timing, limiting magnitude), before we spend telescope time.

## 5. Area 2 — Observation campaign

### 5.1 Campaign types

| Campaign | Purpose | Sky | When | Filter | Exposure |
|----------|---------|-----|------|--------|----------|
| **C0 Observatory-code** | Earn MPC code | 10 numbered NEOs fainter than V 16 | Once per site, ASAP | L | rate-limited (§2.1), 3–5 positions/night, 2 nights |
| **C1 NEOCP follow-up** | Confirm new NEO candidates | Wherever the NEOCP objects are, alt > 30° | Every night, highest priority, within hours of posting | L | t ≤ 2.8″ / rate, stacked |
| **C2 Recovery / arc extension** | Extend arcs of poorly-observed NEOs, PHAs, unusual objects | MPC NEO observing lists, uncertainty maps | Weekly re-plan | L | 60 s subs, 20–60 stacked on mover |
| **C3 Search fields** | Incidental known-object astrometry + discovery chance | Near opposition ±15° of ecliptic, plus low-elongation (60–90°) twilight strips | Dark time, moon > 60° away | L | 5 × 60 s per visit, 4 visits |
| **C4 Light curves** (§7) | Rotation periods, AAVSO | Selected targets | Fill-in, bright moon OK | R or G (or V if added) | 30–120 s continuous |

Filter choice: **L for everything astrometric.** Asteroids are faint and grey;
L has ~3× the throughput of R/G/B. RGB only adds colour (taxonomy hints) and is
not worth the depth loss at first.

Sub length: the mount handles 300 s reliably and 600 s most of the time, but
asteroid work does not need long subs. The sky gives ≈1.5 e⁻/px/s, so even a
30 s sub is sky-limited: N short subs stacked on the mover reach the same
depth as one long sub of the same total time, without trailing, and lose
less to a satellite trail or a guiding glitch. Recommendation: **60 s for
NEO/search work** (C1–C3), 30 s for fast movers, and up to 300 s when a field
is shared with astrophotography and only main-belt objects matter. Shorter
subs cost disk (more frames) and a little readout overhead, which local
processing absorbs.

### 5.2 C3 search cadence, worked example

* Visit = 5 × 60 s subs, stacked on stars → V ≈ 20.5 (SNR 5) per visit, MBA
  trail < 3″.
* Overheads: slew to an adjacent field + settle + plate-solve ≈ 30 s, download
  negligible (USB3) → ≈ 340 s per visit.
* **Each field gets 4 visits spaced ≈ 25 min** (MPC wants ≥ 3 positions per
  night spread over ~1 h; 4 visits gives one spare for clouds/satellites).
* Cycle 5 fields → 28 min per cycle; 4 cycles ≈ 1.9 h for 57 deg².
* A 9 h winter night in Namibia → ≈ 4–5 such blocks ≈ **230–280 deg²/night**
  to V ≈ 20.5 per visit, and V ≈ 21.5 when all 20 subs are shift-and-stacked.
* Repeat the same fields the next clear night (or 2–3 nights later) to link
  multi-night arcs; that is what turns detections into designations.

C1/C2 interrupt C3 whenever a target is up. The night-plan scheduler already
handles altitude/Sun/Moon constraints; it needs new task kinds and dynamic
priority (§5.4).

### 5.3 Sky selection rules

* Ecliptic latitude |β| < 15° (most asteroids), solar elongation > 60° (C3),
  altitude > 30° (airmass < 2), Moon separation > 60° (relax for bright
  targets).
* Avoid Galactic plane |b| < 10° for C3: crowding raises false positives and
  wastes CPU. C1/C2 go wherever the target is.
* Prefer fields with no recent Rubin coverage (Rubin publishes its survey
  progress; Q-4: can we use that feed for field selection?).

### 5.4 Automation

* **Planner (backend).** Extend `night_plan.py` with task kinds
  `neocp_followup`, `recovery`, `survey_field`, `lightcurve`. Inputs:
  * NEOCP list and ephemerides/uncertainty maps (polled every 15 min), MPC NEO
    observing lists, our own candidate list.
  * Fields tiling: pre-computed tiles of 4.0° × 2.6° (small overlap) over the
    sky, stored as rows; reuse the sky grid (schema v27).
  * Constraints and priorities: C1 > C2 > C0 > C3 > C4.
* **Executor (runner + NINA).** The runner's `run` loop is WIP (A-6). Options:
  (a) runner generates NINA Advanced Sequencer JSON per night and NINA runs it;
  (b) use the NINA Target Scheduler plugin fed from Hevelius;
  (c) runner drives NINA via its API task-by-task. Recommendation: **(c) in the
  long run** (needed for NEOCP interrupts), **(a) to start**, Q-5.
* **Time sync.** The capture PC uses stock Windows NTP (w32time). Before C0
  and NEOCP work, tighten it: either configure w32time for frequent polling
  (`SpecialPollInterval` of ~15–60 min, several reliable servers, high-accuracy
  settings) or replace it with a full NTP client (e.g. Meinberg NTP for
  Windows) and, ideally, a GPS receiver as a local time source given the
  limited internet. Target ≤ 0.1 s. Log the measured offset every night
  (`w32tm /stripchart` or `ntpq -p`) and store it with the frames, so every
  measurement carries a known timing uncertainty.
* **Feedback loop.** Pipeline results (limiting mag, FWHM, cloud) feed back into
  the planner so a field with bad data is re-queued.

## 6. Area 3 — Automated analysis and MPC reporting pipeline

### 6.1 Architecture

```
NINA ──FITS──► runner (site PC)            backend (Postgres + API)          web
               │ ingest, calib, solve,  ──► frames, wcs, photometric zp,  ──► review UI
               │ extract, local catalogs     detections, tracklets,           (cutouts,
               │ (Parquet), cutouts          identifications, submissions     blink, approve)
               ▼                                   │
          raw archive (site / NAS)                 └─► ADES PSV ─► MPC submit / WAMO
```

Principle (decided 2026-12-10): **processing happens at the observatory**,
because bandwidth from the site is limited. Raw frames never leave the site
routinely. A night is ~100 × 300 s frames ≈ 12 GB for astrophotography, or
~400 × 60 s ≈ 50 GB for a search night. What goes to the backend per night:

| Item | Size |
|------|------|
| Frame metadata, WCS, quality, zero point | ~5 kB/frame |
| Non-stationary detections only | ~10–50 kB/frame |
| Cutouts of candidates and identified objects (64 × 64 px, 16-bit) | ~8 kB each, a few hundred |
| Total | **≈ 5–25 MB/night** |

Full star catalogs (Parquet, a few MB per frame) stay at the site and can be
fetched on demand. The upload queue must tolerate outages: the runner keeps a
local outbox and retries. NEOCP follow-up needs only a small upload, so a
slow link is fine, but the latency budget (hours) means the processing must
finish on site the same night. Open: what compute is available on site (Q-6,
Q-7).

### 6.2 Stages

| # | Stage | Tooling (proposed) | Output |
|---|-------|--------------------|--------|
| 1 | Ingest | runner `volumes` (exists) | `tasks` row + header metadata |
| 2 | Calibration | own Python (numpy/astropy): master bias/dark/flat library keyed by camera, gain, offset, temp, exposure, filter | calibrated frame (temp) |
| 3 | Plate solve | ASTAP (fast, Windows+Linux) for initial WCS; refine against Gaia DR3 with SIP distortion (order 3–4 needed over 5°), e.g. astropy `fit_wcs_from_points` or SCAMP | WCS in DB (`tasks.he_solved_*` + full WCS blob) |
| 4 | Source extraction | SEP (SExtractor as a library) + PSF-fit centroids for undersampled stars | per-frame catalog (Parquet) |
| 5 | Photometric zero point | ATLAS-RefCat2 or Gaia DR3 (G, BP−RP) per frame | `zp`, `zp_err`, limiting mag per frame |
| 6 | Known-object ID | frame→known asteroids component (other thread) + n-body refinement | identifications with O–C |
| 7 | Unknown-mover detection | see 6.3 | candidate tracklets |
| 8 | Vetting | digest2 (NEO score), Find_Orb (orbit fit and residuals), MPChecker/SkyBoT, human review UI | accepted tracklets |
| 9 | Reporting | ADES PSV writer, MPC `submit_psv` (test endpoint first) | submission record |
| 10 | Feedback | MPC Submission Status and WAMO APIs; MPC residuals | quality metrics per station |

### 6.3 Moving-object detection

The detailed design of detection, linking and its schema lives in a companion
document, `doc/moving-object-linker.md` (draft PR #125). This section is the
summary; where the two differ, the linker document wins for its scope.

Three methods, implemented in this order:

1. **Catalog-based linking (bright movers).** Remove sources that are stationary
   across the visit set (matched within 1″); remaining "transients" from ≥ 3
   visits are linked by fitting linear motion (rate 0.1–100″/min, residuals
   < 1″). Cheap, deterministic, finds everything above the single-visit limit
   (~V 20.5). Classic Pan-STARRS/ATLAS-style tracklets.
2. **Difference imaging** against a deep template built from our own stacked
   archive of the same field (we often have hours of it). Better in crowded
   fields and near galaxies/nebulae.
3. **Synthetic tracking (shift-and-stack)** over a grid of trial velocities for
   faint movers (+1–1.5 mag). Grid spacing must keep the smear under FWHM/2:
   for a 1 h stack that is ~1.4″/h steps; a main-belt rate box of ±60″/h needs
   ~7,000 trial vectors on 61 Mpx frames. GPU territory (CuPy), Q-7. Tycho
   Tracker (commercial, Windows) does this today and is a useful baseline to
   validate our own results against.

Later: a real/bogus classifier on cutouts, trained on our own vetted history.

### 6.4 Data model additions (backend, new migrations)

The linker document proposes schema v28 (`frame_analysis`, `frame_groups`,
`detections`, `tracklets`, `tracklet_detections`, `telescopes.mpc_code`).
This list adds what the wider pipeline needs on top of it:

* `frames_wcs` — full WCS/SIP per task, solve RMS, number of reference stars.
* `calibration_masters` — path, type, camera, gain, offset, temp, exptime,
  filter, date range.
* `frame_quality` — FWHM, eccentricity, zp, limiting mag, sky, cloud flag.
* `detections` — task_id, x, y, ra, dec, mag, mag_err, snr, fwhm, flags, trail
  length/angle. Only non-stationary sources; star catalogs stay in Parquet.
* `tracklets` and `tracklet_detections` — our temporary designation (`trkSub`,
  ≤ 7 chars, unique), rate, PA, linked asteroid (nullable), digest2 score,
  review state.
* `mpc_submissions` — ADES text, endpoint, submission id, timestamps, status,
  WAMO results.
* `observatory_codes` — site ↔ MPC code (or `XXX` while pending).

### 6.5 MPC reporting rules that drive the design (verified Dec 2026)

* **Format: ADES.** The MPC accepts ADES XML or PSV via web form or `curl`
  (`https://minorplanetcenter.net/submit_psv`, test endpoint
  `submit_psv_test`). **From 30 Dec 2026 only ADES version 2022 is accepted**
  for ADES submissions. The old 80-column (MPC1992) format is still accepted for
  coded stations but is not allowed for new-code applications, so we write
  only ADES v2022 PSV.
* **Per object per night: 3–5 positions**, spread over ~1 h; single positions
  get the batch returned. **Duplicate timestamps within a tracklet are rejected
  at ingest from 12 Nov 2026.**
* Time = **mid-exposure UTC**; trailed objects: report the trail midpoint (or
  both ends, not both styles).
* `mode=CMO` (CMOS sensor). Astrometric catalog: Gaia DR3 (`astCat=Gaia3`); report uncertainties
  (`rmsRA`, `rmsDec`) from the fit, and magnitudes measured per frame with
  `band`/`photCat` (A-7: L-filter photometry calibrated to Gaia G is reported as `band=G`;
  per the linker document, the C/L/R/V band codes are deprecated).
* Header: observatory code, observers, measurers, telescope description,
  contact (named person, postal address, e-mail).
* NEOCP objects carry their NEOCP designation; new NEO candidates are submitted
  separately and flagged (`obj_type=NEO`/"NEO CANDIDATE"). MPC expects you to
  **prove good astrometry on known objects before reporting discoveries**, and
  plans stricter approval of observers/programmes; the MPC also explicitly
  holds observers responsible for automated (incl. AI) results. Hence the
  human-review gate stays on for discoveries permanently.
* Never submit preliminary measurements to be "improved later".

### 6.6 Observatory code campaigns (C0) — both sites

**Status (2026-12-10):** neither Tomek's Namibia telescope nor Borówka has an
MPC observatory code. Neighbouring observatories at Hakos have their own codes,
but those belong to other operators; we apply for our own. Without a code
nothing else in §6 can be submitted, so **C0 is the first observing campaign
at each site** and gates Phase 3.

**MPC requirements (Dec 2026).** Submit, in a **single ADES submission using
code `XXX`**, astrometry of **≥ 10 numbered NEOs, each fainter than V 16, each
on two nights** (preferably < 1 week apart; the 10 objects need not share the
same nights), **3–5 positions per object per night** (single positions get the
whole batch rejected; more than 5 is not useful), at least one magnitude per
object per night, and a comment line
`Long. … E, Lat. … N, Alt. …m, Google Earth` (coordinates to 0.1″ or better,
WGS-84, east longitude, altitude above mean sea level). The same day, fill in
the new-code request form with the submission id from the acknowledgement
e-mail and the same coordinates. Observatory name must not be a living
person's name. Codes are assigned manually, roughly weekly; large residuals
mean no code; check WAMO for rejections, and reply on the MPCHLP thread after
two weeks of silence.

**Campaign plan, per site.**

1. *Prerequisites* (before the first night):
   * Site coordinates to 0.1″ (GPS or Google Earth, WGS-84) and altitude.
   * Capture PC on NTP/GPS time, offset logged (Q-2).
   * Calibration masters for the chosen exposure; Phase 1 astrometric core
     working on archive frames with RMS O–C < 0.3″ on known objects.
   * ADES v2022 PSV writer, validated on `submit_psv_test`.
2. *Target selection* (Hevelius): numbered asteroids with q < 1.3 AU (derived
   from `a`, `e` in the `asteroids` table), predicted V 16.0–18.5, altitude >
   35° for ≥ 1.5 h, motion < 5″/min (keeps trailing small with 30–60 s subs),
   Moon > 40° away. Prefer objects with small ephemeris uncertainty. Pick
   ~14–16 candidates so clouds or a bad night still leave 10 with two nights.
   Implementation: a `--neo` / q filter on `asteroid visible`, plus an n-body
   ephemeris check for the chosen few.
3. *Observing*: per object per night, 4–5 frames (L, 30–60 s, chosen so the
   trail stays < 1 FWHM) spaced ≥ 10–15 min apart, so the 3–5 reported
   positions show clear motion. The wide field often holds 2+ NEOs of a night's
   list only by luck; plan one pointing per object. Rough budget: 10 objects ×
   5 visits × ~1.5 min ≈ 75 min of telescope time per night, so both nights
   fit alongside normal imaging. Second night 1–6 nights later.
4. *Reduction and check*: measure, compare to JPL Horizons; drop any position
   with |O–C| > 1″; confirm every object still has ≥ 3 good positions on both
   nights and a magnitude each night.
5. *Submission*: one ADES submission (code `XXX`, comment line), then the
   request form the same day. Store the submission id and status in
   `mpc_submissions`; when the code arrives, set `telescopes.mpc_code`.

**Namibia (now).** Southern-hemisphere numbered NEOs at V 16–18.5 are easily
within reach (single 60 s frame SNR ≥ 10 to V ≈ 19). Start as soon as Phase 1
residuals are good; the archive work and C0 can overlap. Consider running C0
in dark time just after the new Moon to maximise target choice.

**Borówka (when the rig is ready).** Same procedure, separate code (different
site). It needs its own coordinates, telescope description, and its own
residual check, since its optics and seeing will differ. Plan it for the first
stretch of clear weather after commissioning; Polish winters may make two
nights within a week the hard part, so keep a larger candidate list (~20).

### 6.7 Automation levels

| Level | Known objects | NEOCP | New candidates |
|-------|---------------|-------|----------------|
| L0 (start) | human approves each batch | human | human |
| L1 (after ~3 months of clean residuals) | auto-submit | human, one click | human |
| L2 | auto | auto if digest2 and Find_Orb checks pass | human, always |

## 7. Area 4 — Variable stars (AAVSO) and asteroid light curves

### 7.1 Feasibility with LRGB

* Every survey frame contains thousands of stars, incl. many VSX variables.
  The field is large enough for good ensemble comparison stars.
* **Filter problem:** AAVSO wants standard-system magnitudes. With LRGB:
  * L → report as `CV` (clear, V-zero-point comps); acceptable but lowest
    scientific value.
  * G → `TG`, R → `TR`, B → `TB` (tri-colour codes); usable, transformation
    coefficients needed for `TRANS=YES`.
  * Recommendation: **add a photometric filter** (Johnson V, or Sloan g′/r′) to
    the Borówka rig from the start; consider swapping SII for V in Namibia
    (Q-9).
* Undersampling (§2.1) limits photometric precision to perhaps 0.01–0.02 mag
  for bright stars; fine for most variable-star work but not for exoplanet
  transits at the mmag level (Q-10).
* Saturation: 60 s at f/2.8 saturates around V ≈ 10–11 (estimate); bright
  variables need short subs or defocus. C4 sessions set their own exposure.

### 7.2 Pipeline reuse

Stages 1–5 are identical. Add:

* Cross-match per-frame catalogs with **AAVSO VSX** (variables) and **VSP/APASS
  or ATLAS-RefCat2** (comparison stars); ensemble photometry with a check star.
* Store light curves per star (time series in Parquet; summary in Postgres).
* Export **AAVSO Extended File Format**: header `#TYPE=Extended`, `#OBSCODE`,
  `#SOFTWARE=hevelius x.y`, `#DELIM`, `#DATE=JD` (mid-exposure),
  `#OBSTYPE=CCD`; fields STARID, DATE, MAGNITUDE, MAGERR, FILTER, TRANS, MTYPE,
  CNAME (`ENSEMBLE`), CMAG, KNAME, KMAG, AIRMASS, GROUP, CHART, NOTES. Upload
  via WebObs (manual at first). Requires an AAVSO observer code (Q-11).
* Asteroid light curves: same photometry on the known-object identifications
  of §6; export to ALCDEF format; target selection from LCDB gaps.

Priority: after Phase 3. Most of the code is shared, so the incremental cost is
mostly the comparison-star logic and the exporter.

## 8. Roadmap

| Phase | Content | Exit criterion |
|-------|---------|----------------|
| **0 Inventory** | Archive report (fields, filters, epochs, expected known asteroids per frame via backend DB). Check PC time sync history. | We know which archive sets are worth processing |
| **1 Astrometric core** | Calibration library, ASTAP + Gaia SIP refinement, SEP extraction, zero points, known-object ID with n-body refinement, O–C report | RMS O–C < 0.3″ on ≥ 100 known objects; measured limiting mag |
| **2 Observatory code (Namibia)** | C0 campaign (§6.6): NEO target selector, ADES v2022 writer, test endpoint, `XXX` submission + request form | MPC code for Namibia |
| **3 Routine reporting** | Known-object submissions (L0→L1), NEOCP poller + follow-up scheduling, review UI in hevelius-web, WAMO feedback | Weekly submissions, NEOCP confirmations |
| **4 Search** | C3 fields, catalog linking, difference imaging, then GPU shift-and-stack; multi-night linking; Find_Orb/digest2 vetting | First own designations / NEO candidate reports |
| **5 Photometry** | VSX/ensemble photometry, AAVSO export, ALCDEF light curves | First accepted AAVSO submission |
| **6 Borówka** | Second rig onboarded, C0 campaign for Borówka (§6.6), two-station confirmation | MPC code for Borówka |

## 9. Assumptions

* **A-1** Namibia site ≈ −23.2°, 16.3° E, 1800 m (from backend test fixtures).
  Precise WGS-84 to 0.1″ needed for the MPC.
* **A-2** Limiting magnitudes in §2.1 are a model estimate (±0.5 mag).
* **A-3** Rubin will not rapidly cover fast movers, low elongation and the far
  north; revisit yearly.
* **A-4** Tens to hundreds of known asteroids per near-ecliptic frame;
  replace with measured numbers in Phase 0.
* **A-5** Two-body MPCORB propagation is adequate for a coarse cut only;
  identification needs n-body ephemerides.
* **A-6** The runner `run` loop is not production-ready; the archive and
  `volumes` path is the dependable part today.
* **A-7** L-filter magnitudes calibrated to Gaia G are reported as band `G`
  (consistent with the linker document); re-check ADES valid values at
  implementation time.

## 10. Open questions

* **Q-1** Borówka rig: optics, camera, filters, mount, timeline?
* **Q-2** ~~Time sync?~~ Answered 2026-12-10: stock Windows NTP. Action: tighten and log it (§5.4); verify how NINA stamps DATE-OBS (start vs. mid).
* **Q-3** Are per-session darks/flats kept for archive subframes?
* **Q-4** Use Rubin survey-progress data for field selection?
* **Q-5** NINA execution model: generated sequences vs. live API control?
* **Q-6** ~~Bandwidth?~~ Answered 2026-12-10: limited, so processing is local. Still open: which machine does it (the NINA PC or a separate box), its CPU/RAM/disk, and the actual link speed.
* **Q-7** Is a GPU available (site or home) for synthetic tracking?
* **Q-8** ~~Existing MPC code?~~ Answered 2026-12-10: neither site has one (neighbouring Hakos observatories do, but they are not ours). Still open: names to list as observers and measurers, and the observatory names for the request forms.
* **Q-9** Willing to replace a narrowband filter with V (or g′/r′)?
* **Q-10** Interest in exoplanet transits (needs defocus, different setup)?
* **Q-11** Existing AAVSO observer code?
* **Q-12** How much telescope time per month can go to asteroid work vs.
  astrophotography? (Drives how fast Phases 2–4 can move.)

## 11. Decision log

| Date | Decision |
|------|----------|
| 2026-12-10 | Processing runs at the observatory; only metadata, detections and cutouts are uploaded (§6.1). Archive subs are 180–300 s bin 1. Stock Windows NTP is enough for main-belt astrometry; tighten it before NEO work. |
| 2026-12-10 | Neither site has an MPC code; code-acquisition campaigns (C0) are an explicit phase for each site (§6.6). |
| 2026-12-10 | v0.1 drafted. Report in ADES v2022 PSV only. L filter for astrometry. Pixel work stays near the data; backend stores catalogs/metadata. |

## 12. References

* MPC — Reporting observations: https://docs.minorplanetcenter.net/mpc-ops-docs/astrometry/reporting-observations/
* MPC — Observatory codes: https://docs.minorplanetcenter.net/mpc-ops-docs/observatory-and-program-codes/observatory-codes/
* MPC — Command-line submissions: https://docs.minorplanetcenter.net/mpc-ops-docs/observations/command-line-submissions/
* MPC — ADES format: https://docs.minorplanetcenter.net/mpc-ops-docs/observations/ades-format/
* MPC newsletter, Oct 2026 (ADES v2022 mandatory 30 Dec 2026; duplicate timestamps): https://buttondown.com/MPC_newsletter/archive/newsletter-october-2026/
* AAVSO Extended File Format: https://aavso.org/node/76453
* Rubin — LSST update 2026-07-17: https://www.rubin.community/t/lsst-update-2026-07-17/12305
* Rubin — 11,000 new asteroids: https://rubinobservatory.org/news/11000-new-asteroids
* Epsilon-180ED specs: https://astropixels.com/bifrost/tak_e180.html
* Companion: `doc/moving-object-linker.md` (PR #125)
* Existing Hevelius docs: `doc/asteroids.md`, `doc/commands.md` (night plan, task search)
