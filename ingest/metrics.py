"""All derived stats: optimal lineups, coach ratings, all-play, luck,
weekly superlatives, power rankings.

Pure math over parsed cache data — no network. Award values are omitted
(not zeroed) when no qualifying candidate exists: a missing number should
look missing.
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

import config
from parse import IR_SLOT, LeagueData, PlayerWeek, TeamWeek, SLOT_NAMES
from tiebreak import division_pct, order_by_espn_rules

# Win probability from a score gap: normal-CDF(diff / WIN_PROB_SIGMA).
# Lives here (not simulate.py, which uses it for the "this week's win
# probability" pregame model) because mvp_race_by_week() below needs the
# exact same model for a retrospective use, and simulate.py already
# imports FROM metrics.py — defining it here and having simulate.py
# import it back avoids a circular import and, more importantly, keeps
# there being exactly one win-probability model in this codebase instead
# of two copies that could quietly drift apart. Sigma fit by hand against
# 8 real win-probability numbers pulled from ESPN's own app (e.g. a
# 12-point favorite -> ~63% WP, a 55-point favorite -> ~94% WP) — 35
# matches all 8 within about a percentage point.
WIN_PROB_SIGMA = 35.0


def normal_cdf(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


# ---------------------------------------------------------------------------
# Power ranking weights — the one place to tune the blend
# ---------------------------------------------------------------------------
POWER_WEIGHTS = {
    "all_play": 0.40,   # all-play win %
    "points_for": 0.30, # normalized PF
    "trend": 0.20,      # last-3-weeks scoring
    "roster": 0.10,     # starters' season averages
}

WAIVER_HERO_WINDOW_MS = 14 * 24 * 3600 * 1000

# Trophy-case point values — tune here. Negative awards cost points, which is
# the entire fun of the Superlative Champion race.
AWARD_META = {
    "highest_score":     {"label": "Highest Score",     "points": 3,
                          "description": "Most points scored by any team this week.",
                          "tone": "gold"},
    "best_coach":        {"label": "Best Coach",        "points": 3,
                          "description": "Highest share of the best possible lineup's points actually started.",
                          "tone": "gold"},
    "blowout":           {"label": "The Blowout",       "points": 2,
                          "description": "Largest margin of victory in a single matchup this week.",
                          "tone": "positive"},
    "projection_buster": {"label": "Projection Buster", "points": 2,
                          "description": "Biggest single-player overperformance vs. their projection.",
                          "tone": "positive"},
    "waiver_hero":       {"label": "Waiver Hero",       "points": 2,
                          "description": "Best-scoring starter picked up off waivers or free agency in the last two weeks.",
                          "tone": "positive"},
    "mvp":               {"label": "Week MVP",          "points": 2,
                          "description": "Highest single-player win-probability-added performance this week.",
                          "tone": "positive"},
    "surprise":          {"label": "Surprise Player",   "points": 2,
                          "description": "Biggest win-probability value from a player who wasn't projected to provide much — weighted toward low pregame projections, so a projected star's big week (expected) counts far less than the same-size beat from someone nobody expected to matter.",
                          "tone": "positive"},
    "nail_biter":        {"label": "Nail-biter",        "points": 1,
                          "description": "Smallest margin of victory in a single matchup this week.",
                          "tone": "positive"},
    "luckiest":          {"label": "Luckiest Win",      "points": 1,
                          "description": "Won this week despite scoring below the week's median.",
                          "tone": "neutral"},
    "unluckiest":        {"label": "Hard-luck Loser",   "points": 0,
                          "description": "Lost this week despite scoring above the week's median.",
                          "tone": "neutral"},
    "bust":              {"label": "The Bust",          "points": -1,
                          "description": "Biggest single-player underperformance vs. their projection (min. 10 projected points).",
                          "tone": "negative"},
    "lvp":               {"label": "Week LVP",          "points": -1,
                          "description": "Lowest single-player win-probability-added performance this week.",
                          "tone": "negative"},
    "worst_benching":    {"label": "Worst Benching",    "points": -2,
                          "description": "Largest-scoring benched player who outscored a starter eligible for their slot.",
                          "tone": "negative"},
    "lowest_score":      {"label": "Lowest Score",      "points": -2,
                          "description": "Fewest points scored by any team this week.",
                          "tone": "negative"},
}

_FORBIDDEN = -1e9


# ---------------------------------------------------------------------------
# 4.1 Optimal lineup — maximum-weight bipartite matching (players x slots)
# ---------------------------------------------------------------------------
def optimal_lineup(candidates: list[PlayerWeek], starting_slots: list[int]) -> tuple[float, list[tuple[int, PlayerWeek | None]]]:
    """Max-points valid lineup for one team-week.

    candidates: every rosterable player that week EXCEPT those slotted on IR
    (an IR player could not legally have started without a roster move).
    Bench players are candidates; bye/unplayed players score 0 but remain
    eligible. Eligibility comes from ESPN's eligibleSlots, not position.

    Returns (optimal_points, [(slot_id, player_or_None), ...]). A slot is
    returned with None (contributing 0) only when there genuinely aren't
    enough rostered candidates to fill every slot — never as a stand-in for
    "everyone eligible underperformed." A manager can't actually leave a
    required slot empty; if every real option for it was bad, the true
    optimal is still the least-bad real one, not a fictitious zero. This
    matters most for seasons with no visible bench (e.g. 2017's archive,
    candidates == that week's starters) — there, allowing unlimited empty
    slots let the model "bench" a real negative scorer with nowhere to
    actually put anyone else, inflating both optimal_points and coach_rating.
    """
    n, m = len(candidates), len(starting_slots)
    if m == 0:
        return 0.0, []

    # Only as many dummy (cost-0, empty-slot) rows as the real shortfall —
    # zero whenever there are already at least as many candidates as slots.
    dummy_count = max(0, m - n)
    cost = np.full((n + dummy_count, m), _FORBIDDEN)
    cost[n:, :] = 0.0
    for i, p in enumerate(candidates):
        for j, slot in enumerate(starting_slots):
            if slot in p.eligible_slots:
                cost[i, j] = p.actual

    row_ind, col_ind = linear_sum_assignment(cost, maximize=True)
    total = 0.0
    assignment: list[tuple[int, PlayerWeek | None]] = []
    for r, c in zip(row_ind, col_ind):
        slot = starting_slots[c]
        if r < n and cost[r, c] > _FORBIDDEN / 2:
            total += candidates[r].actual
            assignment.append((slot, candidates[r]))
        else:
            assignment.append((slot, None))
    return round(total, 2), assignment


# ---------------------------------------------------------------------------
# 4.1b Static market-value lineup — same matching, priced on a KTC value
# instead of a week's actual score. Shared by the playoff-odds roster-
# strength shift and the contend/rebuild spectrum's "contending value" so
# both reflect one real-world-calibrated notion of team strength.
# ---------------------------------------------------------------------------
DST_SLOT = 16
K_SLOT = 17
# D/ST and K redraft/dynasty market prices are noise, not signal, for
# roster-strength purposes — excluded entirely rather than counted.
VALUATION_EXCLUDED_SLOTS = {DST_SLOT, K_SLOT}
# FantasyPros' own power rankings score starters only, no bench — but
# real bench depth has real (smaller) value as injury/breakout insurance,
# so it's included as a minority share rather than zero or full weight.
BENCH_WEIGHT = 0.10


def best_lineup(players: list[tuple[int, frozenset[int], float]],
                 starting_slots: list[int]) -> tuple[float, set[int], dict[int, int]]:
    """Max-weight legal starting lineup — generic version of the matching
    `optimal_lineup`/`redraft_lineup_value` each run, parameterized directly
    on (player_id, eligible_slots, value) tuples so a caller can feed
    whatever notion of "value" it needs (actual points, projected points,
    a real/projected blend, market price) without this function caring
    which. Returns (total_value, assigned player_ids, {player_id: slot_id})
    — the assigned set is what `optimal_week_projection` needs to separate
    "already played" from "still projected" within the SAME optimal
    lineup, and the per-player slot is what lets a caller show a real
    lineup (who started at QB, who was the FLEX) instead of just a total."""
    n, m = len(players), len(starting_slots)
    if m == 0 or n == 0:
        return 0.0, set(), {}
    cost = np.full((n + m, m), _FORBIDDEN)
    cost[n:, :] = 0.0
    for i, (pid, eligible, value) in enumerate(players):
        for j, slot in enumerate(starting_slots):
            if slot in eligible:
                cost[i, j] = value
    row_ind, col_ind = linear_sum_assignment(cost, maximize=True)
    total = 0.0
    assigned: set[int] = set()
    slot_by_player: dict[int, int] = {}
    for r, c in zip(row_ind, col_ind):
        if r < n and cost[r, c] > _FORBIDDEN / 2:
            total += cost[r, c]
            pid = players[r][0]
            assigned.add(pid)
            slot_by_player[pid] = c  # slot INDEX into starting_slots, not the raw slot id — lets a caller sort a lineup back into the league's real slot order
    return total, assigned, slot_by_player


def redraft_lineup_value(players: list[tuple[int, frozenset[int]]], values_by_pid: dict[int, float],
                          starting_slots: list[int], bench_weight: float = BENCH_WEIGHT) -> float:
    """One roster-strength number: best-possible starting lineup value
    (the dominant signal, via the same max-weight bipartite matching
    `optimal_lineup` uses for a real played week) plus a smaller credit
    for the rest of the roster's value (`bench_weight`, default 10%) —
    real bench depth has some insurance value, just not equal to a
    starter's. D/ST and K are excluded entirely from both the starting-
    slot count and the candidate pool (`VALUATION_EXCLUDED_SLOTS`)."""
    slots = [s for s in starting_slots if s not in VALUATION_EXCLUDED_SLOTS]
    candidates = [(pid, elig) for pid, elig in players if not (elig & VALUATION_EXCLUDED_SLOTS)]
    n, m = len(candidates), len(slots)
    if m == 0 or n == 0:
        return 0.0

    cost = np.full((n + m, m), _FORBIDDEN)
    cost[n:, :] = 0.0
    for i, (pid, eligible) in enumerate(candidates):
        v = values_by_pid.get(pid, 0.0)
        for j, slot in enumerate(slots):
            if slot in eligible:
                cost[i, j] = v

    row_ind, col_ind = linear_sum_assignment(cost, maximize=True)
    assigned: set[int] = set()
    starting_value = 0.0
    for r, c in zip(row_ind, col_ind):
        if r < n and cost[r, c] > _FORBIDDEN / 2:
            starting_value += cost[r, c]
            assigned.add(candidates[r][0])
    bench_value = sum(values_by_pid.get(pid, 0.0) for pid, _ in candidates if pid not in assigned)
    return starting_value + bench_weight * bench_value


# Converts redraft_lineup_value()'s raw dollar figure into a plain "1-100
# power score" — same "fixed thresholds pegged to today's valuation scale,
# not a league-relative percentile" philosophy spectrum.py's contend/rebuild
# labels already use (see that module's docstring), for the same reason:
# a league-relative min-max would force a full 1-100 spread onto whatever
# 10 teams happen to exist this season even in a genuinely tight field,
# which reads as far more decisive than reality. FLOOR/CEILING sit outside
# the real observed range (46.7k-64.7k as of 2026-09-02) on purpose, so an
# average team lands near the middle of the scale instead of the extremes
# clumping toward 1/100, and there's headroom if a future roster is ever
# genuinely gutted or historically stacked. Anchored loosely against
# spectrum.py's own CONTEND_FLOOR/CONTEND_CEILING (53k/60k), which land at
# ~46/~63 on this scale — a materially-below-average vs. clearly-above-
# average roster, which matches the intent of those labels.
POWER_SCORE_FLOOR_VALUE = 35_000    # maps to 1
POWER_SCORE_CEILING_VALUE = 75_000  # maps to 100


def power_score_1_100(contending_value: float) -> float:
    span = POWER_SCORE_CEILING_VALUE - POWER_SCORE_FLOOR_VALUE
    raw = (contending_value - POWER_SCORE_FLOOR_VALUE) / span * 99 + 1
    return round(max(1.0, min(100.0, raw)), 1)


# ---------------------------------------------------------------------------
# 4.1c Real (not simulated) division race — current standing under this
# league's actual top-3-per-division, no-wildcards playoff format.
# ---------------------------------------------------------------------------
def current_records(league: LeagueData):
    """Wins/losses (ties=0.5 each), PF, and the H2H win table from decided
    regular-season games — shared by the Monte Carlo sim's per-draw seeding
    (`simulate.py`) and the real, current `division_race` below."""
    wins: dict[int, float] = defaultdict(float)
    losses: dict[int, float] = defaultdict(float)
    pf: dict[int, float] = defaultdict(float)
    h2h: dict[tuple[int, int], float] = defaultdict(float)
    for e in league.full_schedule:
        if (e.winner == "UNDECIDED" or e.away_id is None
                or e.matchup_period > league.reg_season_weeks):
            continue
        pf[e.home_id] += e.home_score
        pf[e.away_id] += e.away_score
        if e.winner == "HOME":
            wins[e.home_id] += 1
            losses[e.away_id] += 1
            h2h[(e.home_id, e.away_id)] += 1
        elif e.winner == "AWAY":
            wins[e.away_id] += 1
            losses[e.home_id] += 1
            h2h[(e.away_id, e.home_id)] += 1
        elif e.winner == "TIE":
            wins[e.home_id] += 0.5
            wins[e.away_id] += 0.5
            losses[e.home_id] += 0.5
            losses[e.away_id] += 0.5
            h2h[(e.home_id, e.away_id)] += 0.5
            h2h[(e.away_id, e.home_id)] += 0.5
    return wins, losses, pf, h2h


def current_tiebreak_extras(league: LeagueData):
    """Points against and intradivisional wins/games from decided regular-season
    games — the inputs to tiebreak steps 3-4 that current_records() doesn't carry.
    Returns (pa, div_w, div_g); tiebreak.division_pct() turns the last two into a win pct."""
    pa: dict[int, float] = defaultdict(float)
    div_w: dict[int, float] = defaultdict(float)
    div_g: dict[int, int] = defaultdict(int)
    for e in league.full_schedule:
        if (e.winner == "UNDECIDED" or e.away_id is None
                or e.matchup_period > league.reg_season_weeks):
            continue
        pa[e.home_id] += e.away_score
        pa[e.away_id] += e.home_score
        if league.teams[e.home_id].division_id == league.teams[e.away_id].division_id:
            div_g[e.home_id] += 1
            div_g[e.away_id] += 1
            if e.winner == "HOME":
                div_w[e.home_id] += 1
            elif e.winner == "AWAY":
                div_w[e.away_id] += 1
            else:
                div_w[e.home_id] += 0.5
                div_w[e.away_id] += 0.5
    return pa, div_w, div_g


def _tiebreak_order(group: list[int], wins, losses, pf, h2h, pa=None, div_pct=None) -> list[int]:
    """ESPN's documented tiebreak (see tiebreak.py): wins -> head-to-head
    (only if every tied team played each other equally often) -> PF ->
    intradivisional record -> PA -> coin flip (here: lowest team id, for
    a stable display). Shared by division_race() (per division) and
    standings_by_week() (whole-league, for its as-of-week Rank column)."""
    return order_by_espn_rules(group, wins, h2h, pf, pa, div_pct)


def _rank_with_cutoff(group: list[int], wins, losses, pf, h2h, cutoff: int, pa=None, div_pct=None) -> dict[int, dict]:
    """Rank one group (a division, in every real caller so far) by
    _tiebreak_order, with games_back/cushion relative to the cutoff-th
    spot (e.g. cutoff=3 for "top 3 make the playoffs"). Returns
    {team_id: {rank, games_back, cushion}}."""
    ranked = _tiebreak_order(group, wins, losses, pf, h2h, pa, div_pct)
    real_cutoff = min(cutoff, len(ranked))
    first_out_wins = wins[ranked[real_cutoff]] if len(ranked) > real_cutoff else None
    first_out_losses = losses[ranked[real_cutoff]] if len(ranked) > real_cutoff else None
    cut_wins = wins[ranked[real_cutoff - 1]] if real_cutoff >= 1 else 0.0
    cut_losses = losses[ranked[real_cutoff - 1]] if real_cutoff >= 1 else 0.0
    result: dict[int, dict] = {}
    for i, tid in enumerate(ranked):
        rank = i + 1
        if rank <= real_cutoff:
            cushion = (
                round(((wins[tid] - first_out_wins) + (first_out_losses - losses[tid])) / 2, 1)
                if first_out_wins is not None else None
            )
            result[tid] = {"rank": rank, "games_back": 0.0, "cushion": cushion}
        else:
            gb = round(((cut_wins - wins[tid]) + (losses[tid] - cut_losses)) / 2, 1)
            result[tid] = {"rank": rank, "games_back": gb, "cushion": None}
    return result


def division_race(league: LeagueData) -> dict[int, dict]:
    """Real, CURRENT (not simulated) division standing under this league's
    actual playoff format — top 3 per division make the playoffs, no
    wildcards (see `simulate.py`'s module docstring for how that was
    confirmed against real bracket data). Same tiebreak the Monte Carlo sim
    uses per draw (ESPN's documented order, see tiebreak.py),
    but with a deterministic team_id fallback instead of a random coin flip
    — this is one real number for display, not one draw among 10,000.

    Returns {team_id: {division_rank (1-based within division), games_back
    (0.0 for a current playoff spot; real GB from the division's 3rd-place
    cutline otherwise), cushion (games ahead of the first team out — only
    set for a playoff-spot team, else None)}}."""
    wins, losses, pf, h2h = current_records(league)
    pa, div_w, div_g = current_tiebreak_extras(league)
    div_pct = division_pct(div_w, div_g)

    by_division: dict[int, list[int]] = defaultdict(list)
    for tid, team in league.teams.items():
        by_division[team.division_id].append(tid)

    result: dict[int, dict] = {}
    for group in by_division.values():
        for tid, d in _rank_with_cutoff(group, wins, losses, pf, h2h, cutoff=3, pa=pa, div_pct=div_pct).items():
            result[tid] = {"division_rank": d["rank"], "games_back": d["games_back"], "cushion": d["cushion"]}
    return result


def standings_by_week(league: LeagueData) -> dict[int, dict[int, dict]]:
    """As-of-week standings snapshots for every completed regular-season
    week — the "what did the standings look like after week N" picker.
    Returns {week: {team_id: {...raw fields...}}}; build.py formats each
    team's dict into the same row shape standings.json uses (record
    strings etc.), same division of labor every other metrics.py
    function here already follows.

    Computed purely from `league.full_schedule` capped at each week, so
    it works for every season with real schedule data — every season on
    file, 2012 on, since that's the one thing every backfill tier has
    (even 2012-2016, which have no box scores at all). Where a season
    genuinely can't support a number (optimal_points/coach_rating/
    bench_points_lost need real box scores; those are None for weeks a
    season has no box-score cache for — reuses compute_all_play()'s and
    compute_coach()'s own per-week breakdowns rather than recomputing
    optimal lineups per snapshot, summing each through week N), the
    field comes back None and the frontend renders it the same "—" it
    already does for every other not-yet-meaningful stat.

    No playoff-adjusted standing_rank here — every snapshot is a
    regular-season week, so the bracket doesn't exist yet at any of
    them. `standing_rank` is the same real tiebreak division_race() uses
    (ESPN's documented order, see tiebreak.py), applied league-wide instead of per
    division — exactly what `seed` approximates before the playoffs
    start anyway."""
    weekly_scores = _weekly_scores(league)
    if not weekly_scores:
        return {}
    all_play = compute_all_play(league)
    coach = compute_coach(league)
    weeks_sorted = sorted(w for w in weekly_scores if w <= league.reg_season_weeks)
    all_team_ids = list(league.teams)

    snapshots: dict[int, dict[int, dict]] = {}
    for w in weeks_sorted:
        # wins/losses fold in 0.5 per tie — the same convention
        # current_records()/division_race() use, needed for the tiebreak
        # helpers below. wins_real/losses_real/ties_ct are the true
        # integer counts a record string and win_pct actually want (a tie
        # is neither a win nor a loss, tracked on its own) — conflating
        # the two here once produced a real "5.0-2.0"-style record bug
        # before this split existed.
        wins: dict[int, float] = defaultdict(float)
        losses: dict[int, float] = defaultdict(float)
        wins_real: dict[int, int] = defaultdict(int)
        losses_real: dict[int, int] = defaultdict(int)
        ties_ct: dict[int, int] = defaultdict(int)
        pf: dict[int, float] = defaultdict(float)
        pa: dict[int, float] = defaultdict(float)
        div_w: dict[int, float] = defaultdict(float)
        div_g: dict[int, int] = defaultdict(int)
        h2h: dict[tuple[int, int], float] = defaultdict(float)
        results_by_team: dict[int, list[str]] = defaultdict(list)
        for e in league.full_schedule:
            if (e.is_playoff or e.winner == "UNDECIDED" or e.away_id is None
                    or e.matchup_period > w):
                continue
            pf[e.home_id] += e.home_score
            pf[e.away_id] += e.away_score
            pa[e.home_id] += e.away_score
            pa[e.away_id] += e.home_score
            if league.teams[e.home_id].division_id == league.teams[e.away_id].division_id:
                div_g[e.home_id] += 1
                div_g[e.away_id] += 1
                if e.winner == "HOME":
                    div_w[e.home_id] += 1
                elif e.winner == "AWAY":
                    div_w[e.away_id] += 1
                else:
                    div_w[e.home_id] += 0.5
                    div_w[e.away_id] += 0.5
            if e.winner == "HOME":
                wins[e.home_id] += 1
                losses[e.away_id] += 1
                wins_real[e.home_id] += 1
                losses_real[e.away_id] += 1
                h2h[(e.home_id, e.away_id)] += 1
                results_by_team[e.home_id].append("W")
                results_by_team[e.away_id].append("L")
            elif e.winner == "AWAY":
                wins[e.away_id] += 1
                losses[e.home_id] += 1
                wins_real[e.away_id] += 1
                losses_real[e.home_id] += 1
                h2h[(e.away_id, e.home_id)] += 1
                results_by_team[e.away_id].append("W")
                results_by_team[e.home_id].append("L")
            else:  # TIE
                wins[e.home_id] += 0.5
                wins[e.away_id] += 0.5
                losses[e.home_id] += 0.5
                losses[e.away_id] += 0.5
                ties_ct[e.home_id] += 1
                ties_ct[e.away_id] += 1
                h2h[(e.home_id, e.away_id)] += 0.5
                h2h[(e.away_id, e.home_id)] += 0.5
                results_by_team[e.home_id].append("T")
                results_by_team[e.away_id].append("T")

        by_division: dict[int, list[int]] = defaultdict(list)
        for tid, team in league.teams.items():
            by_division[team.division_id].append(tid)
        div_pct = division_pct(div_w, div_g)
        division_ranked: dict[int, dict] = {}
        for group in by_division.values():
            for tid, d in _rank_with_cutoff(group, wins, losses, pf, h2h, cutoff=3, pa=pa, div_pct=div_pct).items():
                division_ranked[tid] = d
        league_order = _tiebreak_order(all_team_ids, wins, losses, pf, h2h, pa, div_pct)

        rows: dict[int, dict] = {}
        for tid in all_team_ids:
            streak = ""
            seq = results_by_team.get(tid, [])
            if seq:
                last = seq[-1]
                n = 0
                for r in reversed(seq):
                    if r != last:
                        break
                    n += 1
                streak = f"{last}{n}"

            ap_weeks = {wk: d for wk, d in all_play[tid]["weeks"].items() if wk <= w}
            ap_wins = sum(d["wins"] for d in ap_weeks.values())
            ap_losses = sum(d["losses"] for d in ap_weeks.values())
            ap_ties = sum(d["ties"] for d in ap_weeks.values())
            ap_games = ap_wins + ap_losses + ap_ties
            expected = sum(d["expected_wins"] for d in ap_weeks.values())
            actual_wins = sum(
                1.0 if d["result"] == "W" else 0.5 if d["result"] == "T" else 0.0
                for d in ap_weeks.values()
            )

            coach_weeks = {wk: d for wk, d in coach[tid]["weeks"].items() if wk <= w}
            known = [d for d in coach_weeks.values() if d["optimal"] is not None]
            if known:
                known_actual = round(sum(d["actual"] for d in known), 2)
                total_optimal = round(sum(d["optimal"] for d in known), 2)
                coach_rating = round(known_actual / total_optimal, 4) if total_optimal else None
                bench_lost = round(sum(d["bench_lost"] for d in known), 2)
            else:
                total_optimal = coach_rating = bench_lost = None
            lineup_points = round(sum(d["actual"] for d in coach_weeks.values()), 2) if coach_weeks else None

            scores_so_far = [
                weekly_scores[wk][0][tid] for wk in weeks_sorted
                if wk <= w and tid in weekly_scores[wk][0]
            ]
            consistency = round(statistics.stdev(scores_so_far), 2) if len(scores_so_far) > 1 else None

            div = division_ranked.get(tid, {})
            rows[tid] = {
                "standing_rank": league_order.index(tid) + 1,
                "wins": wins_real.get(tid, 0), "losses": losses_real.get(tid, 0), "ties": ties_ct.get(tid, 0),
                "points_for": round(pf.get(tid, 0.0), 2), "points_against": round(pa.get(tid, 0.0), 2),
                "division_rank": div.get("rank"), "games_back": div.get("games_back"), "cushion": div.get("cushion"),
                "streak": streak,
                "all_play_wins": int(ap_wins), "all_play_losses": int(ap_losses), "all_play_ties": int(ap_ties),
                "all_play_pct": round((ap_wins + 0.5 * ap_ties) / ap_games, 4) if ap_games else None,
                "expected_wins": round(expected, 2) if ap_games else None,
                "luck": round(actual_wins - round(expected, 2), 2) if ap_games else None,
                "lineup_points": lineup_points,
                "optimal_points": total_optimal,
                "coach_rating": coach_rating,
                "bench_points_lost": bench_lost,
                "consistency": consistency,
            }
        snapshots[w] = rows
    return snapshots


def compute_playoff_standing(league: LeagueData) -> dict[int, int]:
    """Real, progressive actual-finish rank for every team that has ever
    appeared in a `WINNERS_BRACKET` game this season — 1 = champion, 2 =
    runner-up, then each round's eliminated teams tied for the next block
    of ranks, broken by regular-season PF (bigger first), most-recently-
    eliminated round ranked above earlier rounds. Deliberately NOT
    ESPN's own `rankCalculatedFinal`: that field reorders non-playoff
    teams by their consolation-ladder ("toilet bowl") results, which
    isn't what "actual finish" means here — a team that missed the real
    playoffs keeps its regular-season standing regardless of how its
    consolation games went, so this function only ever returns entries
    for teams that made the real bracket, never touching anyone else.

    Progressive, not all-or-nothing: called at any point in the playoffs,
    not just once the season is over. A team eliminated in an earlier
    round already has its final rank locked in (that round is fully
    decided), while every team still alive — including one lone
    undefeated team, until it's actually won the last round played —
    shares the current best remaining rank tier, ordered by seed only as
    a stable, non-final display order. Returns {} before the playoffs
    start (no `WINNERS_BRACKET` games exist yet in the schedule at all),
    so callers can fall back to seed-only ordering unchanged in that
    case — this only ever narrows in on the real ordering as rounds
    actually get decided, never guesses ahead of the results."""
    bracket = [e for e in league.full_schedule if e.playoff_tier == "WINNERS_BRACKET"]
    if not bracket:
        return {}
    participants = {e.home_id for e in bracket} | {e.away_id for e in bracket if e.away_id is not None}
    decided = [e for e in bracket if e.winner in ("HOME", "AWAY") and e.away_id is not None]
    rounds = sorted({e.matchup_period for e in decided})

    _, _, pf, _ = current_records(league)
    eliminated_round: dict[int, int] = {}
    alive = set(participants)
    for w in rounds:
        for e in decided:
            if e.matchup_period != w:
                continue
            loser = e.away_id if e.winner == "HOME" else e.home_id
            if loser in alive:
                eliminated_round[loser] = w
                alive.discard(loser)

    max_round = rounds[-1] if rounds else None
    champion = next(iter(alive)) if len(alive) == 1 and max_round is not None else None

    tiers: list[list[int]] = []
    still_alive = sorted(alive - ({champion} if champion else set()),
                          key=lambda t: league.teams[t].playoff_seed or 99)
    if not champion and still_alive:
        tiers.append(still_alive)  # bracket still in progress — best remaining tier, order not final
    if champion:
        tiers.append([champion])

    for w in sorted(set(eliminated_round.values()), reverse=True):
        group = [t for t, r in eliminated_round.items() if r == w]
        group.sort(key=lambda t: pf.get(t, 0.0), reverse=True)
        tiers.append(group)

    rank_map: dict[int, int] = {}
    rank = 1
    for tier in tiers:
        for tid in tier:
            rank_map[tid] = rank
            rank += 1
    return rank_map


def team_week_coach(tw: TeamWeek, starting_slots: list[int]) -> dict:
    """Coach quality is judged on lineup production only — the home-field
    bonus and commissioner adjustments in the official total aren't coaching."""
    actual = tw.lineup_points
    if not tw.bench():
        # No visible bench this week (2017's archive only ever returns
        # starters) — there's no real alternative lineup to compare against,
        # so optimal==actual isn't "the coach was perfect," it's "we can't
        # tell." Report it as genuinely unknown rather than a fake 100%.
        return {
            "actual": actual,
            "official_total": tw.total,
            "optimal": None,
            "rating": None,
            "bench_lost": None,
            "optimal_assignment": [],
        }
    candidates = [p for p in tw.lineup if p.slot_id != IR_SLOT]
    optimal, assignment = optimal_lineup(candidates, starting_slots)
    rating = round(actual / optimal, 4) if optimal > 0 else None
    return {
        "actual": actual,
        "official_total": tw.total,
        "optimal": optimal,
        "rating": rating,
        "bench_lost": round(max(optimal - actual, 0.0), 2),
        "optimal_assignment": [
            {"slot": SLOT_NAMES.get(s, str(s)), "player_id": p.player_id if p else None,
             "player": p.name if p else None, "points": p.actual if p else None}
            for s, p in assignment
        ],
    }


def compute_coach(league: LeagueData) -> dict[int, dict]:
    """Per-team: weekly coach data + season aggregates."""
    out: dict[int, dict] = {t: {"weeks": {}, "season": {}} for t in league.teams}
    for week in league.completed_weeks():
        for m in league.weeks[week]:
            for tw in (m.home, m.away):
                if tw is None:
                    continue
                out[tw.team_id]["weeks"][week] = team_week_coach(tw, league.starting_slots)
    for team_id, data in out.items():
        weeks = data["weeks"]
        if not weeks:
            continue
        total_actual = round(sum(w["actual"] for w in weeks.values()), 2)
        # Only weeks with a real optimal/bench comparison count toward the
        # season rating — mixing in a bench-blind week's actual against
        # nothing would understate/inflate the ratio for no real reason.
        known = [w for w in weeks.values() if w["optimal"] is not None]
        if known:
            known_actual = round(sum(w["actual"] for w in known), 2)
            total_optimal = round(sum(w["optimal"] for w in known), 2)
            rating = round(known_actual / total_optimal, 4) if total_optimal else None
            bench_lost = round(sum(w["bench_lost"] for w in known), 2)
        else:
            total_optimal = None
            rating = None
            bench_lost = None
        data["season"] = {
            "actual": total_actual,
            "optimal": total_optimal,
            "rating": rating,
            "bench_lost": bench_lost,
        }
    return out


# ---------------------------------------------------------------------------
# 4.3 All-play & luck
# ---------------------------------------------------------------------------
def _weekly_scores(league: LeagueData) -> dict[int, tuple[dict[int, float], dict[int, str]]]:
    """(scores, results) per regular-season week. Prefers box-score data;
    falls back to the schedule scores for seasons without box-score caches
    (pre-2025 history), where matchup totals are all ESPN still serves."""
    weeks: dict[int, tuple[dict[int, float], dict[int, str]]] = {}
    if league.weeks:
        for week in league.regular_weeks():
            scores: dict[int, float] = {}
            results: dict[int, str] = {}
            for m in league.weeks[week]:
                scores[m.home.team_id] = m.home.total
                if m.away is not None:
                    scores[m.away.team_id] = m.away.total
                    if m.winner == "HOME":
                        results[m.home.team_id], results[m.away.team_id] = "W", "L"
                    elif m.winner == "AWAY":
                        results[m.home.team_id], results[m.away.team_id] = "L", "W"
                    elif m.winner == "TIE":
                        results[m.home.team_id] = results[m.away.team_id] = "T"
            weeks[week] = (scores, results)
        return weeks

    for s in league.full_schedule:
        if (s.winner == "UNDECIDED" or s.is_playoff or s.away_id is None
                or s.matchup_period > league.reg_season_weeks):
            continue
        if s.home_score == 0 and s.away_score == 0:
            continue  # decided matchup with no score data — treat as missing
        scores, results = weeks.setdefault(s.matchup_period, ({}, {}))
        scores[s.home_id], scores[s.away_id] = s.home_score, s.away_score
        if s.winner == "HOME":
            results[s.home_id], results[s.away_id] = "W", "L"
        elif s.winner == "AWAY":
            results[s.home_id], results[s.away_id] = "L", "W"
        elif s.winner == "TIE":
            results[s.home_id] = results[s.away_id] = "T"
    return weeks


def compute_all_play(league: LeagueData) -> dict[int, dict]:
    """Regular-season all-play records, expected wins, and luck index."""
    out = {t: {"weeks": {}, "wins": 0, "losses": 0, "ties": 0,
               "actual_wins": 0.0, "expected_wins": 0.0} for t in league.teams}

    for week, (scores, results) in sorted(_weekly_scores(league).items()):
        n = len(scores)
        if n < 2:
            continue
        for tid, s in scores.items():
            wins = sum(1 for o, os_ in scores.items() if o != tid and s > os_)
            ties = sum(1 for o, os_ in scores.items() if o != tid and s == os_)
            losses = n - 1 - wins - ties
            expected = (wins + 0.5 * ties) / (n - 1)
            out[tid]["weeks"][week] = {"wins": wins, "losses": losses, "ties": ties,
                                       "expected_wins": round(expected, 4),
                                       "result": results.get(tid)}
            out[tid]["wins"] += wins
            out[tid]["losses"] += losses
            out[tid]["ties"] += ties
            out[tid]["expected_wins"] += expected
            r = results.get(tid)
            if r == "W":
                out[tid]["actual_wins"] += 1
            elif r == "T":
                out[tid]["actual_wins"] += 0.5

    for tid, d in out.items():
        games = d["wins"] + d["losses"] + d["ties"]
        d["pct"] = round((d["wins"] + 0.5 * d["ties"]) / games, 4) if games else None
        d["expected_wins"] = round(d["expected_wins"], 2)
        d["luck"] = round(d["actual_wins"] - d["expected_wins"], 2) if games else None
    return out


# ---------------------------------------------------------------------------
# 4.2 Weekly superlatives
# ---------------------------------------------------------------------------
@dataclass
class Award:
    week: int
    award_key: str
    team_id: int
    value: float
    detail: str
    # Only set for the player-specific award types (projection_buster, bust,
    # worst_benching, waiver_hero) — team-level awards (highest_score,
    # best_coach, blowout, nail_biter, luckiest, unluckiest, lowest_score)
    # leave these None, nothing to name.
    player_id: int | None = None
    player_name: str | None = None


def _fmt(x: float) -> str:
    return f"{x:.1f}" if x == round(x, 1) else f"{x:.2f}"


def compute_superlatives(league: LeagueData, coach: dict[int, dict]) -> list[Award]:
    awards: list[Award] = []
    tname = {tid: t.name for tid, t in league.teams.items()}
    # Real per-player-week win-probability-added (playoffs included,
    # K/D-ST already excluded) — same shared computation mvp_race.json,
    # ownership.json's points_wpa, and the Players page's WPA report all
    # already use. Computed once here (it walks the whole season itself)
    # rather than per-week below.
    wpa_by_week = weekly_wpa(league)

    for week in league.completed_weeks():
        matchups = league.weeks[week]
        # playoff weeks: only teams still alive are really playing — consolation
        # games don't earn (or suffer) awards
        if any(m.is_playoff for m in matchups):
            matchups = [m for m in matchups if m.playoff_tier == "WINNERS_BRACKET"]
        # Regular-season-only past this point, with a few exceptions.
        # Two different reasons feed into that:
        #  1. Playoff teams play strictly fewer real opponents than the
        #     field did all year, so letting them keep racking up
        #     highest-score/blowout/etc. trophies in the playoffs would
        #     unfairly pad their trophy count vs. teams whose season ended
        #     in week reg_season_weeks.
        #  2. These awards are only meaningful when compared across the
        #     WHOLE league's real games that week — highest/lowest score,
        #     blowout/nail-biter margins, luckiest/unluckiest-vs-median all
        #     implicitly assume "the whole pool played for real this week,"
        #     which stops being true the moment most of the league is
        #     playing out a consolation ladder instead.
        # Worst benching, the bust, the projection buster, and waiver hero
        # are single-decision/single-player mistakes or scores rather than
        # "did you have the best week across the whole league" wins, so
        # those keep accumulating every week a real game exists, playoffs
        # included — the WINNERS_BRACKET-only filter above already scopes
        # them to just the teams still playing for something real. Best
        # coach is different from the other "whole league" awards: it's
        # excluded ONLY for the championship week specifically (Tommy's
        # call — down to just the two finalists, "who out-coached the
        # other" stops being an interesting comparison), but stays ON for
        # every OTHER playoff week/round, where there's still a real pool
        # of contending teams to compare across.
        reg_season_only = week <= league.reg_season_weeks
        is_championship_week = week == config.FINAL_COUNTED_WEEK
        best_coach_eligible = not is_championship_week
        team_weeks: list[TeamWeek] = []
        margins: list[tuple[float, TeamWeek, TeamWeek]] = []  # (margin, winner, loser)
        winners: list[TeamWeek] = []
        losers: list[TeamWeek] = []
        for m in matchups:
            team_weeks.append(m.home)
            if m.away is None:
                continue
            team_weeks.append(m.away)
            if m.winner == "HOME":
                margins.append((round(m.home.total - m.away.total, 2), m.home, m.away))
                winners.append(m.home)
                losers.append(m.away)
            elif m.winner == "AWAY":
                margins.append((round(m.away.total - m.home.total, 2), m.away, m.home))
                winners.append(m.away)
                losers.append(m.home)
            elif m.winner == "TIE":
                margins.append((0.0, m.home, m.away))

        if not team_weeks:
            continue

        if reg_season_only:
            # Highest / lowest score
            hi = max(team_weeks, key=lambda t: t.total)
            lo = min(team_weeks, key=lambda t: t.total)
            awards.append(Award(week, "highest_score", hi.team_id, hi.total,
                                f"{tname[hi.team_id]} put up {_fmt(hi.total)}, the week's top score"))
            awards.append(Award(week, "lowest_score", lo.team_id, lo.total,
                                f"{tname[lo.team_id]} managed just {_fmt(lo.total)}"))

        if best_coach_eligible:
            # Best coach — highest rating, tiebreak fewer bench points lost.
            # `matchups` is already WINNERS_BRACKET-only during any playoff
            # week (top of the loop), so restricting the candidate pool to
            # teams actually present there is a no-op in the regular season
            # (everyone's in some matchup) but correctly excludes
            # consolation-ladder teams during the playoffs.
            playing_now = {m.home.team_id for m in matchups} | {m.away.team_id for m in matchups if m.away}
            rated = [(tid, coach[tid]["weeks"][week]) for tid in coach
                     if tid in playing_now
                     and week in coach[tid]["weeks"] and coach[tid]["weeks"][week]["rating"] is not None]
            if rated:
                tid, cw = max(rated, key=lambda kv: (kv[1]["rating"], -kv[1]["bench_lost"]))
                awards.append(Award(week, "best_coach", tid, round(cw["rating"] * 100, 1),
                                    f"{tname[tid]} started {_fmt(cw['actual'])} of a possible "
                                    f"{_fmt(cw['optimal'])} ({cw['rating']:.1%})"))

        # Worst benching — largest benched score that beat an eligible starter
        best_bench: tuple[float, float, int, PlayerWeek, PlayerWeek] | None = None
        for tw in team_weeks:
            for b in tw.bench():
                eligible_starters = [s for s in tw.starters() if s.slot_id in b.eligible_slots]
                if not eligible_starters:
                    continue
                worst_starter = min(eligible_starters, key=lambda s: s.actual)
                if b.actual > worst_starter.actual:
                    key = (b.actual, b.actual - worst_starter.actual)
                    if best_bench is None or key > (best_bench[0], best_bench[1]):
                        best_bench = (b.actual, b.actual - worst_starter.actual,
                                      tw.team_id, worst_starter, b)
        if best_bench:
            _, _, tid, s, b = best_bench
            awards.append(Award(week, "worst_benching", tid, b.actual,
                                f"{tname[tid]} started {s.name} for {_fmt(s.actual)} "
                                f"and sat {b.name} for {_fmt(b.actual)}",
                                player_id=b.player_id, player_name=b.name))

        if reg_season_only:
            # Blowout / nail-biter
            if margins:
                mg, w_, l_ = max(margins, key=lambda x: x[0])
                awards.append(Award(week, "blowout", w_.team_id, mg,
                                    f"{tname[w_.team_id]} beat {tname[l_.team_id]} by {_fmt(mg)} "
                                    f"({_fmt(w_.total)}–{_fmt(l_.total)})"))
                mg, w_, l_ = min(margins, key=lambda x: x[0])
                detail = (f"{tname[w_.team_id]} and {tname[l_.team_id]} tied at {_fmt(w_.total)}"
                          if mg == 0.0 and any(m.winner == "TIE" for m in matchups)
                          else f"{tname[w_.team_id]} edged {tname[l_.team_id]} by {_fmt(mg)} "
                               f"({_fmt(w_.total)}–{_fmt(l_.total)})")
                awards.append(Award(week, "nail_biter", w_.team_id, mg, detail))

            # Luck: unluckiest / luckiest vs the week's median
            scores = [t.total for t in team_weeks]
            median = statistics.median(scores)
            if losers:
                above = [t for t in losers if t.total > median]
                pick = max(above, key=lambda t: t.total) if above else max(losers, key=lambda t: t.total)
                qual = "lost despite beating the weekly median" if above else "was the week's highest-scoring loser"
                awards.append(Award(week, "unluckiest", pick.team_id, pick.total,
                                    f"{tname[pick.team_id]} {qual} with {_fmt(pick.total)}"))
            if winners:
                below = [t for t in winners if t.total < median]
                pick = min(below, key=lambda t: t.total) if below else min(winners, key=lambda t: t.total)
                qual = "won while scoring below the weekly median" if below else "was the week's lowest-scoring winner"
                awards.append(Award(week, "luckiest", pick.team_id, pick.total,
                                    f"{tname[pick.team_id]} {qual} with {_fmt(pick.total)}"))

        # Projection buster / bust (starters only)
        projected = [(tw.team_id, p) for tw in team_weeks for p in tw.starters()
                     if p.projected is not None]
        if projected:
            tid, p = max(projected, key=lambda kv: kv[1].actual - kv[1].projected)
            diff = round(p.actual - p.projected, 2)
            if diff > 0:
                awards.append(Award(week, "projection_buster", tid, diff,
                                    f"{p.name} scored {_fmt(p.actual)} against a "
                                    f"{_fmt(p.projected)} projection for {tname[tid]}",
                                    player_id=p.player_id, player_name=p.name))
            busts = [(tid_, p_) for tid_, p_ in projected if p_.projected >= 10]
            if busts:
                tid, p = min(busts, key=lambda kv: kv[1].actual - kv[1].projected)
                diff = round(p.actual - p.projected, 2)
                if diff < 0:
                    awards.append(Award(week, "bust", tid, diff,
                                        f"{p.name} was projected {_fmt(p.projected)} "
                                        f"but scored {_fmt(p.actual)} for {tname[tid]}",
                                        player_id=p.player_id, player_name=p.name))

        # Week MVP / LVP — biggest single-player win-probability swing
        # this week (see `wpa_by_week` above), restricted to whoever's
        # actually in `matchups` (WINNERS_BRACKET-only during the
        # playoffs, same filter every other single-player award here
        # already respects). Single-player, not a whole-league
        # comparison, so — like projection_buster/bust/waiver_hero —
        # this stays live every week a real game exists, playoffs
        # included, unlike the reg-season-only awards above. Tommy,
        # 2026-09-14: "can we add that week's MVP and LVP (meaning the
        # player with the highest and lowest WPA) to the cards at the
        # top? same way we have projection buster."
        playing_ids = {tw.team_id for tw in team_weeks}
        wpa_candidates = [(pid, w) for pid, w in wpa_by_week.get(week, {}).items()
                          if w["team_id"] in playing_ids]
        if wpa_candidates:
            pid, w = max(wpa_candidates, key=lambda kv: kv[1]["wpa"])
            awards.append(Award(week, "mvp", w["team_id"], round(w["wpa"], 3),
                                f"{w['name']} added {w['wpa']:.3f} win probability for {tname[w['team_id']]}",
                                player_id=pid, player_name=w["name"]))
            pid, w = min(wpa_candidates, key=lambda kv: kv[1]["wpa"])
            awards.append(Award(week, "lvp", w["team_id"], round(w["wpa"], 3),
                                f"{w['name']} cost {tname[w['team_id']]} {abs(w['wpa']):.3f} win probability",
                                player_id=pid, player_name=w["name"]))

        # Surprise Player — biggest win-probability value from a player
        # who wasn't projected to provide much, weighted DOWN for anyone
        # already projected for a big week (see `weekly_wpa`'s own
        # comment for why a plain actual-vs-projected WPA gap converged
        # too closely with MVP in practice, and the real 34-week
        # before/after numbers backing this fix). Same `wpa_candidates`
        # pool/filter as MVP/LVP above; `surprise` is None for anyone
        # ESPN had no real pregame projection for.
        surprise_candidates = [(pid, w) for pid, w in wpa_candidates if w["surprise"] is not None]
        if surprise_candidates:
            pid, w = max(surprise_candidates, key=lambda kv: kv[1]["surprise"])
            if w["surprise"] > 0:
                awards.append(Award(week, "surprise", w["team_id"], round(w["surprise"], 3),
                                    f"{w['name']} provided {w['surprise']:.3f} more win probability than anyone "
                                    f"expected from them for {tname[w['team_id']]}",
                                    player_id=pid, player_name=w["name"]))

        # Waiver hero — best starter added via waivers/FA in the last 14 days.
        # Single-player, not a whole-league comparison, so this stays live
        # every week a real game exists, playoffs included (same reasoning
        # as worst_benching/bust/projection_buster above).
        week_end = league.week_end_dates.get(week)
        if week_end and league.adds:
            heroes = []
            for tw in team_weeks:
                for p in tw.starters():
                    dates = league.adds.get((tw.team_id, p.player_id), [])
                    if any(0 <= week_end - d <= WAIVER_HERO_WINDOW_MS for d in dates):
                        heroes.append((tw.team_id, p))
            if heroes:
                tid, p = max(heroes, key=lambda kv: kv[1].actual)
                awards.append(Award(week, "waiver_hero", tid, p.actual,
                                    f"{p.name}, a fresh pickup for {tname[tid]}, "
                                    f"scored {_fmt(p.actual)}",
                                    player_id=p.player_id, player_name=p.name))

    return awards


# ---------------------------------------------------------------------------
# §6 extras: schedule swap, consistency, positional heatmap
# ---------------------------------------------------------------------------
def compute_schedule_swap(league: LeagueData) -> list[dict]:
    """records[a][b] = A's record if A had played B's schedule.

    Week by week, A's actual score faces B's opponent's actual score; when
    B's opponent that week was A itself, A faces B's score instead.
    """
    weekly = _weekly_scores(league)
    # opponents must come from the same source (and week keys) as _weekly_scores
    opponents: dict[int, dict[int, int]] = {t: {} for t in league.teams}
    if league.weeks:
        for week in league.regular_weeks():
            for m in league.weeks[week]:
                if m.away is None:
                    continue
                opponents[m.home.team_id][week] = m.away.team_id
                opponents[m.away.team_id][week] = m.home.team_id
    else:
        for e in league.full_schedule:
            if (e.winner == "UNDECIDED" or e.away_id is None
                    or e.matchup_period > league.reg_season_weeks):
                continue
            opponents[e.home_id][e.matchup_period] = e.away_id
            opponents[e.away_id][e.matchup_period] = e.home_id

    out = []
    for a in league.teams:
        records = {}
        for b in league.teams:
            w = l = t = 0
            for week, (scores, _results) in weekly.items():
                if a not in scores:
                    continue
                opp = opponents.get(b, {}).get(week)
                if opp is None:
                    continue
                target = b if opp == a else opp
                if target == a or target not in scores:
                    continue
                if scores[a] > scores[target]:
                    w += 1
                elif scores[a] < scores[target]:
                    l += 1
                else:
                    t += 1
            records[str(b)] = {"wins": w, "losses": l, "ties": t}
        out.append({"team_id": a, "records": records})
    return out


def compute_consistency(league: LeagueData) -> dict[int, float | None]:
    """Stdev of weekly scores, regular season. Lower = steadier."""
    weekly = _weekly_scores(league)
    out: dict[int, float | None] = {}
    for tid in league.teams:
        scores = [s[tid] for s, _ in weekly.values() if tid in s]
        out[tid] = round(statistics.stdev(scores), 2) if len(scores) > 1 else None
    return out


def compute_positions(league: LeagueData) -> dict:
    """Per team x position: average started points per week vs league average."""
    per: dict[int, dict[str, list[float]]] = {t: {} for t in league.teams}
    for week in league.completed_weeks():
        if week > league.reg_season_weeks:
            continue
        for m in league.weeks[week]:
            for tw in (m.home, m.away):
                if tw is None:
                    continue
                by_pos: dict[str, float] = {}
                for p in tw.starters():
                    by_pos[p.position] = by_pos.get(p.position, 0.0) + p.actual
                for pos, total in by_pos.items():
                    per[tw.team_id].setdefault(pos, []).append(total)

    positions = sorted({pos for d in per.values() for pos in d},
                       key=lambda p: ["QB", "RB", "WR", "TE", "D/ST", "K"].index(p)
                       if p in ["QB", "RB", "WR", "TE", "D/ST", "K"] else 99)
    league_avg = {
        pos: round(statistics.mean([v for d in per.values() for v in d.get(pos, [])]), 2)
        for pos in positions if any(d.get(pos) for d in per.values())
    }
    rows = []
    for tid, d in per.items():
        values = {}
        for pos in positions:
            if d.get(pos):
                avg = round(statistics.mean(d[pos]), 2)
                values[pos] = {"avg": avg, "diff": round(avg - league_avg[pos], 2)}
            else:
                values[pos] = None
        rows.append({"team_id": tid, "values": values})
    return {"positions": positions, "league_avg": league_avg, "rows": rows}


# ---------------------------------------------------------------------------
# §6 draft report card
# ---------------------------------------------------------------------------
def _letter_grade(rank: int, n: int) -> str:
    letters = ["A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D", "F"]
    return letters[min(rank * len(letters) // max(n, 1), len(letters) - 1)]


def _pick_expected_value(pick_values: dict, round_: int, round_pick: int) -> float | None:
    """Standardized value-curve lookup (see ingest/pick_values.json) — a
    pick's expected value is a fixed external number (KeepTradeCut's real
    rookie-pick dynasty market, 1QB format), not derived from what this
    specific class's players turned out to be worth. That's the deliberate
    fix for comparing draft classes across different years: the old
    within-class approach made 1.01's "expected value" whatever this year's
    class happened to produce, so a strong class and a weak class weren't
    comparable to each other at all, even at the same pick number.
    None (never a fabricated number) when the pick falls outside what's on
    file — beyond round 4, or round_pick > 10 for a lookup context that only
    ever has a 10-team round anyway.
    """
    row = pick_values.get(str(round_))
    if not row or round_pick < 1 or round_pick > len(row):
        return None
    return row[round_pick - 1]


def pick_value_from_slot_dist(pick_values: dict, round_: int, slot_dist: dict[str, float] | None) -> float | None:
    """Same standardized value curve as `_pick_expected_value`, but priced
    across a DISTRIBUTION of plausible draft slots instead of one known
    slot — for an unresolved future pick, where the owning team's eventual
    draft position isn't known yet, only a real range of outcomes
    (`simulate.run()`'s `draft_slot_dist`). The same slot-1-through-
    team_count position applies to every round of that draft, since this
    league runs a straight, non-snake order (confirmed in
    `pick_tracking.resolve()`'s own overall_pick formula) — one
    distribution prices any round. None if there's no distribution to
    price against (the sim's generalized-bracket-shape fallback leaves
    `draft_slot_dist` as None) or the value curve has nothing on file for
    this round."""
    if not slot_dist:
        return None
    total = 0.0
    weight = 0.0
    for slot_str, p in slot_dist.items():
        v = _pick_expected_value(pick_values, round_, int(slot_str))
        if v is not None:
            total += p * v
            weight += p
    return round(total / weight, 1) if weight else None


def compute_draft(league: LeagueData, picks: list[dict],
                  names: dict[int, str] | None = None,
                  dynasty_values: dict[str, int] | None = None,
                  valuation_updated_at: str | None = None,
                  pick_values: dict | None = None) -> dict | None:
    """Draft report card, graded on external dynasty market value — a
    baseline independent of this league's own season, so it can't fall into
    the self-referential trap above. Two separate grades, per league request:

    - HAUL: each team's share of the whole draft class's total current
      value. Answers "who ended up with the best assets," full stop, with no
      regard for what it cost in picks/trades to get there. Normalized to a
      share of that SEASON's class total (not a raw point total) specifically
      so a draft from years ago doesn't get retroactively punished as its
      players' careers wind down — every class decays, so relative share
      within the class stays meaningful no matter how much time has passed.
    - EFFICIENCY: each pick graded against a fixed, standardized pick-value
      curve (see ingest/pick_values.json / _pick_expected_value) — did this
      specific selection beat what that DRAFT SLOT itself is worth as an
      asset, using a real external market (KeepTradeCut rookie picks) that's
      the same regardless of which season's draft is being graded. This
      replaced an earlier within-class approach (comparing a pick to nearby
      same-position picks in that same draft) specifically because it made
      "expected value" drift with how strong or weak that one class
      happened to be — 1.01 in a stacked class and 1.01 in a weak class
      graded on different baselines, so different seasons' report cards
      weren't comparable to each other at all, even pick-for-pick.

    Also carries each pick's actual fantasy production (points/expected/diff)
    as informational context — real, but not what determines the grade.
    Unmatched players (manual entry we couldn't resolve to a player) and
    players outside the valuation source's ranked universe (essentially all
    D/ST and K — this dynasty league's users shouldn't expect keeper value
    there anyway) get explicit nulls or an honest 0, never a fabricated
    production estimate.
    """
    if not picks:
        return None

    names = {**player_names(league), **(names or {})}
    dynasty_values = dynasty_values or {}
    valuation_available = bool(dynasty_values)
    pick_values = pick_values or {}

    positions: dict[int, str] = {}
    totals: dict[int, float] = defaultdict(float)
    for week in league.completed_weeks():
        for m in league.weeks[week]:
            for tw in (m.home, m.away):
                if tw is None:
                    continue
                for p in tw.lineup:
                    positions.setdefault(p.player_id, p.position)
                    if p.played:
                        totals[p.player_id] += p.actual

    from parse import _normalize_name

    by_pos: dict[str, list[dict]] = defaultdict(list)
    unmatched_rows = []
    for p in picks:
        if p["player_id"] is None:
            unmatched_rows.append({
                **p, "name": p.get("player_name_raw") or "?", "position": "?",
                "points": None, "expected": None, "diff": None,
                "value": None, "expected_value": None, "value_diff": None,
            })
            continue
        pos = positions.get(p["player_id"], "?")
        by_pos[pos].append(p)

    rows = []
    for pos, plist in by_pos.items():
        plist.sort(key=lambda x: x["overall"])

        # informational only — real fantasy production, best-of-position
        # resort, kept for context but NOT used for grading (this is the
        # exact resort-matching shape that caused the original within-class
        # value bug, which is also why grading no longer resorts by value)
        fantasy_pts = [round(totals.get(p["player_id"], 0.0), 1) for p in plist] if league.weeks else None
        fantasy_expected = sorted(fantasy_pts, reverse=True) if fantasy_pts is not None else None

        for i, p in enumerate(plist):
            value = (dynasty_values.get(_normalize_name(names.get(p["player_id"]) or p.get("player_name_raw") or ""), 0)
                     if valuation_available else None)
            expected_value = _pick_expected_value(pick_values, p["round"], p["round_pick"])
            rows.append({
                **p,
                "name": names.get(p["player_id"]) or p.get("player_name_raw") or f"Player {p['player_id']}",
                "position": pos,
                "points": fantasy_pts[i] if fantasy_pts is not None else None,
                "expected": fantasy_expected[i] if fantasy_expected is not None else None,
                "diff": round(fantasy_pts[i] - fantasy_expected[i], 1) if fantasy_pts is not None else None,
                "value": value,
                "expected_value": expected_value,
                "value_diff": round(value - expected_value, 1)
                              if value is not None and expected_value is not None else None,
            })
    rows.extend(unmatched_rows)
    rows.sort(key=lambda x: x["overall"])

    # value-based grades need real valuation data — an empty lookup (fetch
    # failed, no cache yet) means an honest "not available" state, not
    # degenerate all-zero grades
    haul_grades: list[dict] = []
    efficiency_grades: list[dict] = []
    class_total = sum(r["value"] or 0 for r in rows)

    if valuation_available:
        # HAUL: share of the season's total value, normalized so aging
        # classes don't retroactively look like every pick busted
        team_value: dict[int, float] = defaultdict(float)
        for r in rows:
            team_value[r["team_id"]] += r["value"] or 0
        haul_ranked = sorted(team_value.items(), key=lambda kv: -kv[1])
        haul_grades = [
            {"team_id": tid, "total_value": round(v, 0),
             "share_pct": round(100 * v / class_total, 1) if class_total else None,
             "grade": _letter_grade(i, len(haul_ranked))}
            for i, (tid, v) in enumerate(haul_ranked)
        ]

        # EFFICIENCY: sum of value_diff — did you beat your slot
        team_diff: dict[int, float] = defaultdict(float)
        for r in rows:
            if r["value_diff"] is not None:
                team_diff[r["team_id"]] += r["value_diff"]
        eff_ranked = sorted(team_diff.items(), key=lambda kv: -kv[1])
        efficiency_grades = [
            {"team_id": tid, "total_diff": round(d, 1), "grade": _letter_grade(i, len(eff_ranked))}
            for i, (tid, d) in enumerate(eff_ranked)
        ]

    return {
        "picks": rows,
        "haul_grades": haul_grades,
        "efficiency_grades": efficiency_grades,
        "valuation_available": valuation_available,
        "valuation_updated_at": valuation_updated_at,
        "class_total_value": round(class_total, 0) if valuation_available else None,
    }


# ---------------------------------------------------------------------------
# §6b late-game swings — did the week's final games flip a matchup?
# ---------------------------------------------------------------------------
def compute_late_swings(league: LeagueData, week: int, pro_game_dates: dict[int, int]) -> list[dict]:
    """Matchups whose leader changed once the week's final wave of games (in
    practice, almost always Monday Night Football — but this buckets by
    whichever calendar day actually had the latest kickoff that week, so it
    still works for a holiday schedule quirk or a bye-heavy week) is counted.

    Needs pro_game_dates (see parse.pro_game_dates) — empty for any season
    that has no cached pro schedule, in which case this returns nothing
    rather than guessing.
    """
    if not pro_game_dates:
        return []
    to_day = lambda ms: ms // 86_400_000  # UTC calendar day
    final_day = max(to_day(d) for d in pro_game_dates.values())

    def split(tw: TeamWeek) -> tuple[float, float, list[PlayerWeek]]:
        early = late = 0.0
        late_players = []
        for p in tw.starters():
            if not p.played:
                continue
            game_date = pro_game_dates.get(p.pro_team_id)
            if game_date is not None and to_day(game_date) == final_day:
                late += p.actual
                late_players.append(p)
            else:
                early += p.actual
        return early, late, late_players

    swings = []
    for m in league.weeks.get(week, []):
        if m.away is None or m.winner not in ("HOME", "AWAY"):
            continue
        home_early, home_late, home_late_players = split(m.home)
        away_early, away_late, away_late_players = split(m.away)
        if home_late == 0 and away_late == 0:
            continue  # nobody had games left on the final day

        if home_early == away_early:
            continue
        leader_before = "HOME" if home_early > away_early else "AWAY"
        if leader_before == m.winner:
            continue  # no flip — final-day games didn't change the outcome

        mover_players = home_late_players if m.winner == "HOME" else away_late_players
        mover_players.sort(key=lambda p: p.actual, reverse=True)
        winner_tw, loser_tw = (m.home, m.away) if m.winner == "HOME" else (m.away, m.home)
        swings.append({
            "week": week,
            "winner_team_id": winner_tw.team_id,
            "loser_team_id": loser_tw.team_id,
            "deficit_before_final_day": round(abs(home_early - away_early), 2),
            "final_margin": round(abs(m.home.total - m.away.total), 2),
            "key_player": mover_players[0].name if mover_players else None,
            "key_player_points": mover_players[0].actual if mover_players else None,
        })
    return swings


# ---------------------------------------------------------------------------
# §7 weekly recap — template-driven, real numbers only, beat-writer register
# ---------------------------------------------------------------------------
def compute_recaps(league: LeagueData, awards: list[Award]) -> dict[int, str]:
    tname = {tid: t.name for tid, t in league.teams.items()}
    by_week: dict[int, dict[str, Award]] = {}
    for a in awards:
        by_week.setdefault(a.week, {})[a.award_key] = a

    recaps: dict[int, str] = {}
    for week, wk in sorted(by_week.items()):
        # rank the stories: benchings and blowouts lead if they're big enough
        stories: list[str] = []

        hi = wk.get("highest_score")
        lo = wk.get("lowest_score")
        bench = wk.get("worst_benching")
        blowout = wk.get("blowout")
        biter = wk.get("nail_biter")
        lucky = wk.get("luckiest")
        unlucky = wk.get("unluckiest")
        bust = wk.get("bust")
        hero = wk.get("waiver_hero")
        coach = wk.get("best_coach")

        if hi:
            stories.append(
                f"{tname[hi.team_id]} led the week at {_fmt(hi.value)}, "
                f"which is the kind of number that wins arguments in the group chat.")
        if bench and bench.value >= 20:
            stories.append(f"The benching of the week: {bench.detail} — "
                           "a decision that will not appear in anyone's coaching portfolio.")
        if blowout and blowout.value >= 35:
            stories.append(f"{blowout.detail}. It was over by the early window.")
        elif biter and biter.value <= 5:
            stories.append(f"{biter.detail} — the margin was {_fmt(biter.value)}, "
                           "and somebody's kicker has thoughts.")
        if unlucky and lucky and len(stories) < 3:
            stories.append(
                f"{unlucky.detail}, while {tname[lucky.team_id]} got away with one "
                f"at {_fmt(lucky.value)}. The schedule giveth.")
        if bust and len(stories) < 3:
            stories.append(f"{bust.detail}. Projections are a suggestion.")
        if hero and len(stories) < 3:
            stories.append(f"{hero.detail} — the waiver wire remains undefeated.")
        if lo and len(stories) < 3:
            stories.append(f"At the other end, {lo.detail.lower()}.")
        if coach and len(stories) < 4:
            stories.append(f"Tip of the cap: {coach.detail}.")

        recaps[week] = f"Week {week}. " + " ".join(stories[:4])
    return recaps


# ---------------------------------------------------------------------------
# 4.4 Power rankings
# ---------------------------------------------------------------------------
def player_names(league: LeagueData) -> dict[int, str]:
    """player_id -> name for every player who ever appeared on a roster."""
    names: dict[int, str] = {}
    for week in league.completed_weeks():
        for m in league.weeks[week]:
            for tw in (m.home, m.away):
                if tw is None:
                    continue
                for p in tw.lineup:
                    names[p.player_id] = p.name
    return names


# ---------------------------------------------------------------------------
# 4.7 Trade scorecard
# ---------------------------------------------------------------------------
def compute_trades(league: LeagueData) -> list[dict]:
    """Trade scorecard, sourced exclusively from ingest/manual_trades.json —
    scores each side by the points the acquired players have STARTED for
    their new team since the swap (bench stash points don't count — they
    never helped anybody win).

    ESPN's own trade records are deliberately ignored, even when a trade
    happens to go through ESPN's accept flow instead of the commissioner's
    LM tools: this league enters every trade manually going forward (one
    consistent source avoids the same trade appearing twice, and ESPN's
    trade events carry weaker player-name data than the manual path — a
    player who hasn't appeared in a completed box score yet has no name to
    resolve against on the ESPN side).
    """
    # (team_id, player_id) -> {week: actual} for started weeks only
    started: dict[tuple[int, int], dict[int, float]] = {}
    for week in league.completed_weeks():
        for m in league.weeks[week]:
            for tw in (m.home, m.away):
                if tw is None:
                    continue
                for p in tw.starters():
                    started.setdefault((tw.team_id, p.player_id), {})[week] = p.actual

    trades = _manual_trades(league, started)
    trades.sort(key=lambda t: -t["date"])
    return trades


def _manual_trades(league: LeagueData, started: dict[tuple[int, int], dict[int, float]]) -> list[dict]:
    """LM-tool trades from ingest/manual_trades.json — players scored the same
    way as ESPN trades; picks carried as text assets."""
    import json as _json
    from datetime import datetime as _dt

    import config as _config

    path = _config.ROOT / "ingest" / "manual_trades.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        manual = _json.load(f)

    from parse import _normalize_name, global_player_names, merge_names, roster_player_names

    all_names = merge_names(global_player_names(), roster_player_names(league.season), player_names(league))
    by_name = {_normalize_name(n): pid for pid, n in all_names.items()}

    out = []
    for t in manual.get("trades", []):
        if t.get("season") != league.season:
            continue
        date_ms = int(_dt.fromisoformat(t["date"]).timestamp() * 1000) if t.get("date") else 0
        week = int(t.get("week") or 0)
        players, picks = [], []
        gains: dict[int, float] = {int(tid): 0.0 for tid in t.get("teams", [])}
        for a in t.get("assets", []):
            if "pick" in a:
                picks.append({"pick": a["pick"], "from_team_id": a["from"], "to_team_id": a["to"]})
                continue
            pid = a.get("player_id") or by_name.get(_normalize_name(a["player"]))
            if pid is None:
                raise ValueError(
                    f"manual_trades.json: unmatched player name '{a['player']}' "
                    f"in {league.season} trade dated {t.get('date')}")
            pts = round(sum(v for w, v in started.get((a["to"], pid), {}).items() if w >= week), 2)
            gains[a["to"]] = round(gains.get(a["to"], 0.0) + pts, 2)
            players.append({
                "player_id": pid, "name": all_names.get(pid, a["player"]),
                "from_team_id": a["from"], "to_team_id": a["to"],
                "post_trade_started_points": pts,
            })
        out.append({
            "date": date_ms,
            "week": week,
            "team_ids": sorted(int(x) for x in t.get("teams", [])),
            "players": players,
            "picks": picks,
            "source": "manual",
            "started_points_gained": {str(k): v for k, v in gains.items()},
        })
    return out


def pick_ownership(season: int) -> list[dict]:
    """Future-pick ledger from manual_trades.json (commissioner's notes)."""
    import json as _json

    import config as _config

    path = _config.ROOT / "ingest" / "manual_trades.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        manual = _json.load(f)
    return [p for p in manual.get("pick_ownership", []) if p.get("season", season) >= season]


def _minmax(values: dict[int, float]) -> dict[int, float]:
    lo, hi = min(values.values()), max(values.values())
    if hi == lo:
        return {k: 0.5 for k in values}
    return {k: (v - lo) / (hi - lo) for k, v in values.items()}


def compute_power_rankings(league: LeagueData, all_play: dict[int, dict]) -> dict[int, list[dict]]:
    """Rankings per regular-season week, with week-over-week movement.

    Roster strength uses each starter's season-to-date average from our own
    box data (weeks they actually played), so early-season rankings aren't
    contaminated by future performance.
    """
    # player -> {week: actual} across all rosters, played games only
    player_scores: dict[int, dict[int, float]] = {}
    for week in league.completed_weeks():
        for m in league.weeks[week]:
            for tw in (m.home, m.away):
                if tw is None:
                    continue
                for p in tw.lineup:
                    if p.played:
                        player_scores.setdefault(p.player_id, {})[week] = p.actual

    weeks = league.regular_weeks()
    rankings: dict[int, list[dict]] = {}
    prev_rank: dict[int, int] = {}

    for w in weeks:
        upto = [x for x in weeks if x <= w]
        ap, pf, trend, roster = {}, {}, {}, {}
        for tid in league.teams:
            wk = {x: all_play[tid]["weeks"][x] for x in upto if x in all_play[tid]["weeks"]}
            games = sum(v["wins"] + v["losses"] + v["ties"] for v in wk.values())
            ap[tid] = (sum(v["wins"] + 0.5 * v["ties"] for v in wk.values()) / games) if games else 0.0

            totals = [league.team_week(tid, x).total for x in upto if league.team_week(tid, x)]
            pf[tid] = sum(totals)
            trend[tid] = statistics.mean(totals[-3:]) if totals else 0.0

            tw = league.team_week(tid, w)
            strength = 0.0
            if tw:
                for p in tw.starters():
                    hist = [v for x, v in player_scores.get(p.player_id, {}).items() if x <= w]
                    if hist:
                        strength += statistics.mean(hist)
            roster[tid] = strength

        napf, napf_, ntrend, nroster = _minmax(ap), _minmax(pf), _minmax(trend), _minmax(roster)
        scored = {
            tid: POWER_WEIGHTS["all_play"] * napf[tid]
            + POWER_WEIGHTS["points_for"] * napf_[tid]
            + POWER_WEIGHTS["trend"] * ntrend[tid]
            + POWER_WEIGHTS["roster"] * nroster[tid]
            for tid in league.teams
        }
        ordered = sorted(scored, key=lambda t: scored[t], reverse=True)
        week_list = []
        for rank, tid in enumerate(ordered, start=1):
            week_list.append({
                "team_id": tid,
                "rank": rank,
                "score": round(scored[tid], 4),
                "movement": (prev_rank[tid] - rank) if tid in prev_rank else None,
                "components": {"all_play": round(ap[tid], 4), "points_for": round(pf[tid], 2),
                               "trend": round(trend[tid], 2), "roster": round(roster[tid], 2)},
            })
        rankings[w] = week_list
        prev_rank = {r["team_id"]: r["rank"] for r in week_list}

    return rankings


def weekly_wpa(league: LeagueData) -> dict[int, dict[int, dict]]:
    """Per-week fantasy Win Probability Added for every real STARTED
    player (K/D-ST excluded — not a real "MVP" candidate, same exclusion
    `redraft_lineup_value()` already applies), across every completed week
    of the season INCLUDING the playoffs. Shared, single-source-of-truth
    computation behind `mvp_race_by_week()` below (which sums this by
    player identity, across teams, for the League page race) and the
    per-team WPA reports in `build.py`/`ownership.py` (which sum it by
    team-and-player instead) — one real WPA number per player-week,
    computed once, read three different ways.

    For each real, decided matchup: swap a started player's actual score
    for that WEEK's replacement level at their position (the average
    score among every player started at that position, league-wide, this
    week only — not season-to-date, so it reflects that week's own real
    texture, not a slow-moving season average) and compare their team's
    modeled win probability (the same `normal_cdf(score gap /
    WIN_PROB_SIGMA)` model this app already uses for "who's favored this
    week") WITH their real performance vs. WITH that counterfactual swap.
    The gap is their win-probability-added for the week — a huge week in
    a blowout barely moves the needle (the win-prob curve is flat out
    there), while a smaller week that actually swings a close game counts
    for a lot — which plain points, or points over the player's OWN
    preseason projection, can't capture at all. Tommy, 2026-09-08: "what
    really is valuable from a player is how much win probability they
    contribute to a team over the course of a season."

    A side's own win probability is always (my score - their score) --
    never flipped by home/away. Getting this backwards for the away side
    was a real bug the first version shipped with, caught by comparing a
    real 2025 top-10/bottom-10 against Tommy's own memory of the season
    before shipping (see `mvp_race_by_week`'s git history / BACKLOG.md for
    the full story) — fixed by always computing "my side's score minus
    the opponent's score."

    **Playoffs included (2026-09-08)**: during any week with a playoff
    game, only `WINNERS_BRACKET` matchups count — same "still meaningfully
    playing" convention `ownership.py`'s `_meaningful_teams` and
    `redraft_lineup_value`'s trophy-week filtering already use. Tommy,
    reviewing a regular-season-only vs. playoffs-included comparison for
    2023-2025: "It's still basically the same list but with minor changes
    for big playoff performances, which is a good thing." Confirmed this
    isn't a one-way boost for deep playoff runs before shipping — e.g. a
    player whose team lost a playoff game they barely contributed to can
    see their season total go DOWN once playoffs are folded in, same as
    any other real game.

    Returns `{week: {player_id: {"wpa", "surprise", "team_id", "name",
    "position", "pro_team_id"}}}` — a week with no qualifying games at
    all (shouldn't happen for any real completed week, but kept explicit
    rather than assumed) is simply absent, never an empty-but-present
    entry. `surprise` (added 2026-09-14, reweighted same day) is None
    when ESPN had no real pregame projection for that player at all;
    see its own comment below for what it measures and why it's
    weighted rather than a plain actual-vs-projected WPA gap."""
    out: dict[int, dict[int, dict]] = {}
    for week in league.completed_weeks():
        matchups = league.weeks.get(week, [])
        if any(m.is_playoff for m in matchups):
            matchups = [m for m in matchups if m.playoff_tier == "WINNERS_BRACKET"]

        # This week's replacement level per position: the average ACTUAL
        # score among every player started at that position, league-wide,
        # this week only (never season-to-date — see docstring above).
        pos_scores: dict[str, list[float]] = {}
        for m in matchups:
            for tw in (m.home, m.away):
                if tw is None:
                    continue
                for p in tw.starters():
                    if p.position in ("K", "D/ST"):
                        continue
                    pos_scores.setdefault(p.position, []).append(p.actual)
        replacement = {pos: statistics.mean(v) for pos, v in pos_scores.items() if v}

        week_out: dict[int, dict] = {}
        for m in matchups:
            home, away = m.home, m.away
            if home is None or away is None:
                continue
            for side_tw, opp_score in ((home, away.total), (away, home.total)):
                real_side = side_tw.total
                real_wp = normal_cdf((real_side - opp_score) / WIN_PROB_SIGMA)
                for p in side_tw.starters():
                    if p.position in ("K", "D/ST"):
                        continue
                    repl = replacement.get(p.position)
                    if repl is None:
                        continue
                    counterfactual_side = real_side - p.actual + repl
                    cf_wp = normal_cdf((counterfactual_side - opp_score) / WIN_PROB_SIGMA)

                    # "Surprise" (added 2026-09-14, Tommy: "a player
                    # projected to score 30 scoring 30 will get a lot of
                    # WPA but they were expected to... which players end
                    # up providing way more value than was expected
                    # pre-game"): swap this player's REAL score for their
                    # own PREGAME projection instead of the position's
                    # replacement level — `p.projected` is already frozen
                    # at whatever ESPN had before kickoff for any
                    # completed week (confirmed live 2026-09-11, ESPN's
                    # own projected field never moves once a game starts),
                    # so no separate pregame-specific field is needed here.
                    # The replacement-level counterfactual (`cf_wp`) cancels
                    # out of the difference algebraically — the raw gap
                    # reduces to just real_wp minus "what the win
                    # probability would have been had this one player hit
                    # their own number exactly, everything else the same as
                    # it actually happened."
                    #
                    # Revised same-day, after checking real data against
                    # Tommy's own read ("seems like there's almost never a
                    # difference between the surprise player and the
                    # mvp"): confirmed against 34 real weeks (2024-2025) —
                    # 65% picked the same player, and EVERY one of those
                    # had legitimately crushed their own projection by a
                    # wide margin, so the raw gap wasn't wrong, just too
                    # close a cousin of MVP to be an interesting separate
                    # award — a league's biggest real WPA swing in a given
                    # week is almost always ALSO a big beat-your-projection
                    # story, since a player merely meeting a (possibly
                    # already-high) projection rarely produces the
                    # standout win-probability swing MVP is chasing in the
                    # first place. Fix (Tommy's own pick, of three
                    # options): weight the raw gap DOWN for anyone already
                    # projected for a big week, and UP for anyone who
                    # wasn't expected to matter at all — this is what
                    # actually isolates "waiver-wire value nobody saw
                    # coming" from "the week's biggest stat line, which
                    # happened to also beat a modest projection." Weight
                    # is 1.0 at `projected = 0`, tapering linearly to 0.0
                    # at `projected = 2x` this week's real position
                    # replacement level (already computed above) — reuses
                    # a number already grounded in this week's real
                    # scoring environment rather than an arbitrary
                    # position-blind cutoff. Verified this actually works:
                    # re-ran the same 34-week comparison and the
                    # same-player rate dropped from 65% to 41%, surfacing
                    # real under-the-radar names (Jakobi Meyers, Jaylen
                    # Waddle, TreVeyon Henderson) instead of repeating
                    # whoever had the week's biggest raw point total.
                    #
                    # None when ESPN had no real projection for them at
                    # all, same "can't compare against nothing" gap
                    # `projected_buster`/`bust` above already leave.
                    surprise = None
                    if p.projected is not None:
                        expected_side = real_side - p.actual + p.projected
                        expected_wp = normal_cdf((expected_side - opp_score) / WIN_PROB_SIGMA)
                        raw_gap = real_wp - expected_wp
                        weight = max(0.0, min(1.0, 1 - (p.projected / (2 * repl)))) if repl > 0 else 1.0
                        surprise = raw_gap * weight

                    week_out[p.player_id] = {
                        "wpa": real_wp - cf_wp, "surprise": surprise, "team_id": side_tw.team_id,
                        "name": p.name, "position": p.position, "pro_team_id": p.pro_team_id,
                    }
        if week_out:
            out[week] = week_out
    return out


def mvp_race_by_week(league: LeagueData, top_n: int = 20, wpa_by_week: dict | None = None) -> dict:
    """Cumulative fantasy Win Probability Added for every real STARTED
    appearance this season (regular season AND playoffs — see
    `weekly_wpa()`, which does the actual per-week computation this
    function sums), tracked by real player identity — not by fantasy
    team, so a mid-season trade doesn't reset a player's own line, the
    same way a real MVP race wouldn't reset if a pro athlete got traded
    mid-season.

    Returns the top `top_n` players by their CURRENT (final-week)
    cumulative total, each carrying their FULL week-by-week running total
    (not just today's number) — a chart can show the whole race
    unfolding, not just a snapshot leaderboard. `current_team_id` is
    whichever fantasy team most recently started them (their real current
    roster, not locked to whoever had them when they first entered the
    top N).

    `wpa_by_week` lets a caller that already computed `weekly_wpa(league)`
    for something else (build.py, building the per-team WPA report in the
    same season's build) pass it in and skip a second full pass over the
    season; defaults to computing it fresh."""
    if wpa_by_week is None:
        wpa_by_week = weekly_wpa(league)
    weeks = sorted(wpa_by_week)
    running: dict[int, float] = {}
    by_week: dict[int, dict[int, float]] = {}
    info: dict[int, dict] = {}
    for week in weeks:
        for pid, w in wpa_by_week[week].items():
            running[pid] = running.get(pid, 0.0) + w["wpa"]
            info[pid] = {
                "name": w["name"], "position": w["position"],
                "pro_team_id": w["pro_team_id"], "current_team_id": w["team_id"],
            }
        by_week[week] = dict(running)

    if not running:
        return {"weeks": [], "players": {}}

    top_ids = sorted(running, key=lambda pid: running[pid], reverse=True)[:top_n]
    players = {
        str(pid): {**info[pid], "cumulative_by_week": [round(by_week[w].get(pid, 0.0), 3) for w in weeks]}
        for pid in top_ids
    }
    return {"weeks": weeks, "players": players}
