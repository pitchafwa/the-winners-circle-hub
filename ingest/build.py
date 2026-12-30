"""Build entrypoint: fetch (unless --offline) then write the JSON contract
to web/public/data/. The file shapes are documented in DATA.md and mirrored
by web/src/types/data.ts — change all three together or not at all.

Usage:
    python build.py                  # fetch current season + build all cached seasons
    python build.py --offline        # rebuild from cache only, no network
    python build.py --season 2025    # build one specific season (implies no fetch of others)
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import datetime, timezone

import config
import fp_projections
import frozen_history
import ktc_history
import metrics
import ownership
import parse
import pick_tracking
import player_pool
import roster_card
import season as season_clock
import future_strength
import spectrum
import trade_grades

# Rookie draft rounds this league has ever run — matches ingest/pick_values.json
DRAFT_ROUNDS = [1, 2, 3, 4]
PICK_FUTURES_HORIZON_YEARS = 3

# Real per-pick draft dates aren't tracked anywhere (manual_draft/*.csv has
# no date column, just round/pick/team/player) — a rookie draft happens in
# one sitting, so one proxy date per season is enough to price it against
# ktc_history's real archive. Tommy's call: a documented approximation
# (mid-to-late August, not a tracked exact date) rather than digging up the
# real day for each season. Checked git blame on the manual_draft CSVs
# first — all three were added within the same two-week window in one bulk
# import session, so that's not a usable signal either, just when they
# happened to get typed into this repo.
DRAFT_DATE_PROXY_MD = "08-20"

# ESPN's box-score API still returns per-player lineup + points data for
# these seasons even though the box-score web page stops displaying it —
# confirmed by reconciling summed starter points against ESPN's own recorded
# team totals. 2018 is full quality (same shape as 2019+, real bench). 2017
# is real but reduced: starters only, no bench, no exact lineup slot
# (parse.py falls back to the player's default position). 2012-2016 were
# tested and rejected — ESPN's archive for those years is missing a
# meaningful, inconsistent fraction of player entries per week (worse the
# further back), so summed lineups don't reconcile against the real team
# score and there's no reliable way to detect/fill the gaps.
#
# Upper bound is config.SEASON (exclusive), not a fixed year — fetch_season()
# only ever fetches box scores for the CURRENT live season, so once a season
# stops being current (2024, 2025, ...) it needs this same historical path
# to stay regenerable at all, especially on a cache-cold environment (CI)
# that can't just rely on a box-score cache fetched back when that season
# WAS current (2026-08-26: this exact gap silently wiped 2024/2025's
# matchups data on the first automated CI run, since nothing re-fetched
# them and the stale-file cleanup below took the resulting empty
# completed_weeks() as "these weeks don't exist" instead of "couldn't
# check this run").
FIRST_BOXSCORE_YEAR = 2017
FIRST_LIVE_YEAR = 2024  # seasons this app fetched while they were played: their pages also use the cached NFL schedule


def _cache_covers(league: "parse.LeagueData") -> bool:
    """Does the raw cache hold everything a finished season was published from? If not, its published files stand."""
    if season_clock.published_meta(league.season) is None:
        return True
    return season_clock.has_all_weeks(league.season, league) and (
        league.season < FIRST_LIVE_YEAR or bool(parse.pro_team_schedule(league.season)))


def fetch_current():
    """Fetch the live season, moving on to the next one when it's ready. If the first fetch of a new season
    fails, nothing of it is kept and the finished one stays."""
    import fetch
    new = season_clock.next_ready()
    if new:
        old, config.SEASON = config.SEASON, new
        print(f"Starting season {new}...")
        try:
            return fetch.fetch_season()[0]
        except Exception as e:  # noqa: BLE001
            print(f"SEASON {new} NOT STARTED: {e}", file=sys.stderr)
            config.SEASON = old
            shutil.rmtree(config.CACHE_DIR / str(new), ignore_errors=True)
    print(f"Fetching season {config.SEASON}...")
    try:
        return fetch.fetch_season()[0]
    except Exception as e:  # noqa: BLE001
        print(f"FETCH FAILED: {e}", file=sys.stderr)
        print("Continuing with previously cached data.", file=sys.stderr)
        return None


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))
    # OneDrive sync (and, for files under active dev, the Vite file watcher
    # holding a read handle) intermittently locks the target just long
    # enough to fail an atomic rename on Windows — genuinely transient, so
    # retry with backoff rather than aborting the whole build over it.
    max_attempts = 20
    for attempt in range(max_attempts):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            if attempt == max_attempts - 1:
                raise
            time.sleep(0.5)
    print(f"  wrote {path.relative_to(config.ROOT)}")


def _record_str(w, l, t):
    return f"{w}-{l}" + (f"-{t}" if t else "")


def build_draft(league: "parse.LeagueData", dynasty_values: dict[str, int], valuation_updated_at: str | None,
                pick_curves: dict[str, dict[str, list[float]]] | None) -> None:
    """draft.json for one season. On its own so a finished season whose other pages are kept as published
    still gets its rookies' current values."""
    season = league.season
    out_dir = config.DATA_DIR / str(season)
    generated_at = datetime.now(timezone.utc).isoformat()
    names = {**parse.global_player_names(),
             **parse.roster_player_names(season),
             **metrics.player_names(league)}
    # Draft grades come ONLY from the hand-entered rookie draft (this dynasty
    # league drafts by text; ESPN's mDraftDetail is the keeper import and lies)
    picks, draft_problems = parse.load_manual_draft(season, league.teams, names)
    for prob in draft_problems:
        print(f"  manual draft {season}: {prob}", file=sys.stderr)

    # Price this season's draft class against REAL market values on (a proxy
    # for) its actual draft date, not today's — see DRAFT_DATE_PROXY_MD's
    # comment. Falls back to the live/static current-day values (the old
    # behavior) per-player/per-round wherever ktc_history has no real
    # historical data for that specific lookup, never fabricated.
    draft_date = f"{season}-{DRAFT_DATE_PROXY_MD}"
    season_dynasty_values = dict(dynasty_values)
    for p in picks:
        # parse.load_manual_draft()'s pick dicts carry the raw name under
        # "player_name_raw", not "player" — a real bug lived here for a
        # while: p.get("player") always returned None, so this loop never
        # actually overlaid a single historical value, silently falling
        # back to today's live dynasty_values for every pick in every
        # season. Caught live: Raheem Mostert's real 2024-08-20 value
        # (3413 — confirmed real in the archive) was showing as 0 in
        # 2024's draft.json, because he's fallen off today's live KTC
        # rankings entirely (not in dynasty_values at all -> the .get(...,
        # 0) default) and the historical overlay meant to catch exactly
        # this case was never actually running.
        name = p.get("player_name_raw")
        if not name:
            continue
        hist = ktc_history.value_on_date(name, draft_date)
        if hist is not None:
            season_dynasty_values[parse._normalize_name(name)] = hist
    live_pick_values = parse.pick_values_for_season(season, pick_curves)
    season_pick_values = {}
    for round_str, live_curve in live_pick_values.items():
        hist_curve = [ktc_history.pick_value_on_date(season, int(round_str), slot, draft_date) for slot in range(1, 11)]
        season_pick_values[round_str] = hist_curve if all(v is not None for v in hist_curve) else live_curve

    draft = metrics.compute_draft(league, picks, names, season_dynasty_values, valuation_updated_at,
                                  season_pick_values)
    if draft:
        _write(out_dir / "draft.json", {
            "generated_at": generated_at, **draft, "problems": draft_problems})
    else:
        # a stale grade file must not outlive its data source
        (out_dir / "draft.json").unlink(missing_ok=True)


