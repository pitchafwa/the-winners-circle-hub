"""Parse raw cached ESPN JSON into plain structures for the metrics layer.

Reads only from .cache/ — no network. This keeps fetch (network) and metrics
(math) fully decoupled: the build can rerun offline from cache.

Slot IDs (ESPN lineupSlotId / eligibleSlots):
    0 QB, 2 RB, 3 RB/WR, 4 WR, 6 TE, 7 OP, 16 D/ST, 17 K,
    20 Bench, 21 IR, 23 FLEX (RB/WR/TE)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import config

SLOT_NAMES = {
    0: "QB", 1: "TQB", 2: "RB", 3: "RB/WR", 4: "WR", 5: "WR/TE", 6: "TE",
    7: "OP", 8: "DT", 9: "DE", 10: "LB", 11: "DL", 12: "CB", 13: "S",
    14: "DB", 15: "DP", 16: "D/ST", 17: "K", 18: "P", 19: "HC",
    20: "BE", 21: "IR", 22: "", 23: "FLEX", 24: "ER", 25: "Rookie",
}
BENCH_SLOT = 20
IR_SLOT = 21
NON_STARTING = {BENCH_SLOT, IR_SLOT}

POSITION_NAMES = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 16: "D/ST"}

# 2017's archive (leagueHistory + mRoster) never assigns a real lineupSlotId
# (every entry comes back 0) — substitute each player's own primary
# position as a starting slot, since we know they started (only starters
# are present in that response at all) but not which exact slot.
LEGACY_POSITION_SLOT = {1: 0, 2: 2, 3: 4, 4: 6, 5: 17, 16: 16}


@dataclass
class PlayerWeek:
    player_id: int
    name: str
    position: str            # primary position (QB/RB/WR/TE/K/D/ST)
    slot_id: int             # where they were actually slotted this week
    eligible_slots: frozenset[int]
    actual: float            # 0.0 if they did not play — real, not fabricated
    played: bool             # False = no actual stat line existed (bye/DNP)
    projected: float | None  # None if ESPN had no projection
    pro_team_id: int = 0     # NFL team id — used to find this player's game day

    @property
    def started(self) -> bool:
        return self.slot_id not in NON_STARTING

    @property
    def slot_name(self) -> str:
        return SLOT_NAMES.get(self.slot_id, str(self.slot_id))


@dataclass
class TeamWeek:
    team_id: int
    week: int
    total: float             # official score: lineup + home bonus + adjustment
    lineup: list[PlayerWeek]
    is_home: bool = False
    home_bonus: float = 0.0  # league home-field bonus applied this week
    adjustment: float = 0.0  # manual commissioner adjustment

    @property
    def lineup_points(self) -> float:
        """What the starters actually produced — the basis for coach ratings."""
        return round(self.total - self.home_bonus - self.adjustment, 2)

    def starters(self) -> list[PlayerWeek]:
        return [p for p in self.lineup if p.started]

    def bench(self) -> list[PlayerWeek]:
        return [p for p in self.lineup if p.slot_id == BENCH_SLOT]


@dataclass
class MatchupWeek:
    week: int
    matchup_period: int
    home: TeamWeek
    away: TeamWeek | None    # None = bye
    is_playoff: bool
    playoff_tier: str        # NONE / WINNERS_BRACKET / LOSERS_CONSOLATION_LADDER / ...
    winner: str              # HOME / AWAY / TIE / UNDECIDED


@dataclass
class ActivityEvent:
    date: int                # ms epoch
    week: int                # scoring period the transaction executed in
    action: str              # FA_ADDED / WAIVER_ADDED / DROPPED / TRADED
    team_id: int
    player_id: int
    bid: int = 0             # FAAB/waiver bid where applicable
    to_team_id: int | None = None   # trades only: receiving team


@dataclass
class TeamInfo:
    team_id: int
    name: str
    abbrev: str
    logo: str
    owner: str
    division_id: int
    # Official ESPN record data (source of truth for standings)
    wins: int = 0
    losses: int = 0
    ties: int = 0
    points_for: float = 0.0
    points_against: float = 0.0
    division_wins: int = 0
    division_losses: int = 0
    division_ties: int = 0
    streak_type: str = ""
    streak_length: int = 0
    playoff_seed: int = 0
    final_rank: int = 0       # 0 until the season is over


@dataclass
class ScheduleEntry:
    """One matchup from the full-season schedule, played or not."""
    matchup_period: int
    home_id: int
    away_id: int | None       # None = bye
    winner: str               # HOME / AWAY / TIE / UNDECIDED
    home_score: float
    away_score: float
    is_playoff: bool
    playoff_tier: str


@dataclass
class LeagueData:
    season: int
    name: str
    team_count: int
    reg_season_weeks: int
    playoff_team_count: int
    playoff_seeding_rule: str
    home_team_bonus: float
    playoff_home_team_bonus: float
    starting_slots: list[int]          # slot ids with multiplicity, e.g. [0,2,2,3,4,4,6,16,17,23]
    teams: dict[int, TeamInfo]
    weeks: dict[int, list[MatchupWeek]]           # completed weeks only
    divisions: dict[int, str] = field(default_factory=dict)
    full_schedule: list[ScheduleEntry] = field(default_factory=list)  # every matchup period
    activity: list[ActivityEvent] = field(default_factory=list)   # newest first
    adds: dict[tuple[int, int], list[int]] = field(default_factory=dict)
    # adds[(team_id, player_id)] = [dates ms] of FA/waiver pickups by that team
    week_end_dates: dict[int, int] = field(default_factory=dict)  # week -> last game start (ms)
    # league status
    current_matchup_period: int = 0
    scoring_period_id: int = 0
    first_scoring_period: int = 1
    final_scoring_period: int = 17
    previous_seasons: list[int] = field(default_factory=list)
    fetched_at: str = ""

    @property
    def season_over(self) -> bool:
        # Archived leagueHistory snapshots freeze scoring_period_id at the
        # last period that existed rather than ticking past it like a live
        # league does, so scoring_period_id == final_scoring_period forever
        # for any past season — the > comparison below never fires for them.
        # Any season before the one currently being tracked is unambiguously
        # over regardless, so short-circuit on that first.
        if self.season < config.SEASON:
            return True
        return self.scoring_period_id > self.final_scoring_period

    def completed_weeks(self) -> list[int]:
        return sorted(self.weeks.keys())

    def regular_weeks(self) -> list[int]:
        return [w for w in self.completed_weeks() if w <= self.reg_season_weeks]

    def team_week(self, team_id: int, week: int) -> TeamWeek | None:
        for m in self.weeks.get(week, []):
            if m.home.team_id == team_id:
                return m.home
            if m.away is not None and m.away.team_id == team_id:
                return m.away
        return None


def _season_dir(season: int) -> Path:
    return config.CACHE_DIR / str(season)


def pro_game_dates(season: int, week: int) -> dict[int, int]:
    """NFL team id -> that team's game kickoff (ms epoch) for one scoring
    period, from the cached pro schedule. Only ever cached for the season
    fetched live via connect() (fetch_season() -> fetch_pro_schedule_raw),
    never for leagueHistory seasons — so this is empty for any season built
    entirely from fetch_history_raw. Fine: it's only used to explain a week
    that just happened, never for stats on a season long over."""
    path = _season_dir(season) / "proschedule.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        pro_teams = json.load(f)["data"]["settings"]["proTeams"]
    dates: dict[int, int] = {}
    for pt in pro_teams:
        games = pt.get("proGamesByScoringPeriod", {}).get(str(week))
        if games:
            dates[pt["id"]] = games[0]["date"]
    return dates


def owner_aliases() -> dict[int, list[str]]:
    """team_id -> real names/nicknames league members use instead of team names."""
    path = config.ROOT / "ingest" / "owner_aliases.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f).get("aliases", {})
    return {int(k): v for k, v in raw.items()}


def _static_pick_values() -> dict[str, dict[str, list[float]]]:
    path = config.ROOT / "ingest" / "pick_values.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("values", {})


def pick_values_for_season(season: int, live_curves: dict[str, dict[str, list[float]]] | None = None,
                           ) -> dict[str, list[float]]:
    """Draft-pick value curve for one draft season — round (as a string
    key) -> list of 10 values, index 0 = pick 1.

    Prefers `live_curves` (KeepTradeCut's real current futures market for
    picks, re-derived every build by `valuation.pick_curve_by_year()` —
    same fetch that already backs player values, so this costs nothing
    extra) for whichever year is nearest `season` among the years KTC
    actually published this fetch. Falls back to the static snapshot in
    `ingest/pick_values.json` for anything outside that live-covered range
    (every draft this league has actually run, and any round beyond what
    KTC lists) — see that file for why a fixed reference exists at all.
    Clamped to the nearest year on file, never extrapolated, on whichever
    source ends up used."""
    live_curves = live_curves or {}
    static = _static_pick_values()
    if live_curves:
        years = sorted(int(y) for y in live_curves)
        clamped = min(max(season, years[0]), years[-1])
        nearest = min(years, key=lambda y: abs(y - clamped))
        live = live_curves[str(nearest)]
        if not static:
            return live
        # Round-by-round: live where KTC has it, static fallback otherwise
        # (KTC's fetch currently covers rounds 1-4, same as the static file,
        # but this stays correct if either side's coverage changes later).
        static_row = _static_pick_values_for_season(static, season)
        return {**static_row, **live}
    return _static_pick_values_for_season(static, season)


def _static_pick_values_for_season(by_year: dict, season: int) -> dict[str, list[float]]:
    if not by_year:
        return {}
    years = sorted(int(y) for y in by_year)
    clamped = min(max(season, years[0]), years[-1])
    nearest = min(years, key=lambda y: abs(y - clamped))
    return by_year[str(nearest)]


def global_player_names() -> dict[int, str]:
    """id -> name from the cached NFL-wide player list."""
    path = config.CACHE_DIR / "players.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return {int(k): v for k, v in json.load(f).get("names", {}).items() if v}


def _normalize_name(name: str) -> str:
    n = name.lower().strip()
    for junk in (".", "'", "’", ","):
        n = n.replace(junk, "")
    for suffix in (" jr", " sr", " iii", " ii", " iv", " v"):
        n = n.removesuffix(suffix)
    return " ".join(n.split())


def team_key_index(teams: dict[int, "TeamInfo"]) -> dict[str, int]:
    """normalized team name/abbrev/id/real-name-nickname -> team_id. Shared by
    every manual-entry importer so 'the team is unresolved' means the same
    thing everywhere."""
    by_key: dict[str, int] = {}
    for t in teams.values():
        by_key[_normalize_name(t.name)] = t.team_id
        if t.abbrev:
            by_key[_normalize_name(t.abbrev)] = t.team_id
        by_key[str(t.team_id)] = t.team_id
    for tid, nicknames in owner_aliases().items():
        for nick in nicknames:
            by_key[_normalize_name(nick)] = tid
    return by_key


def merge_names(*sources: dict[int, str]) -> dict[int, str]:
    """Merge id -> name maps, weakest source first (NFL-wide list, then this
    league's rosters, then its lineups). A later source's ids also move to
    the end, so a name -> id index built from the result picks the player
    who was actually in this league over a namesake. A plain {**a, **b}
    keeps an id at its first position and lets the namesake win (Justin
    Jefferson the receiver lost to a linebacker of the same name)."""
    merged: dict[int, str] = {}
    for names in sources:
        for pid, name in names.items():
            merged.pop(pid, None)
            merged[pid] = name
    return merged


def player_key_index(names: dict[int, str]) -> dict[str, int]:
    """normalized player name -> player_id."""
    return {_normalize_name(n): pid for pid, n in names.items()}


def load_manual_draft(season: int, teams: dict[int, "TeamInfo"],
                      names: dict[int, str]) -> tuple[list[dict], list[str]]:
    """Hand-entered rookie draft from ingest/manual_draft/{season}.csv or .json.

    This dynasty league drafts offline (text message), so ESPN's mDraftDetail
    is really the keeper import and useless for grading. CSV columns:
    round,pick,team,player — team by name, abbrev, or id; player by name.
    Returns (picks, problems). Unmatched names are reported, never guessed.
    """
    base = config.ROOT / "ingest" / "manual_draft"
    problems: list[str] = []
    rows: list[dict] = []

    json_path = base / f"{season}.json"
    csv_path = base / f"{season}.csv"
    if json_path.exists():
        with open(json_path, encoding="utf-8") as f:
            rows = json.load(f).get("picks", [])
    elif csv_path.exists():
        import csv

        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                rows.append({k.lower().strip(): (v or "").strip() for k, v in r.items()})
    else:
        return [], []

    by_team_key = team_key_index(teams)
    by_player_name = player_key_index(names)

    picks: list[dict] = []
    for i, r in enumerate(rows, start=1):
        team_raw = str(r.get("team", "")).strip()
        player_raw = str(r.get("player", "")).strip()
        team_id = by_team_key.get(_normalize_name(team_raw))
        if team_id is None:
            problems.append(f"pick {i}: unknown team '{team_raw}'")
            continue
        player_id = by_player_name.get(_normalize_name(player_raw))
        if player_id is None:
            problems.append(f"pick {i}: unmatched player '{player_raw}'")
        picks.append({
            "overall": int(r.get("overall") or i),
            "round": int(r.get("round") or 0),
            "round_pick": int(r.get("pick") or 0),
            "team_id": team_id,
            "player_id": player_id,          # None = unmatched, surfaced in UI
            "player_name_raw": player_raw,
            "keeper": False,
            "bid": 0,
        })
    picks.sort(key=lambda x: (x["round"], x["round_pick"], x["overall"]))
    for i, p in enumerate(picks, start=1):
        if not p["overall"]:
            p["overall"] = i
    return picks, problems


def roster_player_names(season: int | None = None) -> dict[int, str]:
    """player_id -> name from the current rosters in league.json — the only
    name source before any games are played (preseason adds/drops/trades)."""
    season = season or config.SEASON
    raw = _load(season, "league")
    names: dict[int, str] = {}
    if not raw:
        return names
    for t in raw.get("teams", []):
        for e in t.get("roster", {}).get("entries", []):
            player = (e.get("playerPoolEntry") or {}).get("player") or {}
            if "id" in player and "fullName" in player:
                names[player["id"]] = player["fullName"]
    return names


# Points a player must beat (fire) or miss (ice) their OWN projection by
# to earn a hot/cold icon — position-adjusted, not flat, since a QB is
# routinely projected for meaningfully more than a TE/D/ST/K, so a flat
# threshold would make QBs earn the flame far more/less often than other
# positions for the same relative performance. Two regimes:
#
# - IN_GAME_MARGIN: that player's game for the relevant week has started
#   or finished — judged on THAT SINGLE week's real actual-minus-
#   projected margin. Single-game variance is naturally larger, so this
#   is the higher of the two thresholds (Tommy's own suggestion: 8 for
#   RB/WR, scaled by position from there).
# - PRE_GAME_MARGIN: that player's game hasn't started yet — judged on
#   whether EACH of their last 3 real games beat/missed projection by
#   this margin (a genuine streak, not an average). Sustaining a margin
#   across 3 straight games is much harder than hitting it once, so this
#   is deliberately lower — scaled down from IN_GAME_MARGIN by the same
#   ~0.625 ratio as the original flat calibration (5.0 pre-game / 8.0
#   in-game), which happened to reproduce that original 5.0 for RB/WR
#   exactly once positions were split out.
IN_GAME_MARGIN = {"QB": 9.0, "RB": 8.0, "WR": 8.0, "TE": 5.0, "D/ST": 5.0, "K": 5.0}
PRE_GAME_MARGIN = {"QB": 5.5, "RB": 5.0, "WR": 5.0, "TE": 3.0, "D/ST": 3.0, "K": 3.0}
_DEFAULT_IN_GAME_MARGIN = 7.0
_DEFAULT_PRE_GAME_MARGIN = 4.5

# How close to a player's real kickoff the "pregame projection" pin keeps
# refreshing before it locks in place. Tommy, 2026-09-11: "I wouldn't
# freeze the first projection you see, I think you'd want to compare
# against the projection closest to the game start... freeze the pre
# game projection 30 minutes before that game's kickoff." Before this
# window, every build keeps updating the pin to the latest number ESPN
# has (so late inactive-list/injury news still gets captured); once
# inside it, later builds hold whatever was last recorded instead of
# letting it drift any further — the closest real look at "healthy
# starter, about to play" ESPN ever published for that game.
PREGAME_FREEZE_MINUTES = 30


def pregame_projection_locked(kickoff_ms: int | None, now: datetime | None = None) -> bool:
    """True once a player's pregame-projection pin should stop moving —
    within PREGAME_FREEZE_MINUTES of their real kickoff, or past it (see
    PREGAME_FREEZE_MINUTES above for why 30 minutes, not the moment the
    game starts or the first value ever seen). `kickoff_ms` missing (a
    bye week, or next week's schedule not published yet) reads as "can't
    tell" — never locked, so the pin just keeps refreshing rather than
    getting stuck on a guess."""
    if kickoff_ms is None:
        return False
    now = now or datetime.now(timezone.utc)
    return now.timestamp() * 1000 >= kickoff_ms - PREGAME_FREEZE_MINUTES * 60_000


# Confirmed live, 2026-09-11 (Tommy caught it — a fully-finished game
# still reading a live-vs-projection comparison that never moved off the
# pregame number): a player's real final `actual` (2 points) sat right
# next to an unchanged `projected` (17, identical to his pregame number)
# well AFTER his game had ended. What's NOT fully confirmed either way:
# whether ESPN's `statSourceId: 1` projection updates WHILE a game is
# still genuinely in progress — every check behind the line above was a
# before-kickoff-vs-after-the-game pair, never two snapshots both taken
# mid-game with real time between them (Tommy: "I think espn does offer
# live projections... let's check again on Sunday"). Doesn't matter for
# what this function needs to answer, though: once a game's over,
# `projected` going forward is stale by definition — confirmed — so
# blending it into a "current best estimate" past that point is wrong
# regardless of how it behaved earlier. The one candidate for a real "is
# this game over" flag in what this app fetches, `statsOfficial` on the
# pro schedule, doesn't help either — confirmed it's still `false` for
# that same finished game, but `true` for every game in a season that
# wrapped up months ago, meaning it tracks OFFICIAL corrected stats
# posting (which happens well after a game ends), not the game ending
# itself.
#
# With no real "final" signal available, this is a time-based guess
# instead: NFL games are reliably decided well within 4 hours of kickoff
# (a normal game runs close to 3; this pads generously for weather
# delays/overtime rather than risk calling a still-live game "over" too
# early, which would show a deflated score before it's actually final —
# a false "still waiting" beats a false "final" here).
GAME_LIKELY_OVER_HOURS = 4


def pro_game_likely_over(kickoff_ms: int | None, now: datetime | None = None) -> bool:
    """Best available guess at whether a player's real NFL game has
    actually finished — see the comment above GAME_LIKELY_OVER_HOURS for
    why this is a time-based guess rather than a real ESPN "final" flag.
    Once true, callers should trust the player's real `actual` alone,
    never blended with `projected` (which, confirmed live, can sit
    completely unchanged from its pregame value long after the real game
    is over — blending would let a real bust hide behind a stale rosy
    number forever). `kickoff_ms` missing reads as "can't tell" — not yet
    over, so a player without a known kickoff just keeps using the
    in-progress blend rather than snapping to a possibly-incomplete
    actual too early."""
    if kickoff_ms is None:
        return False
    now = now or datetime.now(timezone.utc)
    return now.timestamp() * 1000 >= kickoff_ms + GAME_LIKELY_OVER_HOURS * 3600_000


def hot_cold_status(
    position: str, played: bool, live_estimate: float | None,
    baseline_projected: float | None, recent: list[dict],
) -> tuple[bool, bool]:
    """(on_fire, on_ice) for one player in one specific week's context.

    `played=True` (that week's game has started or finished): single-game
    `live_estimate - baseline_projected` vs IN_GAME_MARGIN[position].
    For an already-DECIDED week, callers just pass the real final actual
    and ESPN's projection as those two — the traditional "beat/missed
    your projection" read. For the week CURRENTLY being played, callers
    instead pass a live-adjusted estimate (real actual-so-far, or ESPN's
    own continuously-updating in-game projection if that's currently
    higher — see `build.py`'s `side_json`/`optimal_week_projection` below,
    both revised 2026-09-10) against the PRE-GAME projection specifically
    (pinned before kickoff, not the live number) — otherwise a player
    reads as ice-cold the SECOND their game kicks off, before they've had
    a chance to score anything: `live_estimate` would be 0 (nothing's
    happened yet) against a projection that's already however many points
    high, an instant false-negative every single week. Tommy, 2026-09-10:
    "we shouldn't assign the ice indicator to a player whose game just
    started... the time to add the icons... is when that player's live
    projection exceeds their pre-game projected by whatever amount we
    determined qualifies."

    `played=False` (hasn't played that week yet): EACH of the last 3 real
    games in `recent` (parse.recent_player_performance()'s shape, newest
    first) beat/missed ITS OWN projection by PRE_GAME_MARGIN[position].

    Never both True — a fire margin and an ice margin can't both be met
    (they're opposite signs of the same comparison)."""
    if played:
        if live_estimate is None or baseline_projected is None:
            return False, False
        margin = IN_GAME_MARGIN.get(position, _DEFAULT_IN_GAME_MARGIN)
        diff = live_estimate - baseline_projected
        return diff >= margin, diff <= -margin
    margin = PRE_GAME_MARGIN.get(position, _DEFAULT_PRE_GAME_MARGIN)
    if len(recent) < 3:
        return False, False
    diffs = []
    for r in recent[:3]:
        if r["projected"] is None:
            return False, False
        diffs.append(r["points"] - r["projected"])
    return all(d >= margin for d in diffs), all(d <= -margin for d in diffs)


def current_fantasy_week(league: "LeagueData") -> int:
    """The fantasy week actually in progress/coming up right now.
    `scoring_period_id` stays 0 all preseason (no real week has been played
    yet); `current_matchup_period` is the real answer during that window
    (1 all preseason, e.g.). Once games start the two generally agree —
    max() is just the safe way to prefer whichever has actually advanced."""
    return max(league.scoring_period_id, league.current_matchup_period)


def pro_team_schedule(season: int | None = None) -> dict[int, dict]:
    """pro_team_id -> {abbrev, bye_week, games: {week: {opponent_id, is_home,
    date}}} from the cached NFL schedule (proschedule.json — already fetched
    by every normal build, since generate_refresh_schedule.py needs it for
    cron generation). This is the "next game" source for a roster card: a
    scoring-period week with no entry in `games` and matching `bye_week` is
    a real bye; a week with no entry and NOT the bye week just means the
    schedule doesn't reach that far out yet."""
    season = season or config.SEASON
    raw = _load(season, "proschedule")
    out: dict[int, dict] = {}
    if not raw:
        return out
    for t in raw.get("settings", {}).get("proTeams", []):
        tid = t["id"]
        games: dict[int, dict] = {}
        for week_str, glist in t.get("proGamesByScoringPeriod", {}).items():
            week = int(week_str)
            for g in glist:
                opp_id = g["awayProTeamId"] if g["homeProTeamId"] == tid else g["homeProTeamId"]
                games[week] = {"opponent_id": opp_id, "is_home": g["homeProTeamId"] == tid, "date": g.get("date")}
        out[tid] = {"abbrev": t.get("abbrev", ""), "bye_week": t.get("byeWeek"), "games": games}
    return out


def recent_player_performance(
    league: "LeagueData", limit: int = 3, upto_week: int | None = None,
) -> dict[int, list[dict]]:
    """player_id -> up to the last `limit` completed weeks' real
    {week, points, projected}, newest first — scanned from every team's
    real lineup that week (bench included), regardless of which fantasy
    team started them, so a just-added or just-traded-for player still
    shows real recent form instead of nothing. `projected` is ESPN's real
    pre-game number for that week (kept the same way completed-week box
    scores already do), so a roster card can show beat/missed projection
    historically — the basis for its own recent_avg_diff metric, not just
    this week's number.

    `upto_week`, when given, restricts this to weeks at or before it — "as
    of week W" rather than "as of right now" — so a completed-week box
    score (rewritten every build, matchups/week-N.json included) can badge
    a hot streak using only what was actually known at that point in the
    season, not retroactively using games that hadn't happened yet."""
    out: dict[int, list[dict]] = {}
    for week in sorted(league.weeks.keys(), reverse=True):
        if upto_week is not None and week > upto_week:
            continue
        for m in league.weeks[week]:
            for side in (m.home, m.away):
                if not side:
                    continue
                for p in side.lineup:
                    # `played: True` alone isn't reliable — a player who was
                    # genuinely inactive/IR that week (confirmed real, e.g.
                    # late-season injuries) can still carry played:True with
                    # a real stat line of all zeros. A genuine ESPN
                    # projection of exactly 0 is the real "didn't actually
                    # play" signal (same fix as the player card's PPG
                    # calculation, web/src/lib/playerGameLog.ts) — without
                    # it, a real end-of-season injury run reads as a string
                    # of real 0-point games and drags every average that
                    # uses this data down hard.
                    if not p.played or p.projected == 0:
                        continue
                    entries = out.setdefault(p.player_id, [])
                    if len(entries) < limit:
                        entries.append({"week": week, "points": p.actual, "projected": p.projected})
    return out


def current_roster_players(season: int | None = None) -> dict[int, list[tuple[int, frozenset[int]]]]:
    """team_id -> [(player_id, eligible_slots), ...] for every player
    currently on that team's roster, read straight from the live
    league.json roster snapshot. Unlike anything derived from completed
    box scores, this works preseason too (zero weeks played) — the one
    moment a roster-strength signal matters most, since that's exactly
    when there's no real game data yet to fall back on. `eligible_slots`
    (ESPN's own `eligibleSlots`) is what lets a caller solve "best possible
    starting lineup" the same way `metrics.optimal_lineup` does for a
    played week, just against a static value instead of that week's score."""
    season = season or config.SEASON
    raw = _load(season, "league")
    rosters: dict[int, list[tuple[int, frozenset[int]]]] = {}
    if not raw:
        return rosters
    for t in raw.get("teams", []):
        players = []
        for e in t.get("roster", {}).get("entries", []):
            player = (e.get("playerPoolEntry") or {}).get("player") or {}
            if "id" in player:
                players.append((player["id"], frozenset(player.get("eligibleSlots", []))))
        rosters[t["id"]] = players
    return rosters


def current_roster_players_with_position(season: int | None = None) -> dict[int, list[tuple[int, frozenset[int], str]]]:
    """Same shape as `current_roster_players()`, plus each player's real
    primary position (POSITION_NAMES, resolved from `defaultPositionId` —
    same source `roster_card.py` already uses) — needed for grouping a
    roster BY position (trade_analyzer_tool.py's starter/depth ratings),
    where "which slots could this player fill" (eligible_slots) isn't the
    same question as "what position is this player, for grouping." A
    parallel function rather than adding a flag to the existing one, since
    `current_roster_players()` already has real callers (simulate.py,
    spectrum.py) that only need the 2-tuple shape."""
    season = season or config.SEASON
    raw = _load(season, "league")
    rosters: dict[int, list[tuple[int, frozenset[int], str]]] = {}
    if not raw:
        return rosters
    for t in raw.get("teams", []):
        players = []
        for e in t.get("roster", {}).get("entries", []):
            player = (e.get("playerPoolEntry") or {}).get("player") or {}
            if "id" in player:
                position = POSITION_NAMES.get(player.get("defaultPositionId", 0), "?")
                players.append((player["id"], frozenset(player.get("eligibleSlots", [])), position))
        rosters[t["id"]] = players
    return rosters


def values_by_pid(season: int, market_values: dict[str, int]) -> dict[int, float]:
    """player_id -> market value, resolved by name against whichever
    KTC-sourced valuation table the caller passes in (redraft or dynasty).
    Shared by every roster-value computation that needs per-player prices
    keyed by id instead of name (playoff-odds roster strength, contend/
    rebuild spectrum's contending value) so name normalization/matching
    only happens in one place."""
    names = {**global_player_names(), **roster_player_names(season)}
    return {pid: market_values.get(_normalize_name(name), 0) for pid, name in names.items()}


def ranks_by_pid(season: int, market_ranks: dict[str, int]) -> dict[int, int]:
    """player_id -> real rank (1 = best), resolved by name against
    whichever rank table the caller passes in (currently just FantasyPros'
    redraft ECR, `valuation.fantasypros_redraft_rank_by_name`). Same name
    universe as `values_by_pid()` (global NFL list + this season's
    rosters, so free agents resolve too, not just rostered players) but
    — unlike that function's `0` default for a market VALUE (an honest
    "the market prices this at nothing") — missing entirely, never a
    fabricated rank, for anyone outside the source's ranked universe: rank
    0 isn't a real rank the way value 0 is a real (if low) value."""
    names = {**global_player_names(), **roster_player_names(season)}
    result: dict[int, int] = {}
    for pid, name in names.items():
        rank = market_ranks.get(_normalize_name(name))
        if rank is not None:
            result[pid] = rank
    return result


def ages_by_pid(market_ages: dict[str, float]) -> dict[int, float]:
    """player_id -> real age, resolved by name against KTC's dynasty-
    rankings fetch (`valuation.ages_by_name`). Global, not season-scoped —
    age is a "right now" fact, so this only needs `global_player_names()`
    (the full NFL-wide id->name cache), unlike `values_by_pid` which also
    layers in one season's roster names. Missing entirely (not 0) for any
    player KTC doesn't rank — a fabricated age is worse than none."""
    names = global_player_names()
    result: dict[int, float] = {}
    for pid, name in names.items():
        age = market_ages.get(_normalize_name(name))
        if age is not None:
            result[pid] = age
    return result


# A started player is "joke lineup" swapped for the best eligible bench
# alternative when the bench player's value (actual-if-played-else-
# projected, same convention the blank-slot fill already uses) beats the
# real starter's by at least this many points — a gap this large isn't a
# normal start/sit judgment call (Tommy, 2026-09-02: "sometimes a team
# owner genuinely believes a player projected for a little less will
# score more" — small gaps are exactly that, left alone on purpose), it's
# the signature of a stale preseason/practice lineup nobody's touched
# since. Calibrated against the real case that prompted this: Tank Dell
# started at WR (projected 0.0) over a benched A.J. Brown (14.02) and
# Omar Cooper Jr. started at FLEX (5.04) over a benched Jahmyr Gibbs
# (21.0) — both real gaps well clear of 10.
JOKE_LINEUP_GAP = 10.0


def best_live_estimate(
    actual: float | None, projected: float, pro_team_id: int, game_dates: dict[int, int],
    live_touches: float | None = None, live_elapsed_fraction: float | None = None,
) -> float:
    """This player's best current estimate for the week: not played yet ->
    `projected`; played and the game's genuinely still live -> the real,
    backtested rest-of-game model (`live_projection.project_rest_of_game`)
    when real touch data is available, else the older `max(actual,
    projected)` blend; played and the game's over -> `actual` alone, full
    stop (blending in `projected` forever would let a real bust hide behind
    its old pregame number — see `optimal_week_projection`'s docstring for
    the full history of both bugs this accounts for).

    Pulled out of `optimal_week_projection` on 2026-09-29 so every caller
    that needs "how good is this player right now" — the sim/matchup cards
    AND the My Team roster cards — shares the exact same model instead of
    each keeping its own copy that can silently drift out of sync (caught
    live: `roster_card.py` had quietly kept the old, pre-2026-09-14 blend
    while this function had already moved on to the touch-based model, so
    the same player could show a different live score on the two pages at
    the same moment)."""
    if actual is None:
        return projected
    if live_elapsed_fraction == 1.0:
        return actual
    if pro_game_likely_over(game_dates.get(pro_team_id)):
        return actual
    if live_touches is not None and live_elapsed_fraction is not None:
        import live_projection  # local import: keeps this optional dependency out of every caller that never touches a live week
        return live_projection.project_rest_of_game(actual, live_touches, live_elapsed_fraction, projected)
    return max(actual, projected)


def player_in_progress(
    actual: float | None, pro_team_id: int, game_dates: dict[int, int],
    live_elapsed_fraction: float | None = None,
) -> bool:
    """True while a player's real game has started but isn't decided yet.
    Reuses the exact same "is this game definitely over" checks
    `best_live_estimate` above already relies on, rather than a third,
    potentially-drifting definition of "over.\""""
    if actual is None:
        return False
    if live_elapsed_fraction == 1.0:
        return False
    return not pro_game_likely_over(game_dates.get(pro_team_id))


def optimal_week_projection(
    season: int, week: int, starting_slots: list[int],
    live_score_override: dict[int, dict] | None = None,
) -> dict[int, dict]:
    """team_id -> {current, projected_final, started, remaining,
    total_starters, lineup} for a week that hasn't been played yet, or is
    only partially played.

    The lineup itself reflects REALITY first: whoever the manager actually
    has entered in each starting slot on ESPN right now. A slot the
    manager has genuinely left BLANK gets auto-filled — with the best
    available bench player for that slot (via `metrics.best_lineup`, same
    matching every other optimal-lineup feature uses), so an unset lineup
    still reads as a real projection instead of "0" (a common state right
    up until kickoff). A lineup the manager HAS set is otherwise shown
    exactly as set, never second-guessed over an ordinary start/sit call —
    EXCEPT a "joke lineup" swap (added 2026-09-02, see `JOKE_LINEUP_GAP`):
    a real started player who hasn't played yet this week and projects
    (or, once their game's kicked off, actually scored) at least
    `JOKE_LINEUP_GAP` points below the best eligible bench alternative
    gets swapped for that bench player too, the same way a blank slot
    already is — a gap that large isn't a real lineup decision, it's a
    stale preseason/practice lineup nobody's touched, and leaving it in
    would understate that team's real chance of winning on the matchup
    card. `assumed_start`/`replaced_name` on each lineup entry below mark
    which slots this happened to and who the real starter was, so the
    card can show it transparently rather than silently overriding it.

    Each player's value (real or bench-filled) is their ACTUAL score
    (`statSourceId: 0`) if they've already played this week, else their
    ESPN PROJECTED score (`statSourceId: 1`) — so the numbers blend in real
    results as the week plays out.

    `current` sums only the already-played members of the lineup (0.0
    before anyone's played). `projected_final` sums the whole lineup
    (actual for the played members, projected for the rest) — the single
    best estimate of where the score ends up. `started` is true the moment
    any lineup member has a real stat line, so the frontend can switch from
    "projected score" to "current score, projected final below" at the
    right moment. `remaining`/`total_starters` count how many of the real
    starting slots (not bench, and not a genuinely-unfillable slot) still
    haven't played, for an "N of M left to play" display. `lineup[]` is one
    entry per real starting slot, in the league's real slot order:
    `{player_id, name, position, slot, actual, projected, played}` —
    `actual` is null until that player has a real stat line. `projected`
    is ESPN's OWN number for `statSourceId: 1` — despite this field's
    name (and Tommy's original, reasonable assumption that ESPN
    live-updates it during a game, and an earlier version of this
    docstring that agreed), confirmed live 2026-09-11 that it does NOT
    move at all once a game starts: a player who finished his real game
    with 2 actual points still showed the exact same `projected` number
    (17) he had before kickoff. `_best_estimate()` (below) accounts for
    both real failure modes this app has now hit: right after kickoff,
    `actual` alone would crater a team's projected score to 0 for anyone
    who'd started scoring nothing yet (fixed 2026-09-10, `max(actual,
    projected)`); but once a game's actually OVER, blending in that same
    frozen `projected` number forever would let a real bust hide behind
    his old rosy pregame number (caught by Tommy: "I'm seeing Puka Nacua
    8.1 points below projection... and none have an icon. All those
    games are finished"). So: not played yet -> `projected`; played and
    the game's still genuinely live -> `max(actual, projected)`; played
    and the game's over (`pro_game_likely_over()`, time-based — see that
    function's own docstring for why there's no real "final" flag to
    read instead) -> `actual` alone, full stop.

    Reads straight from that week's box-score cache — `fetch_season()`
    fetches the current week even before anything in it is decided
    specifically so this has something to read. {} if that cache doesn't
    exist yet (e.g. a fully offline build before any live fetch has ever
    pulled this week).

    `live_score_override` (added 2026-09-13, see `live_score.py` /
    LIVE_PROJECTION_RESEARCH.md): optional {player_id: {points, touches,
    elapsed_fraction}} computed ourselves from ESPN's free public feed,
    refreshable far more often than the private fantasy API this
    function otherwise depends on. Applied only while a player's own
    real game is still genuinely in progress (`not pro_game_likely_over`)
    — once a game's actually over, ESPN's own official `actual` (the
    private feed's number, already read above) wins instead. Our own
    `points` is the fast "right now" approximation; theirs is the real
    record once a game is decided.

    `touches`/`elapsed_fraction` (skill positions only — `None` for D/ST
    and kickers, see `live_score.py`) feed `live_projection.py`'s real,
    backtested rest-of-game model in `_best_estimate()` below, in place
    of the old `max(actual, projected)` blend — a real projection of what
    the player's REMAINING production will be, not just "at least what
    they've already scored." This is what makes a team's live projected
    score and win probability actually react to how the games in
    progress are going, per Tommy's explicit ask (2026-09-14) — before
    this, `projected_final` only ever moved when a player's own `actual`
    changed, never from a live re-projection of what's left in their game."""
    box = _load(season, f"boxscores-week{week}")
    if not box:
        return {}
    from metrics import best_lineup  # local import: metrics imports from parse, so this has to be deferred to call time to dodge a circular import at module load

    game_dates = pro_game_dates(season, week)
    live_score_override = live_score_override or {}

    def _best_estimate(entry: dict) -> float:
        """Thin wrapper around the module-level `best_live_estimate` (see
        its docstring for the model) — used everywhere below that needs
        "how good is this player right now," not just the final
        `projected_final` sum: filling a genuinely blank starting slot and
        the joke-lineup bench comparison both need the same number."""
        return best_live_estimate(
            entry["actual"], entry["projected"], entry["pro_team_id"], game_dates,
            entry.get("live_touches"), entry.get("live_elapsed_fraction"),
        )

    def _is_in_progress(entry: dict) -> bool:
        """Thin wrapper around the module-level `player_in_progress` —
        added 2026-09-14 (Tommy: "some way to identify which players are
        currently in game") so the frontend can visually flag them (bold,
        e.g.) separately from a player who hasn't played yet or whose game
        is already final."""
        return player_in_progress(entry["actual"], entry["pro_team_id"], game_dates, entry.get("live_elapsed_fraction"))

    pro = pro_team_schedule(season)
    out: dict[int, dict] = {}
    for m in box.get("schedule", []):
        for side in (m.get("home"), m.get("away")):
            if not side or "teamId" not in side:
                continue

            real_by_slot: dict[int, list[dict]] = {}
            bench: list[dict] = []
            for e in side.get("rosterForCurrentScoringPeriod", {}).get("entries", []):
                player = (e.get("playerPoolEntry") or {}).get("player") or {}
                pid = player.get("id")
                if pid is None:
                    continue
                eligible = frozenset(player.get("eligibleSlots", []))
                actual, projected = None, 0.0
                for stat in player.get("stats", []):
                    if stat.get("scoringPeriodId") != week or stat.get("statSplitTypeId") != 1:
                        continue
                    if stat.get("statSourceId") == 0:
                        actual = stat.get("appliedTotal", 0.0)
                    elif stat.get("statSourceId") == 1:
                        projected = stat.get("appliedTotal", 0.0)
                live_touches, live_elapsed_fraction = None, None
                override_entry = live_score_override.get(pid)
                if override_entry is not None and not pro_game_likely_over(game_dates.get(player.get("proTeamId", 0))):
                    actual = override_entry["points"]
                    live_touches = override_entry.get("touches")
                    live_elapsed_fraction = override_entry.get("elapsed_fraction")
                entry = {
                    "player_id": pid, "eligible": eligible,
                    "name": player.get("fullName", ""),
                    "position": POSITION_NAMES.get(player.get("defaultPositionId", 0), ""),
                    "pro_team": pro.get(player.get("proTeamId", 0), {}).get("abbrev", ""),
                    "pro_team_id": player.get("proTeamId", 0),
                    "actual": actual, "projected": projected, "played": actual is not None,
                    "live_touches": live_touches, "live_elapsed_fraction": live_elapsed_fraction,
                }
                lineup_slot = e.get("lineupSlotId", BENCH_SLOT)
                if lineup_slot in NON_STARTING:
                    bench.append(entry)
                else:
                    real_by_slot.setdefault(lineup_slot, []).append(entry)
            if not real_by_slot and not bench:
                continue

            # Walk the league's real starting-slot structure; a slot the
            # manager has genuinely entered a player into keeps that exact
            # player (this tracks reality, not a suggested better lineup).
            # Only a slot with nobody real assigned gets marked for the
            # bench auto-fill pass below.
            lineup_by_index: list[dict | None] = [None] * len(starting_slots)
            empty_indices = []
            for i, slot_id in enumerate(starting_slots):
                pool = real_by_slot.get(slot_id)
                if pool:
                    lineup_by_index[i] = pool.pop(0)
                else:
                    empty_indices.append(i)

            bench_by_pid = {b["player_id"]: b for b in bench}
            used_bench_pids: set[int] = set()
            if empty_indices and bench:
                empty_slot_ids = [starting_slots[i] for i in empty_indices]
                # A bench player whose own game has ALREADY started is
                # excluded here too, not just from the joke-lineup swap
                # below — added 2026-09-14, the same real bug Tommy
                # caught (Jalen Coker, genuinely benched — confirmed real
                # lineupSlotId 20/BE in the raw data — still got pulled
                # into a genuinely-blank second flex slot). ESPN locks a
                # player's own roster slot the moment their real game
                # kicks off; a manager can no longer move them at that
                # point even if they wanted to, so a bench player still
                # sitting there once their game starts is exactly as
                # real and final a fact as an explicit bench assignment,
                # for ANY slot, not only one they might have displaced a
                # worse starter from. If that leaves no eligible
                # candidate left at all, the slot correctly falls through
                # to the `player_id: null` placeholder below — an honest
                # "can't tell" is better than guessing wrong with someone
                # real ESPN data already shows was never going to play.
                candidates = [
                    (b["player_id"], b["eligible"], _best_estimate(b))
                    for b in bench if not b["played"]
                ]
                _, _assigned, rel_index_by_player = best_lineup(candidates, empty_slot_ids)
                for pid, rel_i in rel_index_by_player.items():
                    lineup_by_index[empty_indices[rel_i]] = bench_by_pid[pid]
                    used_bench_pids.add(pid)

            # Joke-lineup swap — see JOKE_LINEUP_GAP's comment. Only a real
            # started player who hasn't played yet (a completed game is a
            # real result, not up for debate) and only against bench
            # players not already spent filling a genuinely blank slot
            # above.
            #
            # A bench candidate whose OWN game has already started
            # (`b["played"]`) is skipped too — added 2026-09-14, a real
            # bug caught live by Tommy: Deejay genuinely benched Jalen
            # Coker for real (a deliberate decision, not an untouched
            # lineup), but this loop kept pulling Coker INTO the lineup
            # anyway because whoever Deejay actually started projected
            # lower and hadn't played yet. Once a bench player's own real
            # game kicks off, ESPN itself locks their roster slot — he
            # can no longer move them into the lineup even if he wanted
            # to — so a bench player still sitting there at that point is
            # exactly as real and final a decision as the started player
            # being evaluated for a swap, not a "hasn't been touched"
            # situation this heuristic should keep overriding. Tommy:
            # "once a player's game has actually started, it should lock
            # in that they were either benched or started."
            assumed_by_index: dict[int, str] = {}
            for i, slot_id in enumerate(starting_slots):
                entry = lineup_by_index[i]
                if entry is None or entry["played"]:
                    continue
                entry_value = _best_estimate(entry)
                best_pid, best_value = None, entry_value
                for b in bench:
                    if b["player_id"] in used_bench_pids or slot_id not in b["eligible"] or b["played"]:
                        continue
                    b_value = _best_estimate(b)
                    if b_value > best_value:
                        best_pid, best_value = b["player_id"], b_value
                if best_pid is not None and best_value - entry_value >= JOKE_LINEUP_GAP:
                    assumed_by_index[i] = entry["name"]
                    lineup_by_index[i] = bench_by_pid[best_pid]
                    used_bench_pids.add(best_pid)

            # Always one entry per real starting slot, even when nobody at
            # all (real or bench) is eligible to fill it (e.g. a team with
            # no D/ST currently rostered) — an empty slot (player_id: null)
            # instead of silently dropping it, same convention `metrics.
            # optimal_lineup` uses for a real played week. Skipping it here
            # would compact this team's list while the OTHER team's stayed
            # full length, desyncing the two side-by-side columns a card
            # renders them in.
            lineup = [
                {
                    "player_id": entry["player_id"], "name": entry["name"], "position": entry["position"],
                    "pro_team": entry["pro_team"], "pro_team_id": entry["pro_team_id"],
                    "slot": SLOT_NAMES.get(slot_id, ""),
                    "actual": round(entry["actual"], 2) if entry["actual"] is not None else None,
                    "projected": round(entry["projected"], 2),
                    # The real, backtested rest-of-game re-projection
                    # (added 2026-09-14, Tommy: "for players in game, show
                    # the players live projection instead of their
                    # pre-game one") — identical to `projected` for anyone
                    # not currently `in_progress` (not played yet, OR
                    # already decided), so a caller can safely always
                    # prefer this over `projected` for DISPLAY, while
                    # `pregame_projected` (set in simulate.py's
                    # `_with_hot_cold`, unaffected by this) stays the
                    # frozen baseline on_fire/on_ice and every other
                    # "vs. projection" comparison is still judged against.
                    #
                    # Deliberately NOT `_best_estimate(entry)` here — that
                    # returns the real `actual` once a game's decided
                    # (correct for the TEAM-level projected_final sum,
                    # which should reflect real locked-in points, not a
                    # stale guess), but showing that on a per-player
                    # matchup card would repeat the same number twice
                    # ("18/18") instead of letting actual-vs-projected
                    # stay comparable. Caught live, 2026-09-14 — Tommy:
                    # "when a player's game ends, the projection listed on
                    # their matchup card reverts to pre-game so we can see
                    # the comparison between actual and projected score.
                    # live projection should only show during the
                    # player's game." So: the live model's estimate ONLY
                    # while genuinely `in_progress`; the plain frozen
                    # pregame number both before kickoff and once decided.
                    "live_projected": round(_best_estimate(entry), 2) if _is_in_progress(entry) else round(entry["projected"], 2),
                    "played": entry["played"],
                    "in_progress": _is_in_progress(entry),
                    "assumed_start": i in assumed_by_index,
                    "replaced_name": assumed_by_index.get(i),
                }
                if (entry := lineup_by_index[i]) else
                {"player_id": None, "name": None, "position": None, "pro_team": None, "pro_team_id": None,
                 "slot": SLOT_NAMES.get(slot_id, ""), "actual": None, "projected": None, "live_projected": None,
                 "played": False, "in_progress": False, "assumed_start": False, "replaced_name": None}
                for i, slot_id in enumerate(starting_slots)
            ]
            current = sum(p["actual"] for p in lineup if p["played"])
            # From `lineup_by_index` (the full entry dicts, still carrying
            # `live_touches`/`live_elapsed_fraction`), not the trimmed
            # `lineup` list above — those two fields are internal to this
            # computation, not part of the public lineup-entry shape this
            # function documents and the frontend reads.
            projected_final = sum(_best_estimate(e) for e in lineup_by_index if e is not None)
            started = any(p["played"] for p in lineup)
            filled = [p for p in lineup if p["player_id"] is not None]

            # How much REAL uncertainty this team's own score still has left
            # — used by simulate.py to shrink the win-probability model's
            # sigma as the week actually gets decided, instead of treating a
            # near-final score with the same spread as a pregame one (see
            # that module's own comment for the bug this fixes, caught live
            # by Tommy 2026-09-14: a team down 50+ points with only 3 of 10
            # starters left, each already midway through their own games,
            # was still reading as a real 14% chance to win). 1.0 per real
            # starting slot when nothing about that player is decided yet
            # (hasn't played, or no live data at all — the honest pregame
            # default), shrinking toward 0 the further along their actual
            # game is, and exactly 0 once it's genuinely final — so this
            # naturally reduces to the ORIGINAL pregame behavior (fraction
            # 1.0, no change to the sigma) and only kicks in as real games
            # actually progress.
            def _remaining_uncertainty(e: dict | None) -> float:
                if e is None or not e["played"]:
                    return 1.0
                frac = e.get("live_elapsed_fraction")
                if frac is not None:
                    return 1.0 - frac
                return 0.0 if pro_game_likely_over(game_dates.get(e["pro_team_id"])) else 0.5
            remaining_uncertainty_fraction = (
                sum(_remaining_uncertainty(e) for e in lineup_by_index) / len(lineup_by_index)
                if lineup_by_index else 1.0
            )

            out[side["teamId"]] = {
                "current": round(current, 2),
                "projected_final": round(projected_final, 2),
                "started": started,
                "remaining": sum(1 for p in filled if not p["played"]),
                "total_starters": len(filled),
                "remaining_uncertainty_fraction": round(remaining_uncertainty_fraction, 4),
                "lineup": lineup,
            }
    return out


def _load(season: int, name: str):
    path = _season_dir(season) / f"{name}.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)["data"]


def _parse_player(entry: dict, week: int) -> PlayerWeek | None:
    ppe = entry.get("playerPoolEntry")
    if not ppe:
        return None
    player = ppe["player"]

    actual, played, projected = 0.0, False, None
    for stat in player.get("stats", []):
        if stat.get("scoringPeriodId") != week or stat.get("statSplitTypeId") != 1:
            continue
        if stat.get("statSourceId") == 0:
            actual = round(stat.get("appliedTotal", 0.0), 2)
            played = True
        elif stat.get("statSourceId") == 1:
            projected = round(stat.get("appliedTotal", 0.0), 2)

    slot_id = entry.get("lineupSlotId", BENCH_SLOT)
    if not played and "appliedStatTotal" in ppe and slot_id not in NON_STARTING:
        # Legacy per-season archive (2017, via leagueHistory + mRoster): no
        # per-week statSourceId/scoringPeriodId breakdown survives in
        # player.stats — but this entry's own appliedStatTotal IS that
        # week's real score (verified by reconciling against ESPN's
        # official team total). Every entry present here is a real starter
        # (the legacy response never includes bench), so it's safe to treat
        # any of these as "played" — there's no real-vs-projected
        # distinction to preserve, only a real result.
        actual = round(ppe.get("appliedStatTotal", 0.0), 2)
        played = True
        slot_id = LEGACY_POSITION_SLOT.get(player.get("defaultPositionId", 0), slot_id)

    return PlayerWeek(
        player_id=player["id"],
        name=player.get("fullName", f"Player {player['id']}"),
        position=POSITION_NAMES.get(player.get("defaultPositionId", 0), "?"),
        slot_id=slot_id,
        eligible_slots=frozenset(player.get("eligibleSlots", [])),
        actual=actual,
        played=played,
        projected=projected,
        pro_team_id=player.get("proTeamId", 0),
    )


def _parse_side(side: dict, week: int, is_home: bool, home_bonus: float) -> TeamWeek:
    roster = side.get("rosterForCurrentScoringPeriod") or side.get("rosterForMatchupPeriod") or {}
    entries = roster.get("entries", [])
    lineup = [p for e in entries if (p := _parse_player(e, week)) is not None]
    return TeamWeek(
        team_id=side["teamId"],
        week=week,
        total=round(side.get("totalPoints", 0.0), 2),
        lineup=lineup,
        is_home=is_home,
        home_bonus=home_bonus if is_home else 0.0,
        adjustment=round(side.get("adjustment", 0.0), 2),
    )


def load_league(season: int | None = None) -> LeagueData:
    season = season or config.SEASON
    raw = _load(season, "league")
    if raw is None:
        raise FileNotFoundError(f"No cached league.json for {season} — run fetch first")

    settings = raw["settings"]
    slot_counts = settings["rosterSettings"]["lineupSlotCounts"]
    starting_slots = []
    for slot_id_str, count in sorted(slot_counts.items(), key=lambda kv: int(kv[0])):
        slot_id = int(slot_id_str)
        if slot_id in NON_STARTING or count <= 0:
            continue
        starting_slots.extend([slot_id] * count)

    members = {m["id"]: m.get("displayName", "?") for m in raw.get("members", [])}
    teams = {}
    for t in raw["teams"]:
        owners = [members.get(o, "?") for o in t.get("owners", [])]
        rec = t.get("record", {}).get("overall", {})
        div_rec = t.get("record", {}).get("division", {})
        teams[t["id"]] = TeamInfo(
            team_id=t["id"],
            name=t.get("name") or f"{t.get('location', '')} {t.get('nickname', '')}".strip(),
            abbrev=t.get("abbrev", ""),
            logo=t.get("logo", ""),
            owner=", ".join(owners),
            division_id=t.get("divisionId", 0),
            wins=rec.get("wins", 0),
            losses=rec.get("losses", 0),
            ties=rec.get("ties", 0),
            points_for=round(rec.get("pointsFor", 0.0), 2),
            points_against=round(rec.get("pointsAgainst", 0.0), 2),
            division_wins=div_rec.get("wins", 0),
            division_losses=div_rec.get("losses", 0),
            division_ties=div_rec.get("ties", 0),
            streak_type=rec.get("streakType", ""),
            streak_length=rec.get("streakLength", 0),
            playoff_seed=t.get("playoffSeed", 0),
            final_rank=t.get("rankCalculatedFinal", 0),
        )

    schedule_settings = settings["scheduleSettings"]
    scoring_settings = settings.get("scoringSettings", {})
    league = LeagueData(
        season=season,
        name=settings["name"],
        team_count=settings["size"],
        reg_season_weeks=schedule_settings["matchupPeriodCount"],
        playoff_team_count=schedule_settings["playoffTeamCount"],
        playoff_seeding_rule=schedule_settings["playoffSeedingRule"],
        home_team_bonus=scoring_settings.get("homeTeamBonus", 0) or 0,
        playoff_home_team_bonus=scoring_settings.get("playoffHomeTeamBonus", 0) or 0,
        starting_slots=starting_slots,
        teams=teams,
        weeks={},
    )
    league.divisions = {d.get("id", 0): d.get("name", "") for d in schedule_settings.get("divisions", [])}

    status = raw.get("status", {})
    league.current_matchup_period = status.get("currentMatchupPeriod", 0)
    league.scoring_period_id = raw.get("scoringPeriodId", 0)
    league.first_scoring_period = status.get("firstScoringPeriod", 1)
    league.final_scoring_period = status.get("finalScoringPeriod", 17)
    league.previous_seasons = [y for y in status.get("previousSeasons", []) if y < season]

    with open(_season_dir(season) / "league.json", encoding="utf-8") as f:
        league.fetched_at = json.load(f).get("fetched_at", "")

    # Full-season schedule, played or not (upcoming matchups, H2H history)
    for m in raw.get("schedule", []):
        home = m.get("home", {})
        away = m.get("away")
        if not home:
            continue
        if m.get("matchupPeriodId", 0) > config.FINAL_COUNTED_WEEK:
            continue
        tier = m.get("playoffTierType", "NONE")
        league.full_schedule.append(ScheduleEntry(
            matchup_period=m.get("matchupPeriodId", 0),
            home_id=home.get("teamId"),
            away_id=away.get("teamId") if away else None,
            winner=m.get("winner", "UNDECIDED"),
            home_score=round(home.get("totalPoints", 0.0), 2),
            away_score=round(away.get("totalPoints", 0.0), 2) if away else 0.0,
            is_playoff=tier != "NONE",
            playoff_tier=tier,
        ))

    # Completed weeks — whatever box-score caches exist, capped at the last
    # week this league counts (week 17 is dead to us)
    for path in sorted(_season_dir(season).glob("boxscores-week*.json")):
        week = int(path.stem.replace("boxscores-week", ""))
        if week > config.FINAL_COUNTED_WEEK:
            continue
        box = _load(season, f"boxscores-week{week}")
        matchups = []
        for m in box.get("schedule", []):
            if m.get("winner") == "UNDECIDED":
                continue
            if "home" not in m:
                continue
            tier = m.get("playoffTierType", "NONE")
            bonus = league.playoff_home_team_bonus if tier != "NONE" else league.home_team_bonus
            home = _parse_side(m["home"], week, is_home=True, home_bonus=bonus)
            away = _parse_side(m["away"], week, is_home=False, home_bonus=0.0) if "away" in m else None
            matchups.append(MatchupWeek(
                week=week,
                matchup_period=m.get("matchupPeriodId", week),
                home=home,
                away=away,
                is_playoff=tier != "NONE",
                playoff_tier=tier,
                winner=m.get("winner", "UNDECIDED"),
            ))
        if matchups:
            league.weeks[week] = matchups

    # Transaction history (for Waiver Hero and the activity feed).
    # ESPN's mTransactions2 endpoint ignores the `scoringPeriodId` request
    # param entirely — every per-week fetch actually returns the league's
    # FULL transaction history to date, not just that week's slice (checked
    # directly: week0's and week1's cached responses are byte-for-byte the
    # same 137 transactions). Since every cached `transactions-week*.json`
    # file is really a full-history snapshot, looping over all of them and
    # appending each one's transactions double/triple/N-counted every real
    # event — dedup on ESPN's own transaction `id` (stable across every
    # snapshot that happens to include it) fixes this without needing to
    # change the fetch/cache layer itself.
    seen_tx_ids: set[str] = set()
    for path in sorted(_season_dir(season).glob("transactions-week*.json")):
        week = int(path.stem.replace("transactions-week", ""))
        raw_tx = _load(season, f"transactions-week{week}")
        for tx in raw_tx.get("transactions", []):
            if tx.get("status") != "EXECUTED":
                continue
            tx_id = tx.get("id")
            if tx_id is not None:
                if tx_id in seen_tx_ids:
                    continue
                seen_tx_ids.add(tx_id)
            date = tx.get("processDate") or tx.get("proposedDate") or 0
            tx_type = tx.get("type")
            # Since every snapshot is really full-history (see above), the
            # loop's own `week` (from the filename) is meaningless as an
            # event week now — a transaction that really happened in week 5
            # would get permanently mislabeled week 0 just because week0's
            # snapshot was fetched after it existed. Each transaction
            # carries its own real `scoringPeriodId`, which is what
            # actually matters downstream (ownership.py's stint-boundary
            # logic keys off `ActivityEvent.week`).
            tx_week = tx.get("scoringPeriodId", week)
            for item in tx.get("items", []):
                item_type = item.get("type")
                if item_type == "ADD" and tx_type in ("FREEAGENT", "WAIVER"):
                    action = "WAIVER_ADDED" if tx_type == "WAIVER" else "FA_ADDED"
                    ev = ActivityEvent(date=date, week=tx_week, action=action,
                                       team_id=item.get("toTeamId") or tx.get("teamId"),
                                       player_id=item["playerId"],
                                       bid=tx.get("bidAmount", 0) if tx_type == "WAIVER" else 0)
                    league.activity.append(ev)
                    league.adds.setdefault((ev.team_id, ev.player_id), []).append(date)
                elif item_type == "DROP":
                    league.activity.append(ActivityEvent(
                        date=date, week=tx_week, action="DROPPED",
                        team_id=item.get("fromTeamId") or tx.get("teamId"),
                        player_id=item["playerId"]))
                elif tx_type == "TRADE_ACCEPT":
                    league.activity.append(ActivityEvent(
                        date=date, week=tx_week, action="TRADED",
                        team_id=item.get("fromTeamId") or tx.get("teamId"),
                        player_id=item["playerId"],
                        to_team_id=item.get("toTeamId")))
    league.activity.sort(key=lambda e: -e.date)

    # The league-view schedule omits playoffTierType — patch tiers in from the
    # box-score data so consolation games are identifiable everywhere
    tier_by_matchup: dict[tuple[int, int | None, int | None], tuple[str, bool]] = {}
    for week, matchups in league.weeks.items():
        for m in matchups:
            key = (m.matchup_period, m.home.team_id, m.away.team_id if m.away else None)
            tier_by_matchup[key] = (m.playoff_tier, m.is_playoff)
    for s in league.full_schedule:
        hit = tier_by_matchup.get((s.matchup_period, s.home_id, s.away_id))
        if hit:
            s.playoff_tier, s.is_playoff = hit

    # Week-end dates from the pro schedule (last game start per scoring period)
    pro = _load(season, "proschedule")
    if pro:
        for team in pro.get("settings", {}).get("proTeams", []):
            for period, games in team.get("proGamesByScoringPeriod", {}).items():
                for g in games:
                    w = int(period)
                    league.week_end_dates[w] = max(league.week_end_dates.get(w, 0), g.get("date", 0))

    return league
