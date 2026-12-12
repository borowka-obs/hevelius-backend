# Observatory Nightly Report — Design (draft)

Status: **draft, under discussion**. This document is meant to be worked on together.
Open questions are numbered **❓ Q1, Q2, …** where they come up and are listed again in §11,
so they can be answered one by one (e.g. "Q4: two rows"). Answered questions move to §12.

## 1. Goal

Record and report, for every night, three things:

1. **Sky** — how good the sky was for astronomy (seeing, darkness, moon).
2. **Weather** — what the weather was (cloud cover, wind, humidity, temperature, rain/snow).
3. **Observatory** — what the observatory actually did (roof open/closed, exposures taken,
   instruments active).

Two kinds of views are needed:

- **Night view** — one night in detail, similar to the Clear Sky Chart used as the starting
  reference (one row per parameter, one coloured cell per time slot).
- **Long-term view** — weeks, months, and later years, where each night is **aggregated** into
  one (or a few) cells with fewer details. Initial target: a month view. Must scale to
  multi-year views without changing the storage model.

Putting weather and observatory activity side by side should answer questions such as
"how many clear nights did we have in November and how many of them did we use?".

## 2. Reference: Clear Sky Chart

The starting point is a Clear Sky Chart (A. Danko) style display: hours run left to right,
a vertical red line marks midnight, each row is a parameter, and colour encodes the value.
Its groups are "Sky" (cloud cover, transparency, seeing, darkness) and "Ground" (smoke,
wind, humidity, temperature).

Changes relative to that chart:

| Clear Sky Chart | This design |
|-----------------|-------------|
| Sky: Cloud Cover | moved to **Weather** |
| Sky: Transparency | **removed** |
| Sky: Seeing | kept in **Sky** |
| Sky: Darkness | kept in **Sky** |
| — | **Moon** added to **Sky** |
| Ground → renamed **Weather** | |
| Ground: Smoke | **removed** |
| Ground: Wind, Humidity, Temperature | kept in **Weather** |
| — | **Rain/Snow** added to **Weather** |
| — | new group **Observatory**: Roof, Observations, Instruments |

Note: the Clear Sky Chart is a *forecast*. Our report is a *record* of what happened;
forecasts are out of scope (see §4.4).

## 3. Definitions

### 3.1 What is a "night"

A night is identified by the **local calendar date of the evening** it starts on
(e.g. night `2026-12-11` = evening of 11 Dec to morning of 12 Dec), in the site's timezone
(`telescopes.timezone`, added in schema v26).

Proposed window: **local noon to local noon**, so a night always has the same number of
slots and nothing falls between two nights. The interesting part (astronomical dusk to
dawn) is highlighted inside that window.

- **❓ Q1:** noon-to-noon, or a tighter window such as sunset −1 h to sunrise +1 h?
  Noon-to-noon is simpler to store and aggregate; a tighter window is more compact to display.

### 3.2 Observatories (sites)

**Decided:** the backend gets a new **observatory** (site) entity, and each telescope belongs
to one observatory. Weather, sky and roof state belong to the observatory; exposures belong to
telescopes; instruments can belong to either (a camera on a telescope, or an all-sky camera
or weather station on the observatory).

Current and near-future setup:

| Observatory | Telescopes | Other instruments | Weather source |
|-------------|------------|-------------------|----------------|
| **Borówka** | 2, third planned | — | low-quality station, not ASCOM; to be replaced |
| **Borówka South** (Hakos) | 1, second being shipped | all-sky camera planned | Lunatico CloudWatcher (ASCOM) |

Today location (`lat`, `lon`, `alt`) and `timezone` are columns on `telescopes`. Sketch:

```sql
CREATE TABLE observatories (
    obs_id     serial PRIMARY KEY,
    name       varchar(64) NOT NULL UNIQUE,   -- 'Borówka', 'Borówka South'
    lat        float,
    lon        float,
    alt        float,
    timezone   varchar(64) NOT NULL DEFAULT 'UTC',
    active     boolean NOT NULL DEFAULT true
);
ALTER TABLE telescopes ADD COLUMN obs_id int REFERENCES observatories(obs_id);
```

