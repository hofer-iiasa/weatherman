# Weatherman

Say something true, in words, about the recent weather at a point — through a
grassland lens.

    python weatherman.py 47.27 11.39

    47.2700, 11.3900 — last 8 weeks to 2026-11-24, measured against 1990-2026

      * On the dry side: 136 mm of rain over the last 8 weeks, when about
        188 mm would be usual — drier than roughly three years in four.
      * Zooming out, the past twelve months have been the driest in the whole
        record (back to 1991) — 950 mm of rain against a typical 1568 mm a year.
      * Topsoil moisture is low for this time of year — only 1 of the last
        36 years had the ground this dry.

First run for a point: two HTTP requests, a few seconds. After that the record
is cached under `data/weatherman/<lat>_<lon>_era5_daily.csv` and re-runs on the same
day are fully offline; on later days only the trailing days are topped up.

## How it works

Three files, one per stage:

1. **`fetch.py`** — daily weather for the point since `--since` (default
   1990), from the same Open-Meteo ERA5 archive that `src/weather` uses, plus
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
   comparison would mostly re-derive the calendar (same argument as
   `src/weather/post_cut_anomalies.py`). Per metric it keeps the value, the
   seasonal median, a midrank percentile, a z-score, and the most recent year
   that was at least as extreme — which is what "driest since 2018" means.
   Derived metrics: water balance (rain − ET0), growing degree days
   (`--gdd-base`, default 5 °C), dry-day count, longest dry spell, and the
   ongoing dry streak.

3. **`sentences.py`** — the ad-lib layer. Each fact is a selector that looks
   at one aspect (rain, the most extreme recent calendar month, soil,
   atmospheric demand, dry spells, warmth, the short-window divergence, the
   twelve-month context, a water × warmth growth verdict) and either stays
   silent or emits one sentence picked from a few equivalent phrasings. Selection criteria are percentile bands: beyond the
   10th/90th percentile earns strong wording, beyond the 25th/75th mild
   wording, 40–60 is declared unremarkable. A "driest since Y" only gets the
   strong phrasing when Y is ≥ 5 years back or an outright record — "driest
   since last year" is technically true and rhetorically nothing.

`--seed` fixes the phrasing RNG (the *facts* never depend on it), `--json`
emits the numbers instead of prose, `--max-facts` caps the sentence count,
`--refresh` refetches the whole record.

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
target (the batched request pattern in `src/weather/fetch_weather.py` makes
that cheap) and report the point's rank within its neighbourhood.