def build_season(season: int, dynasty_values: dict[str, int] | None = None,
                 valuation_updated_at: str | None = None,
                 redraft_values: dict[str, int] | None = None,
                 pick_curves: dict[str, dict[str, list[float]]] | None = None,
                 redraft_ranks: dict[str, int] | None = None,
                 offline: bool = False) -> dict:
    """Write every data file for one season. Returns summary for seasons.json."""
    league = parse.load_league(season)
    out_dir = config.DATA_DIR / str(season)
    generated_at = datetime.now(timezone.utc).isoformat()

    coach = metrics.compute_coach(league)
    all_play = metrics.compute_all_play(league)
    awards = metrics.compute_superlatives(league, coach)
    power = metrics.compute_power_rankings(league, all_play)
    trades = metrics.compute_trades(league)
    consistency = metrics.compute_consistency(league)

    # power_score (metrics.power_score_1_100(), 1-100): same all-in-one
    # roster-strength number the standings table and matchup-card upset
    # alert both use (see simulate.py's sim.json section for the shared
    # computation) — "right now" market value, priced against THIS
    # roster read straight off the live league.json. Only meaningful for
    # the season actually being played: a finished season's cached
    # roster is a stale snapshot from whenever it was last fetched, and
    # today's redraft market has no real opinion on players who've since
    # retired, so pricing it here would silently read as "this team was
    # bad" when it's really "these players aren't in today's market at
    # all." None (not a misleadingly-low real number) for every other
    # season, same "missing should look missing" convention as
    # ages_by_pid()/fp_projections.py.
    power_score_by_team: dict[int, float | None] = {tid: None for tid in league.teams}
    if not league.season_over and redraft_values:
        redraft_by_pid = parse.values_by_pid(season, redraft_values)
        rosters = parse.current_roster_players(season)
        power_score_by_team = {
            tid: metrics.power_score_1_100(
                metrics.redraft_lineup_value(rosters.get(tid, []), redraft_by_pid, league.starting_slots))
            for tid in league.teams
        }
    # name resolution: global NFL list < current rosters < box scores
    names = {**parse.global_player_names(),
             **parse.roster_player_names(season),
             **metrics.player_names(league)}

    completed = league.completed_weeks()

    # ---- meta.json --------------------------------------------------------
    meta = {
        "generated_at": generated_at,
        "fetched_at": league.fetched_at,
        "season": season,
        "league_id": config.LEAGUE_ID,
        "name": league.name,
        "team_count": league.team_count,
        "reg_season_weeks": league.reg_season_weeks,
        "playoff_team_count": league.playoff_team_count,
        "playoff_seeding_rule": league.playoff_seeding_rule,
        "home_team_bonus": league.home_team_bonus,
        "playoff_home_team_bonus": league.playoff_home_team_bonus,
        "current_matchup_period": league.current_matchup_period,
        "scoring_period_id": league.scoring_period_id,
        "final_scoring_period": league.final_scoring_period,
        # league rule, not an ESPN field: the week-17 game is always this
        # league's championship, regardless of what ESPN's own
        # final_scoring_period says for a given season (see config.py)
        "championship_week": config.FINAL_COUNTED_WEEK,
        "season_over": league.season_over,
        # started = games have been played; box-score caches may be absent for
        # history seasons, so the decided schedule is the fallback evidence.
        # `league.scoring_period_id > 0` (added 2026-09-14) covers the real
        # gap the other two miss: week 1 can have real NFL games under way
        # — actual box scores coming in — for HOURS before the first
        # fantasy matchup of the week is fully decided (`completed`/
        # `winner` both need EVERY game in a week done, not just one).
        # Confirmed live: real week 1 games playing, `season_started`
        # still read `false`, which hid 2026 from the player card's
        # season picker entirely. `scoring_period_id` stays 0 all
        # preseason (see `parse.current_fantasy_week`'s docstring) and
        # only ever turns nonzero once the real season has actually begun
        # airing, same signal that function already trusts for "has this
        # week really started."
        "season_started": bool(completed) or league.scoring_period_id > 0 or any(
            s.winner != "UNDECIDED" for s in league.full_schedule),
        "completed_weeks": completed,
        "starting_slots": [parse.SLOT_NAMES[s] for s in league.starting_slots],
        "divisions": [{"id": k, "name": v} for k, v in sorted(league.divisions.items())],
        "previous_seasons": league.previous_seasons,
        "teams": [
            {
                "id": t.team_id, "name": t.name, "abbrev": t.abbrev,
                "logo": t.logo, "owner": t.owner, "division_id": t.division_id,
                "nickname": (parse.owner_aliases().get(t.team_id) or [None])[0],
            }
            for t in league.teams.values()
        ],
    }
    _write(out_dir / "meta.json", meta)

    # ---- standings.json ---------------------------------------------------
    race = metrics.division_race(league)
    playoff_standing = metrics.compute_playoff_standing(league)
    rows = []
    for t in league.teams.values():
        ap = all_play[t.team_id]
        season_coach = coach[t.team_id]["season"]
        team_race = race.get(t.team_id, {})
        rows.append({
            "team_id": t.team_id,
            "power_score": power_score_by_team.get(t.team_id),
            "seed": t.playoff_seed,
            "final_rank": t.final_rank,
            # real, progressive playoff-adjusted standing — see
            # metrics.compute_playoff_standing()'s docstring. None for a
            # team that hasn't appeared in a real WINNERS_BRACKET game
            # (either the playoffs haven't started yet, or this team
            # didn't make the real bracket) — filled in below, in seed
            # order, once every bracket team's slot is known.
            "standing_rank": playoff_standing.get(t.team_id),
            "wins": t.wins, "losses": t.losses, "ties": t.ties,
            "record": _record_str(t.wins, t.losses, t.ties),
            "win_pct": round((t.wins + 0.5 * t.ties) / max(t.wins + t.losses + t.ties, 1), 4),
            # 0 before week 1 is a real ESPN value but not a meaningful one —
            # null so the frontend renders "—" the same way it already does
            # for every other not-yet-meaningful preseason stat below.
            "points_for": t.points_for if completed else None,
            "points_against": t.points_against if completed else None,
            "division_id": t.division_id,
            "division_record": _record_str(t.division_wins, t.division_losses, t.division_ties),
            "division_rank": team_race.get("division_rank"),
            "games_back": team_race.get("games_back"),
            "cushion": team_race.get("cushion"),
            "streak": f"{t.streak_type[0]}{t.streak_length}" if t.streak_type else "",
            "all_play_wins": ap["wins"], "all_play_losses": ap["losses"], "all_play_ties": ap["ties"],
            "all_play_record": _record_str(ap["wins"], ap["losses"], ap["ties"]),
            "all_play_pct": ap["pct"],
            "expected_wins": ap["expected_wins"] if completed else None,
            "luck": ap["luck"],
            # season-long lineup production vs the perfect-lineup ceiling
            "lineup_points": season_coach.get("actual"),
            "optimal_points": season_coach.get("optimal"),
            "coach_rating": season_coach.get("rating"),
            "bench_points_lost": season_coach.get("bench_lost"),
            "consistency": consistency.get(t.team_id),
        })
    # Non-bracket teams (missed the real playoffs, or the playoffs haven't
    # started) keep exactly their current seed-based order — only fill in
    # their standing_rank AFTER every real bracket team already has one, so
    # they always sort below the playoff group as a block, same as before
    # playoff_standing existed at all when it's empty (preseason/regular
    # season: every row falls into this branch, numbering 1..N by seed,
    # identical to the old seed-only sort).
    non_bracket = sorted((r for r in rows if r["standing_rank"] is None),
                         key=lambda r: r["seed"] if r["seed"] else 99)
    next_rank = len(playoff_standing) + 1
    for r in non_bracket:
        r["standing_rank"] = next_rank
        next_rank += 1
    rows.sort(key=lambda r: r["standing_rank"])
    _write(out_dir / "standings.json", {"generated_at": generated_at, "rows": rows})

    # ---- standings_by_week.json --------------------------------------------
    # "What did the standings look like after week N" — see
    # metrics.standings_by_week()'s docstring for what's computed vs. left
    # None per season. Every season with real schedule data gets an entry
    # here (2012 on); box-score-dependent columns just come back None for
    # a season/week that has no box-score cache, same "known weeks only"
    # fallback the season-total numbers already use.
    by_week = metrics.standings_by_week(league)
    weeks_out: dict[str, list[dict]] = {}
    for w, team_rows in by_week.items():
        week_rows = []
        for tid, r in team_rows.items():
            t = league.teams[tid]
            week_rows.append({
                "team_id": tid,
                "power_score": None,  # not tracked as-of-week (a "right now" market snapshot, not historical)
                "seed": r["standing_rank"], "final_rank": r["standing_rank"],
                "standing_rank": r["standing_rank"],
                "wins": r["wins"], "losses": r["losses"], "ties": r["ties"],
                "record": _record_str(r["wins"], r["losses"], r["ties"]),
                "win_pct": round((r["wins"] + 0.5 * r["ties"]) / max(r["wins"] + r["losses"] + r["ties"], 1), 4),
                "points_for": r["points_for"], "points_against": r["points_against"],
                "division_id": t.division_id,
                "division_record": "",  # not tracked as-of-week; not shown as its own column anyway
                "division_rank": r["division_rank"], "games_back": r["games_back"], "cushion": r["cushion"],
                "streak": r["streak"],
                "all_play_wins": r["all_play_wins"], "all_play_losses": r["all_play_losses"],
                "all_play_ties": r["all_play_ties"],
                "all_play_record": _record_str(r["all_play_wins"], r["all_play_losses"], r["all_play_ties"]),
                "all_play_pct": r["all_play_pct"],
                "expected_wins": r["expected_wins"], "luck": r["luck"],
                "lineup_points": r["lineup_points"], "optimal_points": r["optimal_points"],
                "coach_rating": r["coach_rating"], "bench_points_lost": r["bench_points_lost"],
                "consistency": r["consistency"],
            })
        week_rows.sort(key=lambda r: r["standing_rank"])
        weeks_out[str(w)] = week_rows
    _write(out_dir / "standings_by_week.json", {"generated_at": generated_at, "weeks": weeks_out})

    # ---- power.json -------------------------------------------------------
    _write(out_dir / "power.json", {
        "generated_at": generated_at,
        "weights": metrics.POWER_WEIGHTS,
        "weeks": {str(w): rows_ for w, rows_ in power.items()},
        "latest_week": max(power) if power else None,
    })

    # ---- superlatives.json ------------------------------------------------
    # Same cache-cold hazard as the matchups cleanup above: `awards` comes
    # from `league.weeks` (via compute_superlatives), so a run that couldn't
    # fetch this season's box scores computes an empty award list — writing
    # that unconditionally would silently erase a season's real award
    # history. Only skip the write when there's already a real file to
    # protect; a genuinely new season with no games yet still gets one.
    if completed or not (out_dir / "superlatives.json").exists():
        _write(out_dir / "superlatives.json", {
            "generated_at": generated_at,
            "awards_meta": metrics.AWARD_META,
            "awards": [
                {"week": a.week, "key": a.award_key, "team_id": a.team_id,
                 "value": a.value, "detail": a.detail,
                 "player_id": a.player_id, "player_name": a.player_name}
                for a in awards
            ],
        })

    # ---- matchups/week-N.json --------------------------------------------
    pro_abbrev = {tid: info["abbrev"] for tid, info in parse.pro_team_schedule(season).items()}
    # Only ever true for the app's actual live current season — a past
    # season being rebuilt can have a stale/leftover current_matchup_period
    # that happens to collide with one of ITS OWN real week numbers
    # (confirmed live: crashed rebuilding 2017 otherwise), which would
    # wrongly try to apply live-game pinning logic to a season that's been
    # over for years and has no "pregame" state left to pin at all.
    current_week = parse.current_fantasy_week(league) if season == config.SEASON and not league.season_over else None
    live_game_dates = parse.pro_game_dates(season, current_week) if current_week else {}

    def side_json(tw, week, recent_by_pid, pregame_by_pid):
        if tw is None:
            return None
        c = coach[tw.team_id]["weeks"][week]
        is_live_week = current_week is not None and week == current_week

        def _player_json(p):
            # For the week actually being played right now, judge
            # on_fire/on_ice against the PRE-GAME projection (pinned
            # below, before kickoff) using a live-adjusted current
            # estimate — never the raw actual alone, which sits at 0.0
            # for the first several minutes of a game and would read as
            # a false "ice cold" the instant a player's game starts. For
            # any other (already-decided) week, this is unchanged: the
            # real final actual against ESPN's own projection. See
            # `parse.hot_cold_status`'s docstring for the full reasoning
            # — Tommy, 2026-09-10, flagged both this and the matching
            # team-projected-score bug the same day.
            if is_live_week:
                # Keeps refreshing to the latest ESPN number right up
                # until PREGAME_FREEZE_MINUTES before this player's real
                # kickoff (so late injury/inactive news still gets
                # captured), then holds still. See
                # `parse.pregame_projection_locked`'s docstring — Tommy,
                # 2026-09-11: "I wouldn't freeze the first projection you
                # see... freeze the pre game projection 30 minutes before
                # that game's kickoff."
                existing_pin = pregame_by_pid.get(p.player_id)
                kickoff = live_game_dates.get(p.pro_team_id)
                if existing_pin is not None and parse.pregame_projection_locked(kickoff):
                    pregame = existing_pin
                else:
                    pregame = p.projected
                if not p.played:
                    live_estimate = p.projected
                elif p.projected is None or parse.pro_game_likely_over(kickoff):
                    # Once the game's actually over, trust the real
                    # score alone — ESPN's own `projected` number
                    # doesn't move during the game at all (confirmed
                    # live, 2026-09-11), so blending it in forever would
                    # let a real bust hide behind their old pregame
                    # number. See `parse.pro_game_likely_over`'s
                    # docstring.
                    live_estimate = p.actual
                else:
                    live_estimate = max(p.actual, p.projected)
            else:
                pregame = p.projected
                live_estimate = p.actual if p.played else None
            on_fire, on_ice = parse.hot_cold_status(
                p.position, p.played, live_estimate, pregame,
                recent_by_pid.get(p.player_id, []),
            )
            return {"player_id": p.player_id, "name": p.name, "position": p.position,
                    "pro_team": pro_abbrev.get(p.pro_team_id, ""),
                    "slot": p.slot_name, "started": p.started, "actual": p.actual,
                    "projected": p.projected, "pregame_projected": pregame, "played": p.played,
                    "on_fire": on_fire, "on_ice": on_ice}

        return {
            "team_id": tw.team_id,
            "total": tw.total,
            "lineup_points": tw.lineup_points,
            "home_bonus": tw.home_bonus,
            "adjustment": tw.adjustment,
            "is_home": tw.is_home,
            "optimal_points": c["optimal"],
            "coach_rating": c["rating"],
            "bench_points_lost": c["bench_lost"],
            "optimal_lineup": c["optimal_assignment"],
            "lineup": [
                _player_json(p)
                for p in sorted(tw.lineup, key=lambda x: (not x.started, x.slot_id))
            ],
        }

    # drop stale week files beyond what the league counts (e.g. old week-17s)
    # — but only when this run actually has real box-score data to compare
    # against. `completed` empty doesn't mean "this season has no weeks," it
    # can just as easily mean "the box-score cache for this season wasn't
    # available this run" (a cache-cold environment — CI never persists
    # ingest/.cache/ between runs — and this season isn't the one live
    # fetch_season() covers). Wiping every real matchup file on that
    # ambiguity actually happened once (2026-08-26, cost 2024/2025's real
    # historical data); only clean up once we have positive evidence
    # (completed is non-empty) that we're looking at real, current data.
    if completed:
        for old in (out_dir / "matchups").glob("week-*.json") if (out_dir / "matchups").exists() else []:
            if int(old.stem.replace("week-", "")) not in completed:
                old.unlink()

    # Pre-game projection for the CURRENT week only, pinned before kickoff
    # and carried forward — read back from `sim.json`'s OWN previous
    # build (below), the same "the committed output is the durable
    # memory, not the evictable ingest/.cache/" pattern `frozen_history.py`/
    # `frozen_ownership.py` already established (no new cache file
    # needed). Deliberately NOT `matchups/week-{current_week}.json`: that
    # file only ever gets written once a week's matchups are fully
    # DECIDED (`league.weeks` itself is built the same way, filtering out
    # any still-UNDECIDED matchup) — during the actual live game window
    # this whole feature is for, it doesn't exist yet and never updates,
    # so reading it would silently re-seed the "pin" from today's live
    # value on EVERY build and never actually hold still. `sim.json`, by
    # contrast, rebuilds every run for exactly as long as the season's
    # live (`not league.season_over`), so it's the one file that's
    # actually warm throughout the live window. A player already pinned
    # there keeps that exact number forever (even once their game's over
    # and ESPN's own `projected` has moved on); a player seen for the
    # first time this week (just added, or this is the season's first
    # build ever) gets pinned at whatever ESPN's projection reads RIGHT
    # NOW, which is the real pre-game number in the overwhelming common
    # case — this build almost always runs long before kickoff, not for
    # the first time mid-game. Computed once here (not per-week-in-the-
    # loop below) since `simulate.run()` further down needs this exact
    # same dict for `sim.json`'s own live matchup cards — the two share
    # one pin, they don't each keep a separate one.
    live_week_pregame_by_pid: dict[int, float] = {}
    prev_sim_path = out_dir / "sim.json"
    if prev_sim_path.exists():
        with open(prev_sim_path, encoding="utf-8") as f:
            prev_sim_data = json.load(f)
        for m in prev_sim_data.get("this_week_matchups", []):
            for lineup_key in ("home_lineup", "away_lineup"):
                for p in m.get(lineup_key, []):
                    if p.get("player_id") is not None and p.get("pregame_projected") is not None:
                        live_week_pregame_by_pid[p["player_id"]] = p["pregame_projected"]

    for week in completed:
        # "As of week W," not "as of right now" — see recent_player_performance's
        # own docstring for why a rewritten-every-build historical box score
        # can't just reuse a single global on-fire/on-ice snapshot. Feeds
        # the PRE_GAME (hasn't-played-yet) side of hot_cold_status only —
        # a player who HAS played that week is judged on that week's own
        # actual/projected instead, so this lookup only matters for a
        # still-in-progress "week" (bye entries just fail the len<3 check
        # harmlessly).
        recent_by_pid = parse.recent_player_performance(league, upto_week=week)
        pregame_by_pid = live_week_pregame_by_pid if week == current_week else {}

        _write(out_dir / "matchups" / f"week-{week}.json", {
            "generated_at": generated_at,
            "week": week,
            "matchups": [
                {"matchup_period": m.matchup_period, "winner": m.winner,
                 "is_playoff": m.is_playoff, "playoff_tier": m.playoff_tier,
                 "home": side_json(m.home, week, recent_by_pid, pregame_by_pid),
                 "away": side_json(m.away, week, recent_by_pid, pregame_by_pid)}
                for m in league.weeks[week]
            ],
            "late_swings": metrics.compute_late_swings(league, week, parse.pro_game_dates(season, week)),
        })

    # ---- teams.json -------------------------------------------------------
    week_avgs = []
    for w in completed:
        totals = [tw.total for m in league.weeks[w] for tw in (m.home, m.away) if tw]
        week_avgs.append({"week": w, "avg": round(sum(totals) / len(totals), 2) if totals else None})

    # Real win-probability-added per player-week (playoffs included),
    # computed once here and reused below both for each team's own
    # `wpa_report` and for `mvp_race.json` further down -- one pass over
    # the season instead of two.
    wpa_by_week = metrics.weekly_wpa(league)

    teams_out = []
    for tid, t in league.teams.items():
        weekly = []
        for w in completed:
            tw = league.team_week(tid, w)
            if tw is None:
                continue
            m = next(mm for mm in league.weeks[w]
                     if mm.home.team_id == tid or (mm.away and mm.away.team_id == tid))
            opp = m.away if m.home.team_id == tid else m.home
            is_home = m.home.team_id == tid
            won = (m.winner == "HOME") == is_home and m.winner in ("HOME", "AWAY")
            c = coach[tid]["weeks"][w]
            weekly.append({
                "week": w,
                "points": tw.total,
                "lineup_points": tw.lineup_points,
                "opponent_id": opp.team_id if opp else None,
                "opponent_points": opp.total if opp else None,
                "is_home": is_home,
                "result": "T" if m.winner == "TIE" else ("W" if won else "L"),
                "is_playoff": m.is_playoff,
                "optimal_points": c["optimal"],
                "coach_rating": c["rating"],
                "bench_points_lost": c["bench_lost"],
                "all_play": all_play[tid]["weeks"].get(w),
                "top_scorers": [
                    {"player_id": p.player_id, "name": p.name, "position": p.position,
                     "pro_team": pro_abbrev.get(p.pro_team_id, ""), "points": p.actual}
                    for p in sorted(tw.starters(), key=lambda p: -p.actual)[:3]
                ],
            })

        # Real win-probability-added, aggregated per started player this
        # team actually ran out (replaces the old actual-vs-projected
        # table -- see mvp_race.json / metrics.weekly_wpa() for why: a
        # shared bar for every player at the position, converted into what
        # it actually meant to a team's chances of winning, beats each
        # player being graded against their own preseason number). Only
        # counts weeks `wpa_by_week` actually has this player in -- a
        # consolation-bracket playoff week is silently absent from there
        # (see weekly_wpa's docstring), so it's silently skipped here too,
        # same "missing should look missing" convention as everywhere else.
        wpa_agg: dict[int, dict] = {}
        for w in completed:
            tw = league.team_week(tid, w)
            if tw is None:
                continue
            week_wpa = wpa_by_week.get(w, {})
            for p in tw.starters():
                wpa = week_wpa.get(p.player_id)
                if wpa is None:
                    continue
                a = wpa_agg.setdefault(p.player_id, {
                    "player_id": p.player_id, "name": p.name, "position": p.position,
                    "pro_team": pro_abbrev.get(p.pro_team_id, ""),
                    "starts": 0, "wpa": 0.0})
                a["starts"] += 1
                a["wpa"] = round(a["wpa"] + wpa["wpa"], 3)

        upcoming = [
            {"matchup_period": s.matchup_period,
             "opponent_id": s.away_id if s.home_id == tid else s.home_id,
             "is_home": s.home_id == tid}
            for s in league.full_schedule
            if s.winner == "UNDECIDED" and (s.home_id == tid or s.away_id == tid)
        ]

        teams_out.append({
            "team_id": tid,
            "weekly": weekly,
            "wpa_report": sorted(wpa_agg.values(), key=lambda a: -a["wpa"]),
            "upcoming": upcoming,
            "season": {
                "coach": coach[tid]["season"],
                "all_play": {k: all_play[tid][k] for k in
                             ("wins", "losses", "ties", "pct", "expected_wins", "luck")},
            },
        })
    # Same cache-cold hazard as matchups/superlatives/activity above —
    # `weekly`/`projection_report` come from the per-week box-score cache,
    # so an empty `completed` would otherwise wipe a season's real
    # week-by-week team history.
    if completed or not (out_dir / "teams.json").exists():
        _write(out_dir / "teams.json", {
            "generated_at": generated_at,
            "league_weekly_avg": week_avgs,
            "teams": teams_out,
        })

    # ---- activity.json ------------------------------------------------------
    # `events` comes from `transactions-week*.json` (`fetch_transactions_raw`)
    # — a genuinely independent fetch from the box-score cache that gates
    # `completed`/matchups/superlatives. Gating this write on `completed`
    # (real GAME weeks finished) was copied from that guard but doesn't fit:
    # waiver adds/drops/trades happen all preseason, well before any game
    # week completes, so during preseason `completed` is permanently empty
    # and this guard silently froze the whole activity feed at whatever it
    # was the moment the file first got created — a real bug found
    # 2026-08-26 (9 days of real preseason transactions missing, because a
    # rebuild had run once with `completed` empty and every run since just
    # skipped the write). `league.activity` itself is the right signal: a
    # live fetch (cache-cold or not) always returns this season's real
    # to-date transactions since that call doesn't depend on any box-score
    # cache, so a non-empty result here is trustworthy even preseason — the
    # only case this should still preserve the existing file is a truly
    # empty local cache (e.g. an `--offline` run before any live fetch has
    # ever populated `.cache`), which also yields empty `league.activity`.
    if league.activity or completed or not (out_dir / "activity.json").exists():
        _write(out_dir / "activity.json", {
            "generated_at": generated_at,
            "events": [
                {"date": e.date, "week": e.week, "action": e.action, "team_id": e.team_id,
                 "player_id": e.player_id,
                 "player_name": names.get(e.player_id, f"Player {e.player_id}"),
                 "bid": e.bid, "to_team_id": e.to_team_id}
                for e in league.activity
            ],
            "trades": trades,
            "pick_ownership": [
                {**pick_tracking.resolve(p["season"], p["round"], p["original_team_id"], p["owned_by_team_id"]),
                 "via": p.get("via", "")}
                for p in metrics.pick_ownership(season)
            ],
        })

    # ---- extras: swap, positions, recaps, draft, sim ----------------------
    if completed:
        _write(out_dir / "schedule_swap.json", {
            "generated_at": generated_at,
            "rows": metrics.compute_schedule_swap(league),
        })
        _write(out_dir / "positions.json", {
            "generated_at": generated_at,
            **metrics.compute_positions(league),
        })
        _write(out_dir / "recaps.json", {
            "generated_at": generated_at,
            "recaps": {str(w): r for w, r in metrics.compute_recaps(league, awards).items()},
        })

    build_draft(league, dynasty_values, valuation_updated_at, pick_curves)

    if not league.season_over and league.full_schedule:
        import simulate
        history = None
        for prev in sorted(league.previous_seasons, reverse=True):
            if (config.CACHE_DIR / str(prev) / "league.json").exists():
                history = parse.load_league(prev)
                break

        # Live scores computed ourselves from ESPN's free public boxscore
        # feed, refreshable far more often than the private fantasy API
        # this whole build otherwise depends on — see live_score.py /
        # LIVE_PROJECTION_RESEARCH.md. Only attempted for the live current
        # week (current_week is None for a past/offline/preseason build);
        # wrapped defensively since this hits an external service this
        # app doesn't control — a hiccup here must fall back to the
        # private feed's own (slower but already-working) numbers, never
        # break the build.
        live_score_override = {}
        if current_week and not offline:
            try:
                import fetch
                import scoring as fantasy_scoring
                import live_score
                raw_league = fetch.read_cache("league", season=season)
                scoring_items = raw_league["data"]["settings"]["scoringSettings"]["scoringItems"]
                rules = fantasy_scoring.build_rules(scoring_items)
                live_score_override = live_score.compute_live_scores_for_week(season, current_week, rules)
            except Exception as exc:  # noqa: BLE001 — any failure here must not break the build, private-feed numbers are still correct, just slower
                print(f"  live score fetch failed, falling back to private feed only: {exc}", file=sys.stderr)

        sim = simulate.run(league, history, redraft_values, live_week_pregame_by_pid, live_score_override)
        if sim:
            _write(out_dir / "sim.json", {"generated_at": generated_at, **sim})

        # ---- sim_by_week.json: real playoff odds AS OF each completed
        # week, current season only — the trend behind the League page's
        # overlaid chart and My Team's single-team version. Expensive (a
        # full Monte Carlo run per week), so read back whatever this file
        # already has on disk first and only recompute what's actually new
        # (simulate.playoff_pct_by_week() reuses every already-cached week
        # except the latest — same "completed weeks are immutable, only
        # the current one refreshes" rule fetch.py's own box-score fetch
        # already follows). Confirmed live: a cold run across a real
        # 14-week season took ~23s; a cached rerun (only the latest week
        # recomputed) took ~1s.
        by_week_path = out_dir / "sim_by_week.json"
        cached_weeks: dict[int, dict[int, float]] = {}
        if by_week_path.exists():
            with open(by_week_path, encoding="utf-8") as f:
                cached_weeks = {int(w): {int(tid): p for tid, p in row.items()}
                                for w, row in json.load(f)["weeks"].items()}
        by_week = simulate.playoff_pct_by_week(league, history, redraft_values, cached_weeks)
        _write(by_week_path, {
            "generated_at": generated_at,
            "weeks": {str(w): {str(tid): p for tid, p in row.items()} for w, row in by_week.items()},
        })
    else:
        # A finished season has no "playoff odds" left to show — and a
        # sim.json from back when this season was still live would just
        # sit there forever, stale, once season_over flips true (this
        # block only ever regenerates it, never revisits an old one). Same
        # "stale file must not outlive its data source" rule as draft.json.
        (out_dir / "sim.json").unlink(missing_ok=True)
        (out_dir / "sim_by_week.json").unlink(missing_ok=True)

    # ---- mvp_race.json: League page "MVP Race" chart — unlike sim.json,
    # this has NO "today's live roster" dependency (it's built entirely
    # from real completed-week box scores: actual score, started slot,
    # position), so it works for any season with that data on file, not
    # just the current one. Tommy, 2026-09-08: "add the data for whichever
    # previous seasons we have enough [data] to actually include it."
    # Written whenever real data comes back (2017 on — HISTORICAL_
    # BOXSCORE_YEARS — plus the live current season once week 1's in the
    # books); unlinked, never left stale, for a season with none (2012-2016,
    # a box-score-data gap this app has hit before, or the current season
    # before its first week is decided). Includes the playoffs (see
    # `weekly_wpa`'s docstring) — reuses the same `wpa_by_week` computed
    # above for `teams_out` rather than a second pass over the season.
    mvp = metrics.mvp_race_by_week(league, wpa_by_week=wpa_by_week)
    if mvp["players"]:
        pro_teams = parse.pro_team_schedule(season)
        for p in mvp["players"].values():
            p["pro_team"] = pro_teams.get(p.pop("pro_team_id"), {}).get("abbrev", "")
        _write(out_dir / "mvp_race.json", {"generated_at": generated_at, **mvp})
    else:
        (out_dir / "mvp_race.json").unlink(missing_ok=True)

    # ---- roster.json (live roster cards, current season only) -------------
    # "Current roster" only means something for the season still being
    # played — a finished season has no live lineup to show, and the raw
    # league.json roster snapshot this reads doesn't reflect a past
    # season's roster anyway (it's always TODAY'S roster). Same
    # stale-file-must-not-outlive-its-data-source rule as sim.json/draft.json.
    if not league.season_over:
        # Only this season's actually-rostered players, NOT
        # global_player_names()'s full ~2,600-player NFL-wide pool (that
        # merge is right for values_by_pid()'s valuation use case, where
        # any player anywhere might matter, but wrong here — it triples
        # the real chunk count against the rate-limited API for names
        # that will never appear on a roster card anyway).
        fp_points = fp_projections.points_by_pid(
            season, parse.current_fantasy_week(league),
            parse.roster_player_names(season),
            offline=offline,
        )
        # Pre-game projections pinned last build, read back from this
        # module's own previous committed output — see
        # `roster_card.build_roster_cards`'s docstring / `parse.
        # hot_cold_status`'s for the full reasoning.
        pregame_by_pid: dict[int, float] = {}
        prev_roster_path = out_dir / "roster.json"
        if prev_roster_path.exists():
            with open(prev_roster_path, encoding="utf-8") as f:
                prev_roster = json.load(f)
            for team in prev_roster.get("teams", {}).values():
                for group_name in ("starters", "bench", "ir"):
                    for card in team.get(group_name, []):
                        if card.get("player_id") is not None and card.get("pregame_projection") is not None:
                            pregame_by_pid[card["player_id"]] = card["pregame_projection"]
        cards = roster_card.build_roster_cards(season, league, fp_points, pregame_by_pid, live_score_override)
        if cards:
            _write(out_dir / "roster.json", {
                "generated_at": generated_at,
                "current_week": parse.current_fantasy_week(league),
                "teams": cards,
            })
        else:
            (out_dir / "roster.json").unlink(missing_ok=True)
    else:
        (out_dir / "roster.json").unlink(missing_ok=True)

    # ---- player_pool.json (Players page — browse every rostered player +
    # every free agent, current season only) ---------------------------
    # Same lifecycle rule as roster.json right above: a live snapshot of
    # "who owns this player right now," not a historical record, so it
    # only ever exists for the season still being played.
    if not league.season_over:
        dynasty_by_pid = parse.values_by_pid(season, dynasty_values) if dynasty_values else {}
        fp_rank_by_pid = parse.ranks_by_pid(season, redraft_ranks) if redraft_ranks else {}
        pool = player_pool.build_player_pool(season, dynasty_by_pid, fp_rank_by_pid)
        if pool:
            _write(out_dir / "player_pool.json", {
                "generated_at": generated_at,
                "players": pool,
            })
        else:
            (out_dir / "player_pool.json").unlink(missing_ok=True)
    else:
        (out_dir / "player_pool.json").unlink(missing_ok=True)

    # ---- schedule.json (full season, for H2H matrix + bump chart) ---------
    _write(out_dir / "schedule.json", {
        "generated_at": generated_at,
        "entries": [
            {"matchup_period": s.matchup_period, "home_id": s.home_id, "away_id": s.away_id,
             "winner": s.winner, "home_score": s.home_score, "away_score": s.away_score,
             "is_playoff": s.is_playoff, "playoff_tier": s.playoff_tier}
            for s in league.full_schedule
        ],
    })

    return {
        "season": season,
        "name": league.name,
        "completed_weeks": len(completed),
        "season_over": league.season_over,
        "season_started": meta["season_started"],
    }