Observatory-level instruments (weather station, all-sky camera, roof controller) need their own
records too, so the runner knows which ASCOM device to read and the report can count them:

```sql
CREATE TABLE obs_devices (
    device_id   serial PRIMARY KEY,
    obs_id      int NOT NULL REFERENCES observatories(obs_id),
    kind        varchar(32) NOT NULL,   -- 'weather', 'safety', 'roof', 'allsky', ...
    name        varchar(64) NOT NULL,   -- 'CloudWatcher'
    ascom_id    varchar(128),           -- ASCOM ProgID, e.g. 'ASCOM.AAG_CloudWatcher.ObservingConditions'
    active      boolean NOT NULL DEFAULT true
);
```

- **❓ Q2:** should `lat`/`lon`/`alt`/`timezone` move from `telescopes` to `observatories`
  (single source of truth), or stay on telescopes too (e.g. for telescopes not in any
  observatory)? Proposal: move them, and keep `obs_id` NOT NULL after migration.
- **❓ Q3:** is the report one per observatory with the Observatory group summed over its
  telescopes, or one per observatory with one Observations sub-row per telescope?
  Proposal: summed by default, per-telescope rows expandable in the night view.
- **❓ Q4:** should telescope-attached cameras and sensors (`sensors` table) and observatory
  devices (`obs_devices`) be merged into one "instruments" model, or kept separate?

### 3.3 Time resolution

- **Night view:** fixed slots. Proposal: **15 min** slots (96 per noon-to-noon night),
  displayed as 1 h columns by default with the finer detail available on zoom/hover.
- **Long-term view:** **one cell per night** per parameter (see §6 for how each parameter is
  reduced to a single value).

- **❓ Q5:** 15 min, 10 min or 1 h as the night-view resolution? Weather stations
  typically sample every 1–5 min; storing raw samples is cheap at this scale (see §5.3).

## 4. Report contents

Each parameter has: a source, a unit, a display scale (colour bins), and a nightly aggregate.
The colour scales below are first proposals, loosely following the Clear Sky Chart
(dark blue = good, white/red = bad).

### 4.1 Sky

| Parameter | Meaning | Source | Unit / scale |
|-----------|---------|--------|--------------|
| **Seeing** | atmospheric steadiness | measured: FWHM of our own frames (`tasks.fwhm`, `he_fwhm`, converted to arcsec via pixel scale); or ASCOM `StarFWHM` if a device provides it | arcsec; bins e.g. <1.5, 1.5–2, 2–2.5, 2.5–3, 3–4, >4 |
| **Darkness** | how dark the sky is | computed from Sun altitude (+ Moon); measured if a device provides ASCOM `SkyQuality` (SQM) | limiting magnitude or mag/arcsec²; day / civil / nautical / astronomical twilight / night |
| **Moon** | Moon interference | computed (ephemeris) | altitude (above/below horizon) and illuminated fraction (%) |

Notes:

- Seeing measured from frames only exists when we were imaging, and FWHM depends on focus,
  guiding, optics and altitude, so it is a proxy. Empty cells must be shown as "no data",
  not as bad seeing.
- Darkness and Moon are fully computable for any date, past or future, so they never have gaps.
  Both can be computed on the fly instead of being stored.
- **❓ Q6:** do we have (or plan) an SQM or a seeing monitor at either observatory? If yes,
  they replace the computed/proxy values. (The all-sky camera at Hakos might give a sky
  brightness estimate too.)
- **❓ Q7:** Moon display: one row (colour = illumination, blank when below horizon), or
  two rows (altitude, phase)? A single row is closer to the chart's compact style.
- **❓ Q8:** should Darkness include the Moon's contribution (as the Clear Sky Chart does),
  given Moon now has its own row?

### 4.2 Weather

