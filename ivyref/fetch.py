"""Download Ivy League data from CBBD into the raw cache.

Usage:
  python -m ivyref.fetch --seasons 2025            # one season (checkpoint)
  python -m ivyref.fetch --seasons 2005-2026       # modern box-score era
  python -m ivyref.fetch --seasons 1955-2004 --history   # schedules/results/ratings only
  python -m ivyref.fetch --seasons 2026 --refresh  # re-pull the in-progress season
  python -m ivyref.fetch --plan --seasons 1955-2026 # count calls without making them

Season numbers are the ENDING year: 2025 means 2024-25.
"""
import argparse

from .api import Client

BOX_SCORE_ERA = 2003  # first season with team/player box scores
ROSTER_ERA = 2003
DRAFT_ERA = 2001
POLL_ERA = 1949
RATING_ERA = 1950


def parse_seasons(s):
    out = []
    for part in s.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def ivy_abbrev(c):
    confs = c.get("/conferences")
    for conf in confs:
        if "ivy" in (conf.get("name") or "").lower():
            return conf["abbreviation"]
    raise SystemExit("Could not find the Ivy League in /conferences")


def season_requests(season, conf, history_only=False):
    """The list of (path, params) calls for one season, cheapest-first."""
    reqs = [
        ("/teams", dict(conference=conf, season=season)),
        ("/games", dict(conference=conf, season=season)),
    ]
    if season >= RATING_ERA:
        reqs += [
            ("/ratings/srs", dict(conference=conf, season=season)),
            ("/ratings/elo", dict(conference=conf, season=season)),
        ]
    if season >= POLL_ERA:
        reqs.append(("/rankings", dict(conference=conf, season=season)))
    if history_only:
        return reqs
    if season >= BOX_SCORE_ERA:
        reqs += [
            ("/games/teams", dict(conference=conf, season=season)),
            ("/games/players", dict(conference=conf, season=season)),
            ("/stats/team/season", dict(conference=conf, season=season)),
            ("/stats/player/season", dict(conference=conf, season=season)),
        ]
    if season >= ROSTER_ERA:
        reqs.append(("/teams/roster", dict(season=season)))
    if season >= DRAFT_ERA:
        reqs.append(("/draft/picks", dict(year=season)))
    if season >= 2014:
        reqs.append(("/ratings/adjusted", dict(conference=conf, season=season)))
    return reqs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", required=True)
    ap.add_argument("--history", action="store_true",
                    help="only schedules, results, ratings and polls")
    ap.add_argument("--refresh", action="store_true",
                    help="ignore the cache (use for the in-progress season)")
    ap.add_argument("--plan", action="store_true",
                    help="print how many uncached calls would be made, then stop")
    args = ap.parse_args()

    c = Client()
    conf = ivy_abbrev(c)
    print(f"Ivy League conference abbreviation: {conf}")
    seasons = parse_seasons(args.seasons)

    todo = []
    for s in seasons:
        for path, params in season_requests(s, conf, args.history):
            if args.refresh or not c._cache_path(path, params).exists():
                todo.append((s, path, params))
    print(f"{len(todo)} API calls needed for {len(seasons)} season(s).")
    if args.plan:
        try:
            print("Quota:", c.info())
        except Exception as e:  # noqa: BLE001
            print("Could not read quota:", e)
        return

    for s, path, params in todo:
        try:
            c.get(path, refresh=args.refresh, **params)
        except RuntimeError as e:
            print(f"  ! season {s}: {e}")
    print(f"Done. {c.calls} calls made. Remaining this month: {c.remaining}")


if __name__ == "__main__":
    main()
