# Observatory Nightly Report — Design (draft)

Status: **draft, under discussion**. This document is meant to be worked on together.
Items marked **❓ OPEN** are deliberately undecided; please comment on the PR or edit
the document directly.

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

Note: the Clear Sky Chart is a *forecast*. Our report is primarily a *record* of what
happened (see §4.4 for whether forecasts are in scope).

## 3. Definitions

### 3.1 What is a "night"

A night is identified by the **local calendar date of the evening** it starts on
(e.g. night `2026-12-11` = evening of 11 Dec to morning of 12 Dec), in the site's timezone
(`telescopes.timezone`, added in schema v26).

Proposed window: **local noon to local noon**, so a night always has the same number of
slots and nothing falls between two nights. The interesting part (astronomical dusk to
dawn) is highlighted inside that window.

- **❓ OPEN:** noon-to-noon, or a tighter window such as sunset −1 h to sunrise +1 h?
  Noon-to-noon is simpler to store and aggregate; a tighter window is more compact to display.

### 3.2 Site vs telescope

Today location (`lat`, `lon`, `alt`) and `timezone` are columns on `telescopes`; there is no
"site" or "observatory" entity. Weather and roof state belong to a site, while exposures and
instruments belong to telescopes.

- **❓ OPEN:** add a `sites` table (one row per observatory, telescopes reference it), or key
  reports by telescope and treat telescopes sharing coordinates as one site? A `sites` table
  looks cleaner, especially if more than one roof or more than one location appears.
- **❓ OPEN:** is the report one per site (all its telescopes summed in the Observatory
  group), or one per telescope, or a site report with one Observatory sub-row per telescope?

### 3.3 Time resolution

- **Night view:** fixed slots. Proposal: **15 min** slots (96 per noon-to-noon night),
  displayed as 1 h columns by default with the finer detail available on zoom/hover.
- **Long-term view:** **one cell per night** per parameter (see §6 for how each parameter is
  reduced to a single value).

- **❓ OPEN:** 15 min, 10 min or 1 h as the stored night-view resolution? Weather stations
  typically sample every 1–5 min; storing raw samples is cheap at this scale (see §5.3).

## 4. Report contents

Each parameter has: a source, a unit, a display scale (colour bins), and a nightly aggregate.
The colour scales below are first proposals, loosely following the Clear Sky Chart
(dark blue = good, white/red = bad).

### 4.1 Sky

| Parameter | Meaning | Source | Unit / scale |
|-----------|---------|--------|--------------|
| **Seeing** | atmospheric steadiness | measured: FWHM of our own frames (`tasks.fwhm`, `he_fwhm`, converted to arcsec via pixel scale); optionally a forecast | arcsec; bins e.g. <1.5, 1.5–2, 2–2.5, 2.5–3, 3–4, >4 |
| **Darkness** | how dark the sky is | computed from Sun altitude (+ Moon); optionally measured by an SQM | limiting magnitude or mag/arcsec²; day / civil / nautical / astronomical twilight / night |
| **Moon** | Moon interference | computed (ephemeris) | altitude (above/below horizon) and illuminated fraction (%) |

Notes:

- Seeing measured from frames only exists when we were imaging, and FWHM depends on focus,
  guiding, optics and altitude, so it is a proxy. Empty cells must be shown as "no data",
  not as bad seeing.
- Darkness and Moon are fully computable for any date, past or future, so they never have gaps.
  Both can be computed on the fly instead of being stored.
- **❓ OPEN:** do we have (or plan) an SQM or a seeing monitor? If yes, they replace the
  computed/proxy values.
- **❓ OPEN:** Moon display: one row (colour = illumination, blank when below horizon), or
  two rows (altitude, phase)? A single row is closer to the chart's compact style.
- **❓ OPEN:** should Darkness include the Moon's contribution (as the Clear Sky Chart does),
  given Moon now has its own row?

### 4.2 Weather