| Parameter | Source | Unit / scale |
|-----------|--------|--------------|
| **Cloud cover** | ASCOM `CloudCover`, or derived from `SkyTemperature` − `Temperature` (CloudWatcher IR sensor); later possibly the all-sky camera | % or clear / cloudy / overcast |
| **Wind** | ASCOM `WindSpeed`, `WindGust` | m/s (or km/h), average and gust |
| **Humidity** | ASCOM `Humidity`, `DewPoint` | % RH; also useful: dew point margin (temp − dew point) |
| **Temperature** | ASCOM `Temperature` | °C |
| **Rain/Snow** | ASCOM `RainRate`; ASCOM SafetyMonitor `IsSafe` as a supporting signal | none / wet / rain / snow; mm/h if available |

**Decided:** all weather data comes from **ASCOM devices** (the `ObservingConditions` interface,
plus `SafetyMonitor` where useful), read by **hevelius-runner** from a configured device and
reported to the backend. Each ASCOM property is optional for a driver, so the report shows
"no data" for whatever a given device does not implement.

- Borówka South (Hakos): Lunatico CloudWatcher, ASCOM-compatible.
- Borówka: current station is not ASCOM-compatible and will be replaced. Until then Borówka
  has no Weather group data.

- **❓ Q9:** which ASCOM properties does the CloudWatcher driver at Hakos actually provide
  (does it have the anemometer option)? This decides which Weather rows Hakos can fill.
- **❓ Q10:** do we distinguish rain from snow, or just "precipitation"? `RainRate` does not
  tell them apart; a simple rule would be "precipitation and temperature below ~1 °C = snow".
- **❓ Q11:** is there a preferred replacement station for Borówka? Choosing one with a
  full ASCOM `ObservingConditions` driver (wind, rain, cloud) would give both sites the same rows.

### 4.3 Observatory

| Parameter | Meaning | Source | Display |
|-----------|---------|--------|---------|
| **Roof** | open / closed (and opening/closing, error) | roof controller via runner (ASCOM Dome/roll-off roof driver, NINA safety monitor) | two colours; fraction open per slot |
| **Observations** | number of exposures taken | backend: `tasks` with `he_obsstart` in the slot (already in the DB); later possibly per-frame records | count per slot; colour by count |
| **Instruments** | number of active telescopes, cameras and other sensors | runner heartbeat / status reports | count per slot, e.g. "3/4 active" |

Notes:

- *Observations* can be computed from data we already have today, so it is a good first step.
- **❓ Q12:** should exposures count only science frames, or also calibration
  (flats/darks/bias)? Should integration time (sum of exposure seconds) be shown next to
  the count? Integration time is probably the more useful long-term metric.
- **❓ Q13:** definition of "active" for an instrument: powered on, connected in NINA,
  or actually used (took a frame) in that slot?
- **❓ Q14:** what controls the roof at each observatory, and does it have an ASCOM Dome
  driver the runner could read (`ShutterStatus`)?

### 4.4 Forecast vs record

**Decided:** no forecasts. The report is historical only. (Darkness and Moon are computed and
could be shown for future nights, but that is not a goal.)

## 5. Data model (proposal)

### 5.1 Raw samples

One generic time-series table instead of a table per sensor, so new parameters do not need
schema changes:

```sql
CREATE TABLE env_samples (
    obs_id    int          NOT NULL,      -- observatory, see §3.2
    metric    varchar(32)  NOT NULL,      -- 'temperature', 'wind', 'wind_gust', 'humidity',
                                          -- 'cloud_sky_temp', 'rain', 'roof', 'instruments', ...
    device_id int          NOT NULL,      -- obs_devices row the value came from
    ts        timestamptz  NOT NULL,
    value     float,                       -- numeric value (roof: 0 closed, 1 open)
    PRIMARY KEY (obs_id, metric, device_id, ts)
);
```

Computed values (darkness, Moon) are not stored. Exposure counts come from `tasks`.

### 5.2 Nightly summary

A pre-aggregated table filled once a night has ended (and refilled if late data arrives),
so that month/year views never touch raw samples:

