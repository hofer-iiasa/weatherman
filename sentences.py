"""
Turn an analysis report into sentences.

Not run directly — `weatherman.py` calls `compose()`.

Each fact is a small selector: it looks at the percentile / record stats for
one aspect (rain, soil, demand, warmth, ...) and either stays silent or
returns one sentence, ad-libbed from a few equivalent phrasings via the given
RNG. A seeded RNG makes the output reproducible; an unseeded one varies the
wording run to run while the facts stay the same.

Thresholds are deliberately simple percentile bands over the same-season
baseline: <=10 / >=90 is a strong claim, <=25 / >=75 a mild one, 40-60 is
called normal. "Since <year>" claims come from analysis.py's last_leq/geq
year; None there means an outright record for the season.
"""
import random

PCT_STRONG = 10     # at or beyond this percentile band -> strong wording
PCT_MILD = 25
DRY_STREAK_MIN = 10        # ongoing dry run worth mentioning, days
DRY_SPELL_MIN = 14         # past dry spell inside the window worth mentioning
DIVERGE_PCT = 40           # short vs main window percentile gap worth mentioning


def _mm(v: float) -> str:
    return f"{v:.0f} mm"


def _far(y: int | None, cur_year: int, min_gap: int = 5) -> bool:
    """A 'driest/wettest since Y' claim only lands when Y is a while back
    (or an outright record, y=None); 'driest since last year' is noise."""
    return y is None or cur_year - y >= min_gap


def _since_low(s: dict) -> str:
    y = s["last_leq_year"]
    return f"since {y}" if y else f"in the whole record (back to {s['first_year']})"


def _since_high(s: dict) -> str:
    y = s["last_geq_year"]
    return f"since {y}" if y else f"in the whole record (back to {s['first_year']})"


def _rain(w: dict, rng: random.Random) -> str | None:
    s = w["metrics"].get("precip_mm")
    if s is None:
        return None
    label, v, med, pct = w["label"], _mm(s["value"]), _mm(s["median"]), s["pct"]
    cur_year = int(w["end"][:4])
    if pct <= PCT_STRONG and _far(s["last_leq_year"], cur_year):
        return rng.choice([
            f"This is the driest {label} window this spot has seen {_since_low(s)}: "
            f"{v} of rain where {med} is typical for the season.",
            f"Rain has largely failed here — {v} over the last {label} against a "
            f"seasonal norm of {med}, the least {_since_low(s)}.",
            f"Drier than any comparable {label} {_since_low(s)}: {v} of rain fell; "
            f"most years manage about {med} by now.",
        ])
    if pct >= 100 - PCT_STRONG and _far(s["last_geq_year"], cur_year):
        return rng.choice([
            f"The wettest {label} window here {_since_high(s)}: {v} of rain where "
            f"{med} is the seasonal norm.",
            f"Rain has been relentless — {v} over the last {label}, the most "
            f"{_since_high(s)} ({med} would be typical).",
        ])
    if pct <= PCT_MILD:
        return rng.choice([
            f"On the dry side: {v} of rain over the last {label}, when about {med} "
            f"would be usual — drier than roughly three years in four.",
            f"The last {label} brought {v} of rain, noticeably under the seasonal "
            f"norm of {med}.",
        ])
    if pct >= 100 - PCT_MILD:
        return rng.choice([
            f"Wetter than most years: {v} of rain over the last {label}, against a "
            f"typical {med}.",
            f"The last {label} ran wet — {v} of rain where {med} is the norm.",
        ])
    return rng.choice([
        f"Rainfall over the last {label} is unremarkable for the season: {v}, "
        f"close to the long-term {med}.",
        f"Nothing unusual on the rain front — {v} over the last {label}, near the "
        f"middle of the historic range.",
    ])


def _soil(w: dict, rng: random.Random) -> str | None:
    s = w["metrics"].get("soil_moisture")
    if s is None or PCT_MILD < s["pct"] < 100 - PCT_MILD:
        return None
    n = s["n_years"]
    if s["pct"] <= PCT_MILD:
        drier_years = round(s["pct"] / 100 * n)
        strong = (s["pct"] <= PCT_STRONG
                  and _far(s["last_leq_year"], int(w["end"][:4])))
        how = f"the lowest {_since_low(s)}" if strong else "low"
        count = "none" if drier_years == 0 else f"only {drier_years}"
        return rng.choice([
            f"Topsoil moisture is {how} for this time of year — {count} "
            f"of the last {n} years had the ground this dry.",
            f"The top 7 cm of soil are running {how} for the season — and that is "
            f"the water reserve grass draws on first.",
        ])
    return rng.choice([
        f"The topsoil is well charged — moisture in the top 7 cm sits higher than "
        f"in most of the last {n} years at this point in the season.",
        f"Soil moisture is on the generous side for the season; whatever grows here "
        f"is not short of water underfoot.",
    ])


