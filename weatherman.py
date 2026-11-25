"""
Weatherman — say something true about the recent weather at a point.

    python weatherman.py 47.27 11.39
    python weatherman.py 47.27 11.39 --weeks 6 --seed 1
    python weatherman.py 47.27 11.39 --json

Fetches (and caches, under data/weatherman/) the daily ERA5 record for the
point back to --since, compares the trailing windows (two weeks, --weeks
weeks, twelve months) against the same calendar windows in every other year,
and prints a handful of plain-language facts: "driest eight weeks since
2018", "no meaningful rain for 12 days", "growth is moisture-limited", and
so on. The wording is ad-libbed from equivalent phrasings — pass --seed for
reproducible output; the facts themselves do not depend on the seed.

First run for a point costs two HTTP requests and a few seconds; after that
the record is on disk and only the trailing days are topped up (same-day
re-runs are fully offline). --json emits the underlying numbers instead of
prose.
"""
import argparse
import json
import random
from datetime import date

import analysis
import fetch
import sentences


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lat", type=float)
    ap.add_argument("lon", type=float)
    ap.add_argument("--weeks", type=int, default=8,
                    help="length of the main trailing window (default: 8)")
    ap.add_argument("--since", default="1990-01-01",
                    help="start of the historic record (default: 1990-01-01)")
    ap.add_argument("--gdd-base", type=float, default=5.0,
                    help="base temperature for growing degree days (default: 5)")
    ap.add_argument("--max-facts", type=int, default=5,
                    help="at most this many sentences (default: 5)")
    ap.add_argument("--seed", type=int, default=None,
                    help="seed the phrasing RNG for reproducible wording")
    ap.add_argument("--refresh", action="store_true",
                    help="ignore the cache and refetch the whole record")
    ap.add_argument("--json", action="store_true",
                    help="print the analysis numbers instead of sentences")
    args = ap.parse_args()

    df = fetch.load_point(args.lat, args.lon, date.fromisoformat(args.since),
                          refresh=args.refresh, verbose=not args.json)
    report = analysis.analyze_point(df, args.lat, args.lon, args.weeks, args.gdd_base)

    if args.json:
        print(json.dumps(report, indent=2))
        return

    lo, hi = report["record"]
    print(f"\n{args.lat:.4f}, {args.lon:.4f} — last {args.weeks} weeks "
          f"to {report['end']}, measured against {lo}-{hi}\n")
    for fact in sentences.compose(report, random.Random(args.seed), args.max_facts):
        print(f"  * {fact}")
    print()


if __name__ == "__main__":
    main()
