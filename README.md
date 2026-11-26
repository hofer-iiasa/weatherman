# Weatherman

Say something true, in words, about the recent weather at a point — through a
grassland lens.

    uv sync
    uv run python weatherman.py 48.21 16.37

    48.2100, 16.3700 — last 8 weeks to 2026-11-25, measured against 1990-2026

      * On the dry side: 62 mm of rain over the last 8 weeks, when about
        83 mm would be usual — drier than roughly three years in four.
      * Zooming out, the past twelve months have been the driest in the whole
        record (back to 1990) — 428 mm of rain against a typical 670 mm a year.
      * The top 7 cm of soil are running the lowest since 2018 for the season —
        and that is the water reserve grass draws on first.
      * Evaporative demand outran rainfall by 28 mm over the period — the
        sward has been living off stored soil water.

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/); the only
dependencies are pandas, numpy and requests.

First run for a point: two HTTP requests, a few seconds. After that the record
is cached under `data/<lat>_<lon>_era5_daily.csv` and re-runs on the same
day are fully offline; on later days only the trailing days are topped up.
Each new point downloads the full daily record since `--since`, and Open-Meteo's
free tier has per-minute and hourly limits — a dozen or so new points in quick
succession will hit them. Weatherman then stops with the reason and caches
nothing; cached points keep working.

## How it works

Three files, one per stage:

1. **`fetch.py`** — daily weather for the point since `--since` (default
   1990), from the Open-Meteo ERA5 archive, plus
   the forecast endpoint's `past_days` to bridge the archive's ~week of lag up
   to yesterday. No API key. Variables are the grass-growth set: rainfall,
   FAO reference evapotranspiration, 0–7 cm soil moisture, mean temperature.

2. **`analysis.py`** — two kinds of comparison, both season-matched:

   *Trailing windows* (two weeks, `--weeks` weeks, twelve months) ending
   yesterday, each compared against the **same calendar window in every other
   year** of the record.

   *Calendar months* — the running month (once it is at least 10 days old,
   compared month-to-date against the first N days of the same month in other
   years) and the two complete months before it, each against its own kind.
   This is what lets a sentence name its season: "the driest October since
   1997" rather than "the driest 31-day window ending 31 Oct". Season-matching is the whole trick:
   every November beats every July for soil moisture, so an unmatched
   comparison would mostly re-derive the calendar. Per metric it keeps the value, the
   seasonal median, a midrank percentile, a z-score, and the most recent year
   that was at least as extreme — which is what "driest since 2018" means.
   Derived metrics: water balance (rain − ET0), growing degree days
   (`--gdd-base`, default 5 °C), dry-day count, longest dry spell, and the
   ongoing dry streak.

3. **`sentences.py`** — the ad-lib layer: nine independent checks, each of
   which looks at one aspect and either stays silent or emits one sentence
   picked from a few equivalent phrasings. See the next section.

`--seed` fixes the phrasing RNG (the *facts* never depend on it), `--json`
emits the numbers instead of prose, `--max-facts` caps the sentence count,
`--refresh` refetches the whole record.

## How the sentences are chosen

There is no single decision tree. `compose()` runs nine independent checks in
a fixed order; each returns one sentence or nothing, and the output is the
first `--max-facts` (default 5) that spoke.

Every check reads the same kind of number: the **percentile** of this year's
value among the same calendar window in every other year of the record (10
means only about 10% of other years were lower). Three bands are used
throughout:

| Band   | Percentile     |
|--------|----------------|
| strong | ≤ 10 or ≥ 90   |
| mild   | ≤ 25 or ≥ 75   |
| normal | in between     |

The analysis also keeps the most recent year that was at least as low (or as
high) — that is the Y in "driest since Y"; no such year means an outright
record. The "since Y" wording is only used when Y is at least 5 years back or
the value is a record. Otherwise the sentence falls back to plain wording
("notably dry"): "driest since last year" is technically true and
rhetorically nothing.

The checks, in priority order:

| # | Check          | Looks at                                             | Speaks when |
|---|----------------|------------------------------------------------------|-------------|
| 1 | Rain           | rain in the main window (`--weeks`, default 8)       | always; wording depends on the band |
| 2 | Month          | rain in the running month and the two before it      | a month is in the strong band; the most extreme one is named |
| 3 | Twelve months  | rain over the last 365 days                          | strong band only |
| 4 | Soil           | 0–7 cm soil moisture in the main window              | mild band or beyond |
| 5 | Dry spell      | consecutive days under 1 mm                          | ongoing streak ≥ 10 days, else a past spell ≥ 14 days inside the window |
| 6 | Demand         | water balance (rain − ET0) in the main window        | balance is negative and percentile ≤ 25 |
| 7 | Warmth         | growing degree days in the main window               | mild band or beyond |
| 8 | Divergence     | rain percentile, last two weeks vs the main window   | the two differ by ≥ 40 percentile points |
| 9 | Growth verdict | water balance × growing degree days                  | both are outside the normal band (dry/wet × cool/warm) |

Rain is the only check with a small tree of its own, evaluated top to bottom:

1. percentile ≤ 10 and the "since" year qualifies → "the driest … since Y"
2. percentile ≥ 90 and the "since" year qualifies → "the wettest … since Y"
3. percentile ≤ 25 → "on the dry side"
4. percentile ≥ 75 → "wetter than most years"
5. otherwise → "unremarkable for the season"

Once a check decides to speak, it picks one of two or three equivalent
phrasings at random. `--seed` fixes that pick; it never changes which checks
fire or any number in them.

Consequences worth knowing when reading the output:

- **The cap is by position, not importance.** If six checks fire, the sixth is
  dropped even if it is the most striking; warmth, divergence and the growth
  verdict are the ones most likely to be cut. Raise `--max-facts` to see all.
- **Checks do not know about each other.** Nothing reconciles "rain was wet"
  with "soil is low"; the two can appear side by side.
- **Only rain reports "normal".** Every other check stays silent when its
  value is unremarkable, so a missing soil sentence means soil is mid-range,
  not that the data is missing.

The thresholds are constants at the top of `sentences.py` (`PCT_STRONG`,
`PCT_MILD`, `DRY_STREAK_MIN`, `DRY_SPELL_MIN`, `DIVERGE_PCT`).

## Caveats

- The archive is ERA5 reanalysis on roughly a 25 km grid — sound for
  comparing one location across time, useless for separating neighbouring
  fields, which share a cell, and smoothed in the mountains (a valley floor
  gets its cell's average rain and temperature).
- The model is pinned to ERA5 (`MODEL` in `fetch.py`) on purpose. Open-Meteo's
  default "best match" is finer but stitches ERA5/ERA5-Land (to 2016) onto
  ECMWF IFS (2017 on), and the two differ in level: topsoil moisture steps
  down at the join and alpine rain runs 15-30% lower, which made nearly every
  point report record-dry soil regardless of rain.
- The last few days come from the forecast endpoint: temperature mean is
  reconstructed as (max+min)/2 there, and daily soil moisture is unavailable,
  so the newest days carry it as NaN and the soil average leans on the rest
  of the window.
- "In the whole record" means back to `--since`, not back to 1940 — push
  `--since` earlier if you want bigger claims (the archive goes to 1940; the
  cache refetches automatically when `--since` moves earlier).

## Road not taken (yet)

The other way to anchor "unusually dry" is spatial: precompute regional ERA5
averages and compare the point against its surroundings *now*. That answers a
different question ("is this valley drier than the province?") and mostly
encodes geography — rain shadows and elevation — rather than news. The
temporal, season-matched comparison was chosen because "driest 8 weeks here
since 2003" is the kind of fact that changes week to week. A spatial mode
could be added as a fourth selector later: fetch a ring of points around the
target (Open-Meteo accepts several coordinates in one request, which makes
that cheap) and report the point's rank within its neighbourhood.
