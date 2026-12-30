"""Which season the site is on, and when the next one takes over.

The newest season with a published folder in web/public/data is the current one (config.SEASON); nothing is typed in.
The next one starts when all of this is true (`next_ready`):
  - the current season is over and published in full;
  - ESPN has the league renewed for it, with players on every roster and a fantasy schedule;
  - the NFL schedule for it is out (usually mid-May).
Until then the finished season stays on show. A SEASON environment variable overrides all of it.

    python season.py --check   exit 0 if a refresh outside the season is worth running
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

import config

API = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons"
PRESEASON_HOURS = 5        # the new season is on show: every six-hourly run counts
OFFSEASON_DAYS = 25        # GitHub switches off a public repo's timers after 60 days without a commit


def published_meta(season: int) -> dict | None:
    path = config.DATA_DIR / str(season) / "meta.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def is_complete(meta: dict | None) -> bool:
    return bool(meta and meta["season_over"] and config.FINAL_COUNTED_WEEK in meta["completed_weeks"])


def has_all_weeks(season: int, league) -> bool:
    """Does the raw cache hold every week this season was published with? If not, nothing gets frozen from it."""
    meta = published_meta(season)
    return not meta or not set(meta["completed_weeks"]) - set(league.completed_weeks())


def _get(url: str) -> dict:
    headers = {"User-Agent": "Mozilla/5.0"}
    if config.ESPN_S2 and config.SWID:
        headers["Cookie"] = f"espn_s2={config.ESPN_S2}; SWID={config.SWID}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.load(r)


def next_ready() -> int | None:
    """The next season's year once there is something to show for it, else None."""
    if config.SEASON_FIXED or not is_complete(published_meta(config.SEASON)):
        return None
    year = config.SEASON + 1
    try:
        league = _get(f"{API}/{year}/segments/0/leagues/{config.LEAGUE_ID}?view=mTeam&view=mRoster&view=mMatchup")
        teams = league.get("teams") or []
        if not teams or not all((t.get("roster") or {}).get("entries") for t in teams) or not league.get("schedule"):
            print(f"{year}: renewed, but no rosters or schedule yet")
            return None
        pro = _get(f"{API}/{year}?view=proTeamSchedules_wl")
        if not any(t.get("proGamesByScoringPeriod") for t in (pro.get("settings") or {}).get("proTeams") or []):
            print(f"{year}: renewed, but the NFL schedule isn't out")
            return None
    except urllib.error.HTTPError as e:
        print(f"{year}: not open yet (HTTP {e.code})")
        return None
    except (OSError, ValueError) as e:
        print(f"{year}: couldn't check ESPN: {e}", file=sys.stderr)
        return None
    return year


def worth_refreshing(now: datetime | None = None) -> bool:
    meta = published_meta(config.SEASON)
    if meta is None:
        return True
    hours = ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(meta["generated_at"])).total_seconds() / 3600
    if hours >= (OFFSEASON_DAYS * 24 if is_complete(meta) else PRESEASON_HOURS):
        return True
    return next_ready() is not None


if __name__ == "__main__":
    ok = worth_refreshing()
    print("refresh" if ok else "nothing new")
    if "--check" in sys.argv:
        sys.exit(0 if ok else 1)