def _demand(w: dict, rng: random.Random) -> str | None:
    s = w["metrics"].get("water_balance_mm")
    if s is None or s["value"] >= 0 or s["pct"] > PCT_MILD:
        return None
    deficit = _mm(-s["value"])
    return rng.choice([
        f"Evaporative demand outran rainfall by {deficit} over the period — the "
        f"sward has been living off stored soil water.",
        f"The water balance for the window is {deficit} in the red: the atmosphere "
        f"asked for more than the rain delivered.",
    ])


def _dry_spell(report: dict, w: dict, rng: random.Random) -> str | None:
    streak = report["dry_streak_days"]
    if streak >= DRY_STREAK_MIN:
        return rng.choice([
            f"There has been no meaningful rain (>= 1 mm) for {streak} days and "
            f"counting.",
            f"The current dry run stands at {streak} consecutive days with under "
            f"1 mm of rain.",
        ])
    s = w["metrics"].get("max_dry_spell")
    if s and s["value"] >= DRY_SPELL_MIN:
        n = int(s["value"])
        return rng.choice([
            f"The period included a {n}-day stretch without meaningful rain.",
            f"At one point it stayed essentially rain-free for {n} days straight.",
        ])
    return None


def _warmth(w: dict, rng: random.Random) -> str | None:
    s = w["metrics"].get("gdd")
    if s is None or PCT_MILD < s["pct"] < 100 - PCT_MILD:
        return None
    t = w["metrics"].get("temp_mean_c")
    mean = f" (mean {t['value']:.1f} °C)" if t else ""
    if s["pct"] >= 100 - PCT_MILD:
        strong = (s["pct"] >= 100 - PCT_STRONG
                  and _far(s["last_geq_year"], int(w["end"][:4])))
        return rng.choice([
            f"It has been {'the warmest such window ' + _since_high(s) if strong else 'warm'}"
            f"{mean}: growing degree days are running well ahead of the seasonal norm.",
            f"Thermally the grass has had a head start — heat accumulation over the "
            f"window is {'the highest ' + _since_high(s) if strong else 'above most years'}"
            f"{mean}.",
        ])
    return rng.choice([
        f"It has run cool{mean}: growing degree days sit below most years, so "
        f"growth would be slow even with water to spare.",
        f"A cool spell for the season{mean} — heat, not water, is the scarcer "
        f"ingredient right now.",
    ])


def _growth(w: dict, rng: random.Random) -> str | None:
    """Cross water x warmth into one grass-growth verdict."""
    water = w["metrics"].get("water_balance_mm") or w["metrics"].get("precip_mm")
    heat = w["metrics"].get("gdd")
    if water is None or heat is None:
        return None
    dry, wet = water["pct"] <= PCT_MILD, water["pct"] >= 100 - PCT_MILD
    cool, warm = heat["pct"] <= PCT_MILD, heat["pct"] >= 100 - PCT_MILD
    if dry and warm:
        return rng.choice([
            "Warm but thirsty: temperatures would support fast regrowth, but the "
            "water balance says growth here is likely moisture-limited right now.",
            "Grass-wise, heat is not the problem — water is. Expect regrowth to "
            "stall unless rain arrives.",
        ])
    if wet and warm:
        return rng.choice([
            "Warmth and water together — about as good as it gets for grass growth; "
            "swards here should be growing fast.",
            "Prime growing weather: ample moisture and above-normal heat at the "
            "same time.",
        ])
    if wet and cool:
        return rng.choice([
            "Plenty of water but little warmth — growth here is temperature-limited "
            "for now.",
            "The ground is wet enough; the missing ingredient for growth is heat.",
        ])
    if dry and cool:
        return rng.choice([
            "Dry and cool at once — grass growth gets little help from either side.",
        ])
    return None


def _short_divergence(short: dict | None, main: dict, rng: random.Random) -> str | None:
    if short is None:
        return None
    a, b = short["metrics"].get("precip_mm"), main["metrics"].get("precip_mm")
    if a is None or b is None or abs(a["pct"] - b["pct"]) < DIVERGE_PCT:
        return None
    turned = "wet" if a["pct"] > b["pct"] else "dry"
    return rng.choice([
        f"The last two weeks have bucked the longer trend, turning markedly "
        f"{turned} ({_mm(a['value'])} of rain in a fortnight).",
        f"Recent days tell a different story than the {main['label']} as a whole: "
        f"the fortnight just gone was unusually {turned} for the season.",
    ])