# Badge types — icon/tone rendering is the frontend's job; truth lives here.
BADGE_META = {
    "champion":             {"label": "League Champion",        "tone": "gold"},
    "runner_up":            {"label": "Runner-up",              "tone": "positive"},
    "reg_season_title":     {"label": "#1 Seed",                "tone": "positive"},
    "points_title":         {"label": "Points Title",           "tone": "positive"},
    "superlative_champion": {"label": "Superlative Champion",   "tone": "gold"},
    "best_coach_season":    {"label": "Best Coach",             "tone": "positive"},
    "record_high_week":     {"label": "Single-Week Record",     "tone": "gold"},
    "last_place":           {"label": "Last Place",             "tone": "negative"},
    "record_low_week":      {"label": "Single-Week Low",        "tone": "negative"},
    "bench_king":           {"label": "Most Points Benched",    "tone": "negative"},
}


def _season_badge_facts(league: "parse.LeagueData") -> tuple[list[dict], dict | None]:
    """One season's badge-worthy facts, self-contained (team_id-tagged
    dicts, no shared closures) so they can be frozen to disk and replayed
    later without ever reloading that season's raw ESPN cache — see
    frozen_history.py. `record_candidate` is populated even for a season
    still in progress (needed for the live current-season record-week
    comparison); the badges list itself only once `season_over`."""
    season = league.season
    facts: list[dict] = []

    def award(team_id, btype, detail):
        facts.append({
            "team_id": team_id, "type": btype, "detail": detail,
            "team_name_then": league.teams[team_id].name if team_id in league.teams else "",
        })

    cand_high = cand_low = None  # [score, team_id, matchup_period, team_name_then]
    for s in league.full_schedule:
        if s.winner == "UNDECIDED" or s.away_id is None:
            continue
        # regular season only — playoff teams play strictly more real
        # games than the field did all year, so letting a playoff week
        # set the all-time single-week record would be an unfair extra
        # shot at it purely for having stayed alive
        if s.matchup_period > league.reg_season_weeks:
            continue
        for score, tid in ((s.home_score, s.home_id), (s.away_score, s.away_id)):
            if score <= 0:
                continue  # missing data, not a real shutout
            name = league.teams[tid].name if tid in league.teams else ""
            if cand_high is None or score > cand_high[0]:
                cand_high = [score, tid, s.matchup_period, name]
            if cand_low is None or score < cand_low[0]:
                cand_low = [score, tid, s.matchup_period, name]
    record_candidate = {"high": cand_high, "low": cand_low} if (cand_high or cand_low) else None

    if not league.season_over:
        return facts, record_candidate

    for t in league.teams.values():
        if t.final_rank == 1:
            award(t.team_id, "champion", f"Won the {season} championship")
        elif t.final_rank == 2:
            award(t.team_id, "runner_up", f"Lost the {season} final")
        if t.final_rank == league.team_count and league.team_count > 0:
            award(t.team_id, "last_place", f"Finished last in {season}")
        if t.playoff_seed == 1:
            award(t.team_id, "reg_season_title", f"#1 seed in {season}")

    by_pf = max(league.teams.values(), key=lambda t: t.points_for)
    if by_pf.points_for > 0:
        award(by_pf.team_id, "points_title", f"Most points in {season} ({by_pf.points_for:g})")

    coach = metrics.compute_coach(league)
    rated = [(tid, c["season"]) for tid, c in coach.items() if c["season"].get("rating")]
    if rated:
        tid, c = max(rated, key=lambda kv: kv[1]["rating"])
        award(tid, "best_coach_season", f"Best coach of {season} ({c['rating']:.1%} of optimal)")
        tid, c = max(rated, key=lambda kv: kv[1]["bench_lost"])
        award(tid, "bench_king", f"Left {c['bench_lost']:g} points on the bench in {season}")

        awards_list = metrics.compute_superlatives(league, coach)
        points: dict[int, int] = {}
        for a in awards_list:
            points[a.team_id] = points.get(a.team_id, 0) + metrics.AWARD_META[a.award_key]["points"]
        if points:
            champ = max(points, key=lambda t: points[t])
            award(champ, "superlative_champion",
                  f"{season} Superlative Champion ({points[champ]:+d} pts)")

    return facts, record_candidate