```sql
CREATE TABLE night_summary (
    obs_id      int         NOT NULL,
    night       date        NOT NULL,     -- local date of the evening
    metric      varchar(32) NOT NULL,
    value       float,                     -- the single per-night value (see §6)
    min_value   float,
    max_value   float,
    coverage    float,                     -- fraction of the dark window with data (0..1)
    PRIMARY KEY (obs_id, night, metric)
);
```

The night view itself can either read raw samples and bin them on the fly, or read a
third table of per-slot aggregates (`night_slots`). Proposal: bin on the fly first, add
`night_slots` only if it turns out to be slow.

### 5.3 Volume and retention

At 1 sample/min for ~10 metrics, raw data is ~5 M rows/year; the nightly summary is
~4 k rows/year. Both are small for PostgreSQL.

- **❓ Q15:** keep raw samples forever, or downsample after N months (e.g. keep 5 min
  averages)? Given the volumes, "keep everything" is a reasonable start.
- **❓ Q16:** TimescaleDB extension vs plain PostgreSQL? Plain PostgreSQL with an
  `(obs_id, metric, ts)` index looks sufficient at this scale.

## 6. Aggregation: one value per night

For long-term views each parameter is reduced over the **dark window** (astronomical dusk to
dawn; **❓ Q17:** or nautical, or a configurable Sun altitude?):

| Parameter | Nightly value (proposal) |
|-----------|--------------------------|
| Seeing | median FWHM (arcsec) of frames taken that night |
| Darkness | hours of astronomical darkness |
| Moon | illuminated fraction at midnight, plus hours Moon is up during darkness |
| Cloud cover | **clear hours** during darkness (more useful than an average %) |
| Wind | max gust and/or hours above a threshold |
| Humidity | max %, or hours above a dew threshold |
| Temperature | min (and range) |
| Rain/Snow | yes/no, or hours with precipitation |
| Roof | hours open |
| Observations | number of exposures (and integration time) |
| Instruments | max number active |

Possibly the most useful single long-term derived figure: **"usable night"** classification
(e.g. ≥ N clear dark hours) and **"used night"** (roof opened / exposures taken).
Utilisation = used / usable.

- **❓ Q18:** which of the above are the right per-night reductions? Some may need two
  values (e.g. Moon phase *and* moon-up hours).
- **❓ Q19:** thresholds for "clear", "windy", "too humid", "usable night": per-observatory
  configuration?

## 7. Presentation

- **Night view** (hevelius-web): Clear-Sky-Chart-like grid. Rows grouped Sky / Weather /
  Observatory, columns are time slots from noon to noon, midnight marker, dark window
  highlighted, tooltip with exact values.
- **Month view**: one column per night (28–31 columns), same rows, each cell coloured by the
  nightly value from §6. Clicking a column opens that night's view. Row totals at the right
  (e.g. 12 clear nights, 9 nights observed, 1834 exposures).
- **Year view** (later): calendar heatmap or 12 month-rows per parameter; same
  `night_summary` data, no new storage.
- **Text/email report** (optional): a morning summary of last night.

- **❓ Q20:** should the backend render images (PNG/SVG, as the Clear Sky Chart does, handy
  for email and embedding) or only provide JSON for hevelius-web to draw?
- **❓ Q21:** morning email summary: wanted? (SMTP is already configured for password reset.)

## 8. API (sketch)

```
GET  /api/report/night?obs=1&night=2026-12-11[&slot=15]
     -> { night, site, window:{start,end,dusk,dawn}, slots:[ts...],
          groups:{ sky:{seeing:[...],darkness:[...],moon:[...]},
                   weather:{cloud:[...],wind:[...],humidity:[...],temperature:[...],precip:[...]},
                   observatory:{roof:[...],observations:[...],instruments:[...]} } }

GET  /api/report/range?obs=1&from=2026-11-01&to=2026-11-30
     -> one entry per night with the §6 values

GET/POST/PUT /api/observatories, /api/observatories/{id}/devices   (CRUD, also in the CLI)

POST /api/env/samples          (runner pushes batches of samples)
```

The exact shapes will go into `api/openapi.yaml` once the content above is agreed.

## 9. Data collection