| Parameter | Source | Unit / scale |
|-----------|--------|--------------|
| **Cloud cover** | cloud sensor (sky−ambient IR temperature, e.g. AAG CloudWatcher / Boltwood) or all-sky camera; fallback: weather API | % or clear / cloudy / overcast |
| **Wind** | weather station | m/s (or km/h), average and gust |
| **Humidity** | weather station | % RH; also useful: dew point margin (temp − dew point) |
| **Temperature** | weather station | °C |
| **Rain/Snow** | rain sensor / weather station | none / wet / rain / snow; precipitation mm/h if available |

- **❓ OPEN:** which weather hardware is installed at the site, and how is it read today
  (ASCOM ObservingConditions in NINA, vendor software log files, a network API)?
- **❓ OPEN:** use an online source (e.g. Open-Meteo historical / forecast API) as a fallback
  or as a second, independent series when the local station is down?
- **❓ OPEN:** do we distinguish rain from snow, or just "precipitation"? Most sensors only
  detect wetness; snow needs temperature + precipitation or an external source.

### 4.3 Observatory

| Parameter | Meaning | Source | Display |
|-----------|---------|--------|---------|
| **Roof** | open / closed (and opening/closing, error) | roof controller via runner (ASCOM Dome/roll-off roof driver, NINA safety monitor) | two colours; fraction open per slot |
| **Observations** | number of exposures taken | backend: `tasks` with `he_obsstart` in the slot (already in the DB); later possibly per-frame records | count per slot; colour by count |
| **Instruments** | number of active telescopes, cameras and other sensors | runner heartbeat / status reports | count per slot, e.g. "3/4 active" |

Notes:

- *Observations* can be computed from data we already have today, so it is a good first step.
- **❓ OPEN:** should exposures count only science frames, or also calibration
  (flats/darks/bias)? Should integration time (sum of exposure seconds) be shown next to
  the count? Integration time is probably the more useful long-term metric.
- **❓ OPEN:** definition of "active" for an instrument: powered on, connected in NINA,
  or actually used (took a frame) in that slot?
- **❓ OPEN:** does the runner have access to roof state today? If not, a separate small
  collector may be needed.

### 4.4 Forecast vs record

- **❓ OPEN:** is the report only historical (what happened), or should the night view also
  show a forecast for tonight and the next days (like the Clear Sky Chart)? A combined
  "forecast vs actual" view would be interesting but doubles the data sources. Proposal:
  historical first; forecast later as a separate series in the same model.

## 5. Data model (proposal)

### 5.1 Raw samples

One generic time-series table instead of a table per sensor, so new parameters do not need
schema changes:

```sql
CREATE TABLE env_samples (
    site_id   int          NOT NULL,      -- or scope_id, see §3.2
    metric    varchar(32)  NOT NULL,      -- 'temperature', 'wind', 'wind_gust', 'humidity',
                                          -- 'cloud_sky_temp', 'rain', 'roof', 'instruments', ...
    source    varchar(32)  NOT NULL,      -- 'station', 'cloudwatcher', 'open-meteo', 'runner', ...
    ts        timestamptz  NOT NULL,
    value     float,                       -- numeric value (roof: 0 closed, 1 open)
    PRIMARY KEY (site_id, metric, source, ts)
);
```

Computed values (darkness, Moon) are not stored. Exposure counts come from `tasks`.

### 5.2 Nightly summary

A pre-aggregated table filled once a night has ended (and refilled if late data arrives),
so that month/year views never touch raw samples:

```sql
CREATE TABLE night_summary (
    site_id     int         NOT NULL,
    night       date        NOT NULL,     -- local date of the evening
    metric      varchar(32) NOT NULL,
    value       float,                     -- the single per-night value (see §6)
    min_value   float,
    max_value   float,
    coverage    float,                     -- fraction of the dark window with data (0..1)
    PRIMARY KEY (site_id, night, metric)
);
```