def _season_h2h_facts(league: "parse.LeagueData") -> list[dict]:
    """One season's team-pair W/L/T contribution, additive across seasons
    — see _season_badge_facts' docstring for why this is split out."""
    pairs: dict[tuple[int, int], dict[str, int]] = {}
    for e in league.full_schedule:
        if e.winner == "UNDECIDED" or e.away_id is None:
            continue
        a, b = sorted((e.home_id, e.away_id))
        rec = pairs.setdefault((a, b), {"a_wins": 0, "b_wins": 0, "ties": 0})
        a_is_home = e.home_id == a
        if e.winner == "TIE":
            rec["ties"] += 1
        elif (e.winner == "HOME") == a_is_home:
            rec["a_wins"] += 1
        else:
            rec["b_wins"] += 1
    return [{"team_a": a, "team_b": b, **v} for (a, b), v in sorted(pairs.items())]


def _season_facts(season: int, frozen: dict) -> tuple[list[dict], dict | None, list[dict]]:
    """(badges, record_candidate, h2h) for one season — replayed from the
    frozen snapshot when one exists and this isn't the live current
    season (so a real change is never possible), otherwise computed
    fresh from cache and, the moment it turns out to be a genuinely done
    season, frozen into `frozen` in place (persisted by the caller)."""
    key = str(season)
    if season != config.SEASON and key in frozen:
        e = frozen[key]
        return e["badges"], e.get("record_candidate"), e.get("h2h", [])
    league = parse.load_league(season)
    badges, record_candidate = _season_badge_facts(league)
    h2h = _season_h2h_facts(league)
    if season != config.SEASON and league.season_over and season_clock.has_all_weeks(season, league):
        frozen_history.freeze_season(frozen, season, badges, record_candidate, h2h)
    return badges, record_candidate, h2h


