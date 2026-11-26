"""
Fetch and cache daily weather for a single point.

Not run directly — `weatherman.py` calls `load_point()`. The cache lives at
data/weatherman/<lat>_<lon>_era5_daily.csv, one row per day since --since.

Two Open-Meteo endpoints are combined:

  archive   ERA5 reanalysis (~25 km grid), 1940 to roughly a week ago. This is
            the historic record and never changes once final, so it is cached
            permanently; only the last REFRESH_TAIL days (preliminary ERA5T,
            still subject to revision) are refetched. The model is pinned
            (MODEL): left to its default, the archive serves ERA5/ERA5-Land
            up to 2016 and ECMWF IFS from 2017, and the two disagree on
            level (topsoil moisture steps down, alpine rain runs 15-30%
            lower), so every recent year would rank as record-dry against a
            history from another model.
  forecast  with past_days, to cover the gap between the end of the archive
            and yesterday. These rows are marked source=forecast and replaced
            by archive rows as those become available. Soil moisture has no
            daily aggregate on this endpoint, so the newest few days carry it
            as NaN — the analysis averages over what is there.

A cache that already reaches yesterday is used as-is, so repeated runs on the
same day cost no requests at all. No API key is needed.
"""
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

BASE = Path(__file__).parents[2] / "data"
CACHE_DIR = BASE / "weatherman"

ARCHIVE_API = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_API = "https://api.open-meteo.com/v1/forecast"

DAILY = [
    "precipitation_sum",
    "et0_fao_evapotranspiration",
    "soil_moisture_0_to_7cm_mean",
    "temperature_2m_mean",
]
MODEL = "era5"         # one model for the whole record — see the docstring
REFRESH_TAIL = 10      # days of recent archive refetched every run (ERA5T revisions)
TIMEOUT = 120
RETRIES = 3


def fail(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(1)


def cache_path(lat: float, lon: float) -> Path:
    return CACHE_DIR / f"{lat:.4f}_{lon:.4f}_{MODEL}_daily.csv"


def _request(url: str, params: dict) -> dict:
    for attempt in range(RETRIES):
        try:
            resp = requests.get(url, params=params, timeout=TIMEOUT)
            if resp.status_code == 429:
                try:
                    reason = resp.json().get("reason", "")
                except ValueError:
                    reason = ""
                # Only the per-minute limit clears within a retry; the hourly
                # and daily ones do not, and giving up silently would cache a
                # record with no history in it.
                if "inutely" not in reason or attempt == RETRIES - 1:
                    fail(f"Open-Meteo rate limit: {reason or 'too many requests'} "
                         f"Nothing was cached; run again later.")
                wait = 30 * (attempt + 1)
                print(f"  rate-limited; waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            if resp.status_code == 400:
                # Open-Meteo explains itself in the body; the status alone does not.
                try:
                    reason = resp.json().get("reason", resp.text[:200])
                except ValueError:
                    reason = resp.text[:200]
                fail(f"Open-Meteo rejected the request: {reason}")
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            if attempt == RETRIES - 1:
                fail(f"request failed after {RETRIES} attempts: {exc}")
            time.sleep(5 * (attempt + 1))
    fail(f"no usable response from {url}")
    return {}


def _daily_frame(payload: dict, cols: list[str]) -> pd.DataFrame:
    d = payload.get("daily") or {}
    if not d.get("time"):
        return pd.DataFrame(columns=["date", *cols])
    df = pd.DataFrame({"date": [date.fromisoformat(t) for t in d["time"]]})
    for c in cols:
        df[c] = d.get(c, [None] * len(df))
    return df


def _fetch_archive(lat: float, lon: float, start: date, end: date) -> pd.DataFrame:
    payload = _request(ARCHIVE_API, {
        "latitude": lat, "longitude": lon,
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "daily": ",".join(DAILY), "timezone": "auto", "models": MODEL,
    })
    df = _daily_frame(payload, DAILY)
    # The archive pads the request out to `end` with all-NaN rows past its
    # availability horizon — drop that tail, it is absence, not weather.
    df = df[df[DAILY].notna().any(axis=1)]
    df["source"] = "era5"
    return df


def _fetch_recent(lat: float, lon: float, past_days: int) -> pd.DataFrame:
    """Forecast endpoint, past days only. temperature_2m_mean has no daily
    aggregate here, so it is reconstructed as (max+min)/2 — close enough for
    the few tail days this covers."""
    cols = ["precipitation_sum", "et0_fao_evapotranspiration",
            "temperature_2m_max", "temperature_2m_min"]
    payload = _request(FORECAST_API, {
        "latitude": lat, "longitude": lon,
        "past_days": min(past_days, 92), "forecast_days": 1,
        "daily": ",".join(cols), "timezone": "auto",
    })
    df = _daily_frame(payload, cols)
    df = df[df["date"] < date.today()]          # today is incomplete
    df["temperature_2m_mean"] = (df["temperature_2m_max"] + df["temperature_2m_min"]) / 2
    df["soil_moisture_0_to_7cm_mean"] = float("nan")
    df["source"] = "forecast"
    return df[["date", *DAILY, "source"]]


def load_point(lat: float, lon: float, since: date, refresh: bool = False,
               verbose: bool = True) -> pd.DataFrame:
    """Daily weather for one point from `since` to yesterday, cached on disk."""
    path = cache_path(lat, lon)
    today = date.today()
    keep = pd.DataFrame(columns=["date", *DAILY, "source"])

    if path.exists() and not refresh:
        cached = pd.read_csv(path, parse_dates=["date"])
        cached["date"] = cached["date"].dt.date
        if cached["date"].min() <= since and cached["date"].max() >= today - timedelta(days=1):
            return cached[cached["date"] >= since]
        # Final archive rows are kept; the revisable tail and forecast
        # stop-gaps are refetched.
        keep = cached[(cached["source"] == "era5")
                      & (cached["date"] <= today - timedelta(days=REFRESH_TAIL))]
        if keep["date"].min() is not pd.NA and not keep.empty and keep["date"].min() > since:
            keep = keep.iloc[0:0]               # --since moved earlier: refetch all

    start = since if keep.empty else keep["date"].max() + timedelta(days=1)
    if verbose:
        span = f"{start} .. yesterday"
        print(f"fetching {span} for {lat:.4f},{lon:.4f} "
              f"({len(keep):,} days already cached)", file=sys.stderr)

    arch = _fetch_archive(lat, lon, start, today)
    last = max([d for part in (keep, arch) if not part.empty
                for d in [part["date"].max()]], default=since - timedelta(days=1))

    gap = (today - last).days - 1               # days missing up to yesterday
    rec = _fetch_recent(lat, lon, gap + 1) if gap > 0 else keep.iloc[0:0]
    if not rec.empty:
        rec = rec[rec["date"] > last]

    df = pd.concat([keep, arch, rec], ignore_index=True)
    df = df.drop_duplicates(subset="date", keep="first").sort_values("date")
    df = df[df["date"] < today]         # today is a partial day on both endpoints

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    if verbose:
        print(f"cache: {len(df):,} days ({df['date'].min()} .. {df['date'].max()}) "
              f"-> {path}", file=sys.stderr)
    return df