The night view itself can either read raw samples and bin them on the fly, or read a
third table of per-slot aggregates (`night_slots`). Proposal: bin on the fly first, add
`night_slots` only if it turns out to be slow.

### 5.3 Volume and retention

At 1 sample/min for ~10 metrics, raw data is ~5 M rows/year; the nightly summary is
~4 k rows/year. Both are small for PostgreSQL.

- **❓ OPEN:** keep raw samples forever, or downsample after N months (e.g. keep 5 min
  averages)? Given the volumes, "keep everything" is a reasonable start.
- **❓ OPEN:** TimescaleDB extension vs plain PostgreSQL? Plain PostgreSQL with a
  `(site_id, metric, ts)` index looks sufficient at this scale.

## 6. Aggregation: one value per night

For long-term views each parameter is reduced over the **dark window** (astronomical dusk to
dawn; ❓ OPEN: or nautical, or a configurable Sun altitude):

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

- **❓ OPEN:** which of the above are the right per-night reductions? Some may need two
  values (e.g. Moon phase *and* moon-up hours).
- **❓ OPEN:** thresholds for "clear", "windy", "too humid", "usable night" — per site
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

- **❓ OPEN:** should the backend render images (PNG/SVG, as the Clear Sky Chart does, handy
  for email and embedding) or only provide JSON for hevelius-web to draw?
- **❓ OPEN:** morning email summary: wanted? (SMTP is already configured for password reset.)

## 8. API (sketch)

```
GET  /api/report/night?site=1&night=2026-12-11[&slot=15]
     -> { night, site, window:{start,end,dusk,dawn}, slots:[ts...],
          groups:{ sky:{seeing:[...],darkness:[...],moon:[...]},
                   weather:{cloud:[...],wind:[...],humidity:[...],temperature:[...],precip:[...]},
                   observatory:{roof:[...],observations:[...],instruments:[...]} } }

GET  /api/report/range?site=1&from=2026-11-01&to=2026-11-30
     -> one entry per night with the §6 values

POST /api/env/samples          (runner / collectors push batches of samples)
```

The exact shapes will go into `api/openapi.yaml` once the content above is agreed.

## 9. Data collection

- **hevelius-runner** (on the observatory PC) is the natural place to collect roof state,
  instrument status and possibly weather (it already talks to NINA and the backend).
  It would push batches to `POST /api/env/samples`, buffering locally when offline.
- A **backend job** (cron or `hevelius` CLI command) computes `night_summary` after each night,
  and can pull online weather if that source is used.

- **❓ OPEN:** collect in the runner, or a separate lightweight collector process (the runner is
  not always running, e.g. on cloudy nights, but weather should be recorded every night)?
- **❓ OPEN:** backfill: is there historical weather data (station logs, NINA logs) worth
  importing, so the long-term view starts with history rather than empty?

## 10. Suggested phases

1. **Computed + existing data only:** Darkness, Moon, Observations (from `tasks`), Seeing proxy
   (from FWHM). No new hardware integration. Night and month views.
2. **Weather ingestion:** `env_samples`, collector, Weather group.
3. **Observatory status:** roof and instruments from the runner.
4. **Long-term:** year view, usable/used night statistics, optional email/forecast.

## 11. Open questions — summary

1. Night window: noon-to-noon vs sunset/sunrise based (§3.1).
2. Sites: add a `sites` table? Per-site or per-telescope reports (§3.2)?
3. Stored slot resolution (§3.3).
4. SQM / seeing monitor available? Moon as one row or two? Moon in Darkness (§4.1)?
5. Weather hardware and how it is read; online fallback; rain vs snow (§4.2).
6. Exposure counting rules; definition of an "active" instrument; roof state access (§4.3).
7. Forecast in scope? (§4.4)
8. Retention and TimescaleDB (§5.3).
9. Per-night reductions and thresholds (§6).
10. Server-rendered images and email summary (§7).
11. Runner vs separate collector; historical backfill (§9).