def build_badges(seasons: list[int], frozen: dict) -> None:
    """Cross-season badge ledger, keyed by franchise (ESPN team id — owner
    changes travel with the slot). Rank-based badges only for finished
    seasons; single-week records span every scored matchup we have."""
    badges: dict[int, list[dict]] = {}
    high = low = None  # (score, team_id, season, matchup_period, team_name_then)

    for season in sorted(seasons):
        facts, record_candidate, _h2h = _season_facts(season, frozen)
        for b in facts:
            entry = dict(b)
            tid = entry.pop("team_id")
            badges.setdefault(tid, []).append({**entry, "season": season})
        if record_candidate:
            h, l = record_candidate.get("high"), record_candidate.get("low")
            if h and (high is None or h[0] > high[0]):
                high = (h[0], h[1], season, h[2], h[3])
            if l and (low is None or l[0] < low[0]):
                low = (l[0], l[1], season, l[2], l[3])

    if high:
        score, tid, season, mp, name = high
        badges.setdefault(tid, []).append({
            "type": "record_high_week", "season": season, "team_name_then": name,
            "detail": f"League-record {score:g} points (week {mp}, {season})",
        })
    if low:
        score, tid, season, mp, name = low
        badges.setdefault(tid, []).append({
            "type": "record_low_week", "season": season, "team_name_then": name,
            "detail": f"League-record low {score:g} points (week {mp}, {season})",
        })

    # Hand-entered badges: seasons ESPN no longer serves (2012-2017), plus
    # corrections to auto-computed badges for real-world facts ESPN's own
    # standings can't capture (e.g. a season decided by extenuating
    # circumstances outside the app's data). `suppress` removes an
    # auto-computed badge before the manual `badges` additions are applied,
    # so a correction reads as "replace", not "also show the wrong one."
    manual_path = config.ROOT / "ingest" / "manual_badges.json"
    unassigned: list[dict] = []
    if manual_path.exists():
        with open(manual_path, encoding="utf-8") as f:
            manual = json.load(f)
        for s in manual.get("suppress", []):
            lst = badges.get(s["team_id"])
            if lst is None:
                print(f"  suppress entry for unknown team_id, skipped: {s}", file=sys.stderr)
                continue
            before = len(lst)
            lst[:] = [b for b in lst if not (b["season"] == s["season"] and b["type"] == s["type"])]
            if len(lst) == before:
                print(f"  suppress entry matched nothing (already gone?): {s}", file=sys.stderr)
        for m in manual.get("badges", []):
            if m.get("type") not in BADGE_META:
                print(f"  manual badge with unknown type skipped: {m}", file=sys.stderr)
                continue
            entry = {
                "type": m["type"], "season": m["season"],
                "detail": m.get("detail") or f"{BADGE_META[m['type']]['label']}, {m['season']} (league records)",
                "team_name_then": m.get("team_name_then", ""),
            }
            if m.get("team_id") is not None:
                badges.setdefault(m["team_id"], []).append(entry)
            else:
                unassigned.append(entry)

    for lst in badges.values():
        lst.sort(key=lambda b: (b["season"], b["type"]))
    _write(config.DATA_DIR / "badges.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "badge_meta": BADGE_META,
        "teams": {str(tid): lst for tid, lst in sorted(badges.items())},
        "unassigned": unassigned,
    })