- **Decided:** **hevelius-runner** (Windows PC at the observatory) reads the configured ASCOM
  device(s) (ObservingConditions, SafetyMonitor, possibly Dome) and pushes batches to
  `POST /api/env/samples`, buffering locally when the backend is unreachable. The device list
  comes from `obs_devices` in the backend, or from the runner's local config.
- Weather must be recorded every night, including cloudy nights when nothing is imaged, so
  this needs a runner mode that runs continuously (e.g. `hevelius-runner monitor` as a
  Windows service or scheduled task), independent of the observing sequence.
- A **backend job** (cron or `hevelius` CLI command) computes `night_summary` after each night.

- **❓ Q22:** read ASCOM devices directly (COM on the same PC, which may conflict with NINA
  holding the same device), or through ASCOM Alpaca / ASCOM Remote, which lets NINA and the
  runner share a device? Most drivers allow only one COM client at a time unless a hub is used.
- **❓ Q23:** monitoring inside the existing runner process, or a separate `monitor` command/
  service in the same repo? Proposal: separate command in the same repo, so it can run 24/7
  while observing runs are started and stopped.
- **❓ Q24:** backfill: is there historical weather data (CloudWatcher logs, NINA logs) worth
  importing, so the long-term view starts with history rather than empty?

## 10. Suggested phases

1. **Observatories:** `observatories` table, `telescopes.obs_id`, `obs_devices`, API and CLI.
2. **Computed + existing data only:** Darkness, Moon, Observations (from `tasks`), Seeing proxy
   (from FWHM). No hardware integration yet. Night and month views.
3. **Weather ingestion:** `env_samples`, runner ASCOM monitor, Weather group. Hakos first
   (CloudWatcher), Borówka once its station is replaced.
4. **Observatory status:** roof and instruments from the runner.
5. **Long-term:** year view, usable/used night statistics, optional email summary.

## 11. Open questions

1. **Q1** Night window: noon-to-noon vs sunset/sunrise based (§3.1).
2. **Q2** Move location and timezone from `telescopes` to `observatories`? (§3.2)
3. **Q3** Observatory group summed over telescopes, or per-telescope rows? (§3.2)
4. **Q4** One "instruments" model for telescope sensors and observatory devices? (§3.2)
5. **Q5** Night-view slot resolution (§3.3).
6. **Q6** SQM or seeing monitor planned? (§4.1)
7. **Q7** Moon as one row or two (§4.1).
8. **Q8** Moon included in Darkness? (§4.1)
9. **Q9** Which ASCOM properties the Hakos CloudWatcher provides (§4.2).
10. **Q10** Rain vs snow (§4.2).
11. **Q11** Replacement station for Borówka (§4.2).
12. **Q12** Exposure counting rules; integration time (§4.3).
13. **Q13** Definition of an "active" instrument (§4.3).
14. **Q14** Roof controllers and ASCOM Dome drivers (§4.3).
15. **Q15** Raw sample retention (§5.3).
16. **Q16** TimescaleDB or plain PostgreSQL (§5.3).
17. **Q17** Dark window definition for aggregation (§6).
18. **Q18** Per-night reductions (§6).
19. **Q19** Thresholds, per observatory? (§6)
20. **Q20** Server-rendered images (§7).
21. **Q21** Morning email summary (§7).
22. **Q22** ASCOM COM vs Alpaca, sharing devices with NINA (§9).
23. **Q23** Monitoring inside the runner or a separate command/service (§9).
24. **Q24** Historical backfill (§9).

## 12. Decisions

| # | Decision | Date |
|---|----------|------|
| D1 | Add an observatory (site) entity; telescopes belong to one. Two observatories: Borówka (2 telescopes, third planned) and Borówka South / Hakos (1 telescope, second shipping, all-sky camera planned). | 2026-12-12 |
| D2 | Weather data comes from ASCOM devices read by hevelius-runner. Hakos: Lunatico CloudWatcher. Borówka: current non-ASCOM station to be replaced. | 2026-12-12 |
| D3 | No forecasts; the report is historical only. | 2026-12-12 |