def _month(report: dict, rng: random.Random) -> str | None:
    """The most extreme of the recent calendar months, measured against its
    own kind — this October vs every other October. Only a month beyond the
    strong band gets to speak; the windows already cover the mild news."""
    notable = []
    for mo in report.get("months", []):
        s = mo["metrics"].get("precip_mm")
        if s and (s["pct"] <= PCT_STRONG or s["pct"] >= 100 - PCT_STRONG):
            notable.append((abs(s["pct"] - 50), mo, s))
    if not notable:
        return None
    _, mo, s = max(notable, key=lambda t: t[0])
    label, v, med = mo["label"], _mm(s["value"]), _mm(s["median"])
    dry = s["pct"] <= 50
    if mo["partial"]:
        start = f"{label} so far ({mo['days']} days in)"
        if dry:
            if not _far(s["last_leq_year"], mo["year"]):
                return f"{start} is running notably dry: {v} of rain against a typical {med}."
            return rng.choice([
                f"{start} is the driest start to a {label} here {_since_low(s)}: "
                f"{v} of rain against a typical {med}.",
                f"No {label} {_since_low(s)} has started this dry — {v} of rain "
                f"where {med} would be usual by now.",
            ])
        if not _far(s["last_geq_year"], mo["year"]):
            return f"{start} is running notably wet: {v} of rain against a typical {med}."
        return rng.choice([
            f"{start} is the wettest start to a {label} here {_since_high(s)}: "
            f"{v} of rain against a typical {med}.",
            f"No {label} {_since_high(s)} has started this wet — already {v} of "
            f"rain, where {med} would be usual by now.",
        ])
    if dry:
        if not _far(s["last_leq_year"], mo["year"]):
            return f"{label} ran notably dry: {v} of rain against a typical {med}."
        return rng.choice([
            f"Month by month, {label} stands out — the driest {label} here "
            f"{_since_low(s)} ({v} against a typical {med}).",
            f"{label} was the driest {label} at this spot {_since_low(s)}: "
            f"{v} of rain where {med} is normal.",
        ])
    if not _far(s["last_geq_year"], mo["year"]):
        return f"{label} ran notably wet: {v} of rain against a typical {med}."
    return rng.choice([
        f"Month by month, {label} stands out — the wettest {label} here "
        f"{_since_high(s)} ({v} against a typical {med}).",
        f"{label} was the wettest {label} at this spot {_since_high(s)}: "
        f"{v} of rain where {med} is normal.",
    ])


def _year_context(year: dict | None, rng: random.Random) -> str | None:
    if year is None:
        return None
    s = year["metrics"].get("precip_mm")
    if s is None or PCT_STRONG < s["pct"] < 100 - PCT_STRONG:
        return None
    cur_year = int(year["end"][:4])
    if s["pct"] <= PCT_STRONG:
        if not _far(s["last_leq_year"], cur_year):
            return (f"Zooming out, the past twelve months have run notably dry — "
                    f"{_mm(s['value'])} of rain against a typical "
                    f"{_mm(s['median'])} a year.")
        return rng.choice([
            f"Zooming out, the past twelve months have been the driest "
            f"{_since_low(s)} — {_mm(s['value'])} of rain against a typical "
            f"{_mm(s['median'])} a year.",
            f"The dryness is not just recent: the whole past year ranks as the "
            f"driest {_since_low(s)}.",
        ])
    if not _far(s["last_geq_year"], cur_year):
        return (f"Zooming out, the past twelve months have run notably wet — "
                f"{_mm(s['value'])} of rain against a typical "
                f"{_mm(s['median'])} a year.")
    return rng.choice([
        f"Zooming out, the past twelve months have been the wettest "
        f"{_since_high(s)} — {_mm(s['value'])} of rain against a typical "
        f"{_mm(s['median'])} a year.",
    ])


def compose(report: dict, rng: random.Random, max_facts: int = 5) -> list[str]:
    by_role = {w["role"]: w for w in report["windows"]}
    main = by_role.get("main") or next(iter(report["windows"]), None)
    if main is None:
        return ["Not enough data at this point to say anything with a straight face."]
    candidates = [
        _rain(main, rng),                                   # always speaks
        _month(report, rng),
        _year_context(by_role.get("year"), rng),
        _soil(main, rng),
        _dry_spell(report, main, rng),
        _demand(main, rng),
        _warmth(main, rng),
        _short_divergence(by_role.get("short"), main, rng),
        _growth(main, rng),
    ]
    return [c for c in candidates if c][:max_facts]