def cached_seasons() -> list[int]:
    if not config.CACHE_DIR.exists():
        return []
    return sorted(
        (int(p.name) for p in config.CACHE_DIR.iterdir()
         if p.is_dir() and (p / "league.json").exists()),
        reverse=True,
    )


def built_seasons() -> list[int]:
    """Every season with a real, already-built meta.json sitting in
    DATA_DIR — a superset of cached_seasons() whenever this run's
    ingest/.cache/ doesn't hold every season's raw league.json (e.g. a CI
    run whose actions/cache restore is stale, partial, or evicted: GitHub
    evicts caches over the 10GB repo cap or after 7 days unused, and this
    workflow's per-run unique cache key means storage only ever grows
    until that happens — 2026-08-29 confirmed live: seasons.json quietly
    shrank from all 15 real seasons down to just 3 over several automated
    runs, even though 2012-2023's own JSON files sat on disk untouched
    and correct the whole time, because seasons.json's own season list
    was built from cached_seasons() alone). Two uses, both read-only
    against DATA_DIR, never all_seasons (badges/h2h aggregation
    genuinely needs a fresh cache-backed parse.load_league() per season,
    so those stay scoped to whatever's cache-available this run): (1)
    seasons.json's own listing, self-healing against a thin cache
    without ever silently computing cross-season stats from stale/
    partial data; (2) main()'s pre-loop historical backfill, skipping
    any year already here rather than blindly re-attempting a live ESPN
    fetch for it every single run regardless of whether that year would
    even get rebuilt this run — 2026-08-31 confirmed live: this used to
    unconditionally re-attempt fetching ALL of 2012-2023's history every
    run whenever the CI cache was thin, a real contributor to that same
    run's later 429 flooding on the current season's own fetches.
    build_season() is guarded elsewhere to never overwrite real
    per-season data with an empty result on a cache-miss run, so a
    season showing up here always has trustworthy JSON behind it, cache
    or no cache this run."""
    if not config.DATA_DIR.exists():
        return []
    return sorted(
        (int(p.name) for p in config.DATA_DIR.iterdir()
         if p.is_dir() and p.name.isdigit() and (p / "meta.json").exists()),
        reverse=True,
    )


def _season_summary(season: int) -> dict:
    """Read a season's seasons.json summary straight back off its own
    meta.json — used so seasons.json can always list every cached season,
    not just whichever ones this particular build run happened to rebuild."""
    with open(config.DATA_DIR / str(season) / "meta.json", encoding="utf-8") as f:
        meta = json.load(f)
    return {
        "season": season,
        "name": meta["name"],
        "completed_weeks": len(meta["completed_weeks"]),
        "season_over": meta["season_over"],
        "season_started": meta["season_started"],
    }


