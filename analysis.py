"""
Turn a point's daily weather record into seasonal anomalies.

Not run directly — `weatherman.py` calls `analyze_point()`.

The unit of comparison is a trailing window (14 days, N weeks, 365 days)
ending on the last day with data, compared against the SAME calendar window
in every other year of the record. That season-matching matters: every
November is wetter than every July, so comparing against the whole record
would mostly re-derive the calendar (see src/weather/post_cut_anomalies.py,
which this mirrors). "Driest since 2018" here always means "driest
mid-Sep-to-late-Nov since 2018", not driest window ever.

Metrics are the grass-growth set: rainfall, reference evapotranspiration
(atmospheric demand), their difference (water balance), topsoil moisture,
mean temperature, growing degree days, and dry-day counts/spells.
"""
import calendar
from datetime import date, timedelta

import numpy as np
import pandas as pd

METRICS = ["precip_mm", "et0_mm", "water_balance_mm", "soil_moisture",
           "temp_mean_c", "gdd", "dry_days", "max_dry_spell"]
DRY_MM = 1.0        # a day with less than this counts as dry
MIN_YEARS = 5       # fewer baseline years than this -> no stats for the metric
MIN_PARTIAL_DAYS = 10   # a month-to-date younger than this is skipped as noise


def _longest_dry_run(precip: pd.Series) -> int:
    best = cur = 0
    for v in precip.dropna():
        cur = cur + 1 if v < DRY_MM else 0
        best = max(best, cur)
    return best


def _window(df: pd.DataFrame, end: date, days: int) -> pd.DataFrame:
    lo = end - timedelta(days=days - 1)
    return df[(df["date"] >= lo) & (df["date"] <= end)]


def _metrics(sel: pd.DataFrame, days: int, gdd_base: float) -> dict | None:
    """Metric values over one window, or None when coverage is too thin."""
    p = sel["precipitation_sum"]
    if p.notna().sum() < 0.9 * days:
        return None
    out: dict[str, float | None] = {
        "precip_mm": float(p.sum()),
        "dry_days": float((p.dropna() < DRY_MM).sum()),
        "max_dry_spell": float(_longest_dry_run(p)),
    }
    e = sel["et0_fao_evapotranspiration"]
    out["et0_mm"] = float(e.sum()) if e.notna().sum() >= 0.9 * days else None
    out["water_balance_mm"] = (out["precip_mm"] - out["et0_mm"]
                               if out["et0_mm"] is not None else None)
    sm = sel["soil_moisture_0_to_7cm_mean"]
    out["soil_moisture"] = float(sm.mean()) if sm.notna().sum() >= 0.5 * days else None
    t = sel["temperature_2m_mean"]
    if t.notna().sum() >= 0.9 * days:
        out["temp_mean_c"] = float(t.mean())
        out["gdd"] = float((t - gdd_base).clip(lower=0).sum())
    else:
        out["temp_mean_c"] = out["gdd"] = None
    return out


def _anchor(end: date, year: int) -> date:
    try:
        return end.replace(year=year)
    except ValueError:                      # 29 Feb in a non-leap year
        return end.replace(year=year, day=28)


def _stats(current: float | None, per_year: dict[int, float | None]) -> dict | None:
    """Where `current` sits among the same-season values of other years."""
    vals = {y: v for y, v in per_year.items() if v is not None}
    if current is None or len(vals) < MIN_YEARS:
        return None
    arr = np.array(list(vals.values()), dtype=float)
    sd = arr.std(ddof=1)
    leq = [y for y, v in vals.items() if v <= current]
    geq = [y for y, v in vals.items() if v >= current]
    return {
        "value": current,
        "n_years": len(vals),
        "first_year": min(vals),
        "median": float(np.median(arr)),
        # midrank percentile: ties count half, so an exactly-median value is 50
        "pct": float(((arr < current).mean() + 0.5 * (arr == current).mean()) * 100),
        "z": float((current - arr.mean()) / sd) if sd > 0 else None,
        # most recent year at least as low/high -> "driest/wettest since ...";
        # None means nothing in the record matches: an outright record
        "last_leq_year": max(leq) if leq else None,
        "last_geq_year": max(geq) if geq else None,
    }


