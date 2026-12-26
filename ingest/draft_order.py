"""Rookie draft pick order for a completed season — confirmed against the
drafts actually held in 2024, 2025 and 2026.

Rule, as the league applies it:
  1. Non-playoff teams draft first, worst regular-season record first; tied
     records go to head-to-head, then fewest points.
  2. Playoff teams draft after, by the round they went out in, earliest
     first; the champion picks last. Teams out in the same round go by the
     same record order. The 3rd and 5th place games don't count, so ESPN's
     final rank (which counts them) is not used.

"Playoff team" is determined by who actually appeared in a WINNERS_BRACKET
matchup that season (read from real data) rather than re-deriving this
league's division-based qualification rule ourselves.
"""
from __future__ import annotations

import json

import config
from parse import LeagueData
from tiebreak import games_between

MANUAL_OVERRIDE_PATH = config.ROOT / "ingest" / "manual_draft_order.json"


def manual_override(year: int) -> list[int] | None:
    """A hand-set full pick order for one draft year, if one's been saved —
    always wins over the computed real-standings order in
    pick_tracking.resolve() when present, and unlike the computed order it
    doesn't need the prior season to be final first. For when Tommy doesn't
    want to backdate real pick-swap trades just to get the pick futures
    board's projected slots right."""
    if not MANUAL_OVERRIDE_PATH.exists():
        return None
    with open(MANUAL_OVERRIDE_PATH, encoding="utf-8") as f:
        overrides = json.load(f).get("overrides", {})
    order = overrides.get(str(year))
    return order if order else None


def record_order(ids: list[int], wins: dict, h2h: dict, points: dict) -> list[int]:
    """Worst first (picks first): fewest wins, then head-to-head among the
    tied teams (only if every pair met equally often), then fewest points.
    Shared with simulate.py, so projected and real orders can't drift."""
    def split(group, key):
        by = {}
        for t in sorted(group):
            by.setdefault(key(t), []).append(t)
        return [by[k] for k in sorted(by)]

    def tied(group):
        if len(group) < 2:
            return group
        if len({games_between(h2h, a, b) for i, a in enumerate(group) for b in group[i + 1:]}) == 1:
            parts = split(group, lambda a: sum(h2h.get((a, b), 0) for b in group if b != a))
            if len(parts) > 1:
                return [t for part in parts for t in tied(part)]
        return sorted(group, key=lambda t: (points.get(t, 0.0), t))

    return [t for group in split(ids, lambda t: wins.get(t, 0.0)) for t in tied(group)]


def compute_draft_order(league: LeagueData) -> list[int] | None:
    """Team ids in pick order (pick 1 first). None until the season is over
    and the title game has a winner."""
    if not league.season_over:
        return None
    from metrics import current_records  # imported here to sidestep a circular import

    field: set[int] = set()
    out_in: dict[int, int] = {}   # team -> round it lost in
    for e in league.full_schedule:
        if e.playoff_tier != "WINNERS_BRACKET":
            continue
        field.add(e.home_id)
        if e.away_id is None:
            continue
        field.add(e.away_id)
        if e.winner in ("HOME", "AWAY"):
            out_in[e.away_id if e.winner == "HOME" else e.home_id] = e.matchup_period
    if len(field) < 2 or len(field - set(out_in)) != 1:
        return None

    wins, _, points, h2h = current_records(league)
    order = record_order([t for t in league.teams if t not in field], wins, h2h, points)
    champion = float("inf")
    for rnd in sorted({out_in.get(t, champion) for t in field}):
        order += record_order([t for t in field if out_in.get(t, champion) == rnd], wins, h2h, points)
    return order