def _all_time_h2h(all_seasons: list[int], frozen: dict) -> list[dict]:
    """Every team pair's real all-time head-to-head record, aggregated
    across every season — regular season AND playoffs (a playoff meeting
    is still real history, no reason to exclude it). Keyed by team_id,
    which is stable across seasons for this league's real franchises.
    Shares `_season_facts()` (and its frozen-snapshot replay) with
    build_badges() — see frozen_history.py for why a season's raw ESPN
    cache being evicted must not silently drop its contribution here."""
    total: dict[tuple[int, int], dict[str, int]] = {}
    for season in all_seasons:
        _badges, _record_candidate, h2h = _season_facts(season, frozen)
        for p in h2h:
            key = (p["team_a"], p["team_b"])
            rec = total.setdefault(key, {"a_wins": 0, "b_wins": 0, "ties": 0})
            rec["a_wins"] += p["a_wins"]
            rec["b_wins"] += p["b_wins"]
            rec["ties"] += p["ties"]
    return [{"team_a": a, "team_b": b, **v} for (a, b), v in sorted(total.items())]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="rebuild from cache, no network")
    ap.add_argument("--season", type=int, help="build only this season")
    args = ap.parse_args()

    if ktc_history.ensure_fetched(offline=args.offline):
        print("Added days to the historical KTC value archive.")

    frozen_ledger = frozen_history.load()

    if not args.offline:
        import fetch
        import twc_feed
        if twc_feed.sync():
            print("New trades or picks from the TWC App.")
        league = fetch_current()

        # One-time backfill of past seasons (immutable, cached forever) —
        # skip any year already_built (real meta.json already on disk and
        # committed) AND already_frozen (its badges/h2h contribution is
        # also safely persisted in frozen_history.json, so its raw cache
        # is genuinely never needed again). Checking built alone used to
        # be enough, until 2026-09-02: built_seasons() protects the
        # per-season page files, but badges.json/h2h.json read straight
        # from ingest/.cache/ every run (see frozen_history.py) — a year
        # that's built but whose cache got evicted before it was ever
        # frozen would skip refetching here forever, permanently losing
        # that year's badges/h2h contribution with no way back. Gating on
        # frozen too means this only ever fetches a given year an extra
        # time ONCE (whichever run first freezes it) rather than
        # unconditionally every run — still avoids the 429-flooding
        # pattern that caused the original already_built guard.
        already_built = set(built_seasons())
        already_frozen = {int(y) for y in frozen_ledger}
        previous = league.previousSeasons if league else []
        for year in previous:
            # last season's standings also set this year's draft order, so that one always stays in the cache
            if year in already_built and year in already_frozen and year != config.SEASON - 1:
                continue
            try:
                if fetch.fetch_history_raw(year) is not None:
                    print(f"  fetched history {year}")
            except Exception as e:  # noqa: BLE001
                print(f"  history {year} unavailable: {e}", file=sys.stderr)

        # per-player box scores + transactions for the seasons ESPN's box-score
        # API still has full lineup/points data for, even though the box-score
        # web page stops displaying it — everything from 2024 on already comes
        # through fetch_season() above as the "current" season of its year.
        for year in range(FIRST_BOXSCORE_YEAR, config.SEASON):
            if year in already_built and year in already_frozen:
                continue
            try:
                n = fetch.fetch_history_boxscores(year)
                if n:
                    print(f"  fetched {n} box-score week(s) for {year}")
            except Exception as e:  # noqa: BLE001
                print(f"  box scores {year} unavailable: {e}", file=sys.stderr)
            try:
                n = fetch.fetch_history_transactions(year)
                if n:
                    print(f"  fetched {n} transaction week(s) for {year}")
            except Exception as e:  # noqa: BLE001
                print(f"  transactions {year} unavailable: {e}", file=sys.stderr)

    all_seasons = cached_seasons()
    seasons = [args.season] if args.season else all_seasons
    if not seasons:
        print("No cached seasons found — nothing to build.", file=sys.stderr)
        sys.exit(1)

    # badges/h2h need every season we have EITHER a live cache OR a frozen
    # snapshot for — cached_seasons() alone would silently drop a season
    # whose raw cache got evicted before ever being frozen (or, as tested
    # locally, evicted after — this union is what makes frozen replay in
    # _season_facts() actually reachable instead of the season just never
    # entering the loop at all). See frozen_history.py.
    badge_seasons = sorted(set(all_seasons) | {int(s) for s in frozen_ledger})

    import valuation
    print("Fetching dynasty valuation data..." if not args.offline else "Using cached dynasty valuation data...")
    dynasty_values, valuation_updated_at = valuation.values_by_name(offline=args.offline)
    if not dynasty_values:
        print("  no valuation data available — draft grades will be skipped", file=sys.stderr)

    # FantasyPros' consensus rank (ECR), not KTC's own redraft market — see
    # valuation.py's module docstring for why this switched 2026-08-28.
    print("Fetching redraft valuation data (FantasyPros ECR)..." if not args.offline else "Using cached redraft valuation data...")
    redraft_values, redraft_updated_at = valuation.fantasypros_redraft_values_by_name(offline=args.offline)
    if not redraft_values:
        print("  no redraft valuation data available — contend/rebuild spectrum will read 0 for the contending side", file=sys.stderr)

    # Same cheat-sheet scrape as redraft_values above (cached, no extra
    # request) — the raw FantasyPros rank, for the Players page's "FP
    # Rank" column, rather than that call's own rescaled 0-9999 value.
    redraft_ranks, _ = valuation.fantasypros_redraft_rank_by_name(offline=args.offline)

    # Same dynasty-rankings fetch as values_by_name() above (cached, no
    # extra request) — KTC lists future picks alongside players, so the
    # pick-value curve stays as live as the player values do instead of
    # only ever moving when someone hand-edits pick_values.json.
    pick_curves, pick_curves_updated_at = valuation.pick_curve_by_year(offline=args.offline)
    if not pick_curves:
        print("  no live pick-value curve available — falling back to the static pick_values.json curve", file=sys.stderr)

    # Same dynasty-rankings fetch again — KTC's playersArray carries `age`
    # right alongside value, so this is also free.
    player_ages, ages_updated_at = valuation.ages_by_name(offline=args.offline)
    if not player_ages:
        print("  no player age data available — player cards will show no age", file=sys.stderr)

    for season in seasons:
        if season != config.SEASON and not args.season and not _cache_covers(past := parse.load_league(season)):
            print(f"Keeping {season} as published (its raw data isn't all in the cache)")
            if dynasty_values and season_clock.has_all_weeks(season, past):
                build_draft(past, dynasty_values, valuation_updated_at, pick_curves)
            continue
        print(f"Building {season}...")
        build_season(season, dynasty_values, valuation_updated_at, redraft_values, pick_curves,
                    redraft_ranks=redraft_ranks, offline=args.offline)

    # cross-season aggregates always span every season on record, even when
    # --season restricted the per-season build loop above (e.g. the trade/
    # draft admin tools rebuild a single season on each submit) — otherwise
    # a one-season build would silently wipe every other season's badges
    build_badges(badge_seasons, frozen_ledger)

    print("Building roster ownership timeline...")
    ownership_data = ownership.build_ownership(all_seasons)
    _write(config.DATA_DIR / "ownership.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        **ownership_data,
    })

    print("Building player ages...")
    _write(config.DATA_DIR / "player_ages.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": ages_updated_at,
        "ages": parse.ages_by_pid(player_ages),
    })

    print("Building trade grades...")
    _write(config.DATA_DIR / "trades.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        **trade_grades.grade_trades(valuation_updated_at, ownership_data["stints"], pick_curves, dynasty_values),
    })

    print("Building pick futures board...")
    latest_league = parse.load_league(max(all_seasons))
    latest_teams = list(latest_league.teams)
    all_pick_ownership = metrics.pick_ownership(0)  # unfiltered: every ledger entry on file
    pick_board = pick_tracking.all_picks_board(
        config.SEASON, latest_teams, DRAFT_ROUNDS, all_pick_ownership,
        horizon_years=PICK_FUTURES_HORIZON_YEARS)

    # Live season's draft_slot_dist per original-owner team, if the live
    # season is still in progress — read back from sim.json's OWN just-
    # written output this same run (build_season() above already wrote it
    # for `config.SEASON`), the same "committed/just-written output is the
    # interchange, not a second return-value path" pattern this file
    # already uses for live_week_pregame_by_pid. Only actually usable for
    # picks whose governing draft-order season IS the live one (see
    # pick_tracking.resolve()'s own "a YEAR draft's order is normally set
    # by the PRIOR season's final standings" rule) — a 2028 pick during
    # the 2026 season has nothing to project from yet (2027 hasn't been
    # played), and correctly falls back to the flat round-average below.
    live_slot_dist_by_team: dict[int, dict] = {}
    try:
        live_league = parse.load_league(config.SEASON)
        if not live_league.season_over:
            live_sim_path = config.DATA_DIR / str(config.SEASON) / "sim.json"
            if live_sim_path.exists():
                with open(live_sim_path, encoding="utf-8") as f:
                    for row in json.load(f).get("teams", []):
                        if row.get("draft_slot_dist"):
                            live_slot_dist_by_team[row["team_id"]] = row["draft_slot_dist"]
    except FileNotFoundError:
        pass

    # Heuristic proxy inputs for the n+2 pricing pass below (future_strength.py)
    # — current roster strength and dynasty roster strength, via the SAME
    # two functions (spectrum.contending_values/dynasty_roster_values)
    # `contend_rebuild_spectrum` calls further down for the Contend/
    # Rebuild page, so an n+2 pick's discount is always consistent with
    # what that page already says about the team it belongs to, not a
    # second, independently-drifting read of "how strong is this team."
    roster_players_all = parse.current_roster_players(latest_league.season)
    contending_value = spectrum.contending_values(
        latest_teams, roster_players_all,
        parse.values_by_pid(latest_league.season, redraft_values), latest_league.starting_slots)
    dynasty_roster_value = spectrum.dynasty_roster_values(latest_teams, ownership_data["stints"], dynasty_values)

    # Each pick's real market value, computed once here rather than left
    # for every consumer to re-derive — the deployed site's LM Tools
    # (Trade Analyzer, Trade Partners) have no backend to call
    # `trade_analyzer_tool.py`'s equivalent `_pick_value()` at request
    # time, so it has to already be sitting in the static JSON they read.
    # Four tiers, most precise available wins (`value_basis` records
    # which): a RESOLVED or PROJECTED pick already has a real, exact known
    # slot (that season's final standings are in, even if the actual
    # rookie draft hasn't happened yet) — priced at exactly that slot, not
    # a round average. An UNRESOLVED pick governed by the live in-progress
    # season (n+1, e.g. 2027 while 2026 is live) is priced by its owner's
    # real range of plausible finishes (`draft_slot_dist`, from the SAME
    # Monte Carlo sim the playoff-odds bars already run — added
    # 2026-09-30, Tommy: "assess the value of any next year pick based on
    # the range of outcomes plausible for that team"). An UNRESOLVED pick
    # one year further out than that (n+2, e.g. 2028) can't be simulated
    # for real — the season that governs it hasn't started — so it's
    # priced by `future_strength.py`'s explicitly-labeled heuristic
    # instead (added the same day, same conversation: "we can approximate
    # the strength of a team for the following season based on some kind
    # of blend of their current roster strength, dynasty roster strength,
    # and pick capital for year n+1"), which needs n+1's own picks priced
    # FIRST (hence the two passes below). Anything else (further out than
    # n+2, or no sim/heuristic available) falls back to the flat round-
    # average, same as before. Left unrounded: a team's pick capital sums
    # many of these, and rounding each pick first (rather than the sum)
    # would drift the total off by a few points versus the Python
    # reference implementation, which only ever rounds once, at the end.
    team_count = len(latest_teams)
    n1_season = config.SEASON + 1  # e.g. 2027 — governed by the live season; real sim available
    n2_season = config.SEASON + 2  # e.g. 2028 — governed by n1_season, which hasn't happened yet

    def _price_exact_or_projected(p: dict) -> bool:
        pick_values = parse.pick_values_for_season(p["season"], pick_curves)
        row = pick_values.get(str(p["round"]))
        if p["status"] in ("resolved", "projected") and p["overall_pick"] is not None:
            slot_in_round = p["overall_pick"] - (p["round"] - 1) * team_count
            exact = metrics._pick_expected_value(pick_values, p["round"], slot_in_round)
            p["value"] = exact if exact is not None else (sum(row) / len(row) if row else 0.0)
            p["value_basis"] = "exact" if exact is not None else "round_average"
        elif p["status"] == "unresolved" and p["season"] == n1_season:
            dist = live_slot_dist_by_team.get(p["original_team_id"])
            projected = metrics.pick_value_from_slot_dist(pick_values, p["round"], dist)
            p["value"] = projected if projected is not None else (sum(row) / len(row) if row else 0.0)
            p["value_basis"] = "projected_distribution" if projected is not None else "round_average"
        elif p["status"] == "unresolved" and p["season"] == n2_season:
            return False  # priced in the second pass below
        else:
            p["value"] = sum(row) / len(row) if row else 0.0
            p["value_basis"] = "round_average"
        return True

    n2_picks = [p for p in pick_board if not _price_exact_or_projected(p)]

    n1_pick_capital: dict[int, float] = {tid: 0.0 for tid in latest_teams}
    for p in pick_board:
        if p["season"] == n1_season:
            n1_pick_capital[p["current_owner_id"]] = n1_pick_capital.get(p["current_owner_id"], 0.0) + p["value"]
    strength_rank = future_strength.projected_strength_rank(
        latest_teams, contending_value, dynasty_roster_value, n1_pick_capital)
    for p in n2_picks:
        pick_values = parse.pick_values_for_season(p["season"], pick_curves)
        row = pick_values.get(str(p["round"]))
        dist = future_strength.projected_slot_dist(p["original_team_id"], strength_rank)
        projected = metrics.pick_value_from_slot_dist(pick_values, p["round"], dist)
        p["value"] = projected if projected is not None else (sum(row) / len(row) if row else 0.0)
        p["value_basis"] = "n2_heuristic" if projected is not None else "round_average"

    _write(config.DATA_DIR / "pick_futures.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "board": pick_board,
    })

    # Per-player dynasty/redraft value + eligible slots, scoped to whoever's
    # actually rostered in the latest season — the one piece of data the
    # deployed site's LM Tools (Positional Strength, Buy-Low Targets, Trade
    # Analyzer, Trade Partners) genuinely couldn't derive from anything else
    # already shipped: roster.json carries the roster shape, but never a
    # player's market value. Everything else those tools need (rosters,
    # starting_slots, pick values above, this league's own weekly scoring
    # for the buy-low dip check) was already static; this was the one real
    # gap, so it's the one new file rather than four separate ones.
    print("Building player values...")
    latest_rosters = parse.current_roster_players_with_position(latest_league.season)
    dynasty_by_pid = parse.values_by_pid(latest_league.season, dynasty_values)
    redraft_by_pid = parse.values_by_pid(latest_league.season, redraft_values)
    player_values: dict[str, dict] = {}
    for roster in latest_rosters.values():
        for pid, eligible_slots, position in roster:
            if pid in player_values:
                continue
            player_values[str(pid)] = {
                "dynasty": round(dynasty_by_pid.get(pid, 0.0), 0),
                "redraft": round(redraft_by_pid.get(pid, 0.0), 0),
                "position": position,
                "eligible_slots": sorted({parse.SLOT_NAMES.get(s, str(s)) for s in eligible_slots}),
            }
    _write(config.DATA_DIR / "player_values.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "season": latest_league.season,
        "valuation_updated_at": valuation_updated_at,
        "redraft_valuation_updated_at": redraft_updated_at,
        "players": player_values,
    })

    print("Building contend/rebuild spectrum...")
    _write(config.DATA_DIR / "spectrum.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "redraft_valuation_updated_at": redraft_updated_at,
        "teams": spectrum.contend_rebuild_spectrum(
            latest_teams, ownership_data["stints"], pick_board, dynasty_values, redraft_values,
            parse.current_roster_players(latest_league.season), latest_league.starting_slots,
            latest_league.season),
    })

    print("Building all-time head-to-head...")
    _write(config.DATA_DIR / "h2h.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pairs": _all_time_h2h(badge_seasons, frozen_ledger),
    })

    # build_badges()/_all_time_h2h() above may have just frozen a newly-
    # done season into frozen_ledger in place (see frozen_history.py) —
    # persist once here rather than after each call, so a run that
    # freezes several seasons only writes the file once.
    frozen_history.save(frozen_ledger)

    # Always cover every cached season here, never just `seasons` (which is
    # only the current run's scope — a single season when --season was
    # passed, as every admin tool's rebuild subprocess does). A season this
    # run didn't touch still has a real meta.json on disk from whenever it
    # WAS last built, so read the summary back from there rather than
    # relying on this run's in-memory `summaries` — otherwise every
    # single-season admin rebuild (trade/draft/pick/draft-order submits)
    # silently collapsed this file down to just that one season, breaking
    # the season picker and every cross-season page (History, Draft, etc.)
    # that fans out over seasons.json's own list.
    #
    # Unioned with built_seasons() (see its docstring), not all_seasons
    # alone — otherwise a run whose ingest/.cache/ is thin (a cold/evicted
    # CI cache restore) silently shrinks this list down to whatever's
    # cache-fresh THIS run, even though every other season's real JSON is
    # still sitting on disk untouched and correct.
    seasons_for_index = sorted(set(all_seasons) | set(built_seasons()), reverse=True)
    all_summaries = [_season_summary(s) for s in seasons_for_index]
    _write(config.DATA_DIR / "seasons.json", {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "default_season": config.SEASON if any(s["season"] == config.SEASON for s in all_summaries)
        else max(s["season"] for s in all_summaries),
        "seasons": all_summaries,
    })
    print("Build complete.")


if __name__ == "__main__":
    main()