def analyze_window(df: pd.DataFrame, end: date, days: int, label: str,
                   role: str, gdd_base: float) -> dict | None:
    current = _metrics(_window(df, end, days), days, gdd_base)
    if current is None:
        return None
    per_year: dict[str, dict[int, float | None]] = {m: {} for m in METRICS}
    years = range(df["date"].min().year, df["date"].max().year + 1)
    for y in years:
        if y == end.year:
            continue
        m = _metrics(_window(df, _anchor(end, y), days), days, gdd_base)
        if m:
            for k, v in m.items():
                per_year[k][y] = v
    return {
        "days": days, "label": label, "role": role,
        "start": (end - timedelta(days=days - 1)).isoformat(),
        "end": end.isoformat(),
        "metrics": {m: s for m in METRICS
                    if (s := _stats(current[m], per_year[m])) is not None},
    }


def analyze_month(df: pd.DataFrame, year: int, month: int, upto_day: int | None,
                  gdd_base: float) -> dict | None:
    """One calendar month — or its first `upto_day` days — against the same
    (part of the) month in every other year. This is what lets a sentence
    name its season: 'the driest October since 1997' rather than 'the driest
    31-day window ending 31 Oct'."""
    full_days = calendar.monthrange(year, month)[1]
    upto = min(upto_day or full_days, full_days)

    def _slice(y: int) -> pd.DataFrame:
        hi_day = min(upto, calendar.monthrange(y, month)[1])   # Feb 29 clamp
        return df[(df["date"] >= date(y, month, 1))
                  & (df["date"] <= date(y, month, hi_day))]

    current = _metrics(_slice(year), upto, gdd_base)
    if current is None:
        return None
    per_year: dict[str, dict[int, float | None]] = {m: {} for m in METRICS}
    for y in range(df["date"].min().year, df["date"].max().year + 1):
        if y == year:
            continue
        m = _metrics(_slice(y), upto, gdd_base)
        if m:
            for k, v in m.items():
                per_year[k][y] = v
    return {
        "year": year, "month": month, "label": calendar.month_name[month],
        "partial": upto < full_days, "days": upto,
        "metrics": {m: s for m in METRICS
                    if (s := _stats(current[m], per_year[m])) is not None},
    }


def _prev_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


def current_dry_streak(df: pd.DataFrame, end: date) -> int:
    """Consecutive dry days counting back from `end`."""
    p = df[df["date"] <= end].sort_values("date")["precipitation_sum"].dropna()
    n = 0
    for v in reversed(p.tolist()):
        if v >= DRY_MM:
            break
        n += 1
    return n


def analyze_point(df: pd.DataFrame, lat: float, lon: float, weeks: int,
                  gdd_base: float) -> dict:
    df = df[df["precipitation_sum"].notna()]
    end = df["date"].max()
    label_main = f"{weeks} weeks" if weeks != 1 else "week"
    windows = [w for w in (
        analyze_window(df, end, 14, "two weeks", "short", gdd_base),
        analyze_window(df, end, weeks * 7, label_main, "main", gdd_base),
        analyze_window(df, end, 365, "twelve months", "year", gdd_base),
    ) if w is not None]

    # Month-by-month: the running month (once it is MIN_PARTIAL_DAYS old)
    # and the two complete months before it, each against its own kind.
    months = []
    y, m = end.year, end.month
    if end.day >= MIN_PARTIAL_DAYS:
        months.append(analyze_month(df, y, m, end.day, gdd_base))
    for _ in range(2):
        y, m = _prev_month(y, m)
        months.append(analyze_month(df, y, m, None, gdd_base))

    return {
        "lat": lat, "lon": lon,
        "end": end.isoformat(),
        "record": [int(df["date"].min().year), int(end.year)],
        "dry_streak_days": current_dry_streak(df, end),
        "windows": windows,
        "months": [mo for mo in months if mo is not None],
    }
