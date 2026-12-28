import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import frozen_ownership  # noqa: E402
import metrics  # noqa: E402
import ownership  # noqa: E402
import parse  # noqa: E402


def _season(season):
    """Two weeks, one team, one invented player who starts both."""
    player = NS(player_id=1, name="Dario Teague", position="WR", pro_team_id=0,
                started=True, actual=10.0, projected=8.0)
    matchup = NS(playoff_tier="NONE", home=NS(team_id=1), away=None)
    league = NS(
        teams={1: None}, weeks={1: [matchup], 2: [matchup]}, season_over=True,
        completed_weeks=lambda: [1, 2],
        team_week=lambda tid, week: NS(lineup=[player]),
    )
    return league, {}, [], {}


def test_seasons_frozen_in_one_run_keep_their_own_weeks(monkeypatch):
    saved = {}
    monkeypatch.setattr(config, "SEASON", 2003)
    monkeypatch.setattr(ownership, "_season_context", lambda season, trades: _season(season))
    monkeypatch.setattr(ownership, "_load_manual_trades", lambda: [])
    monkeypatch.setattr(metrics, "weekly_wpa", lambda league: {})
    monkeypatch.setattr(parse, "pro_team_schedule", lambda: {})
    monkeypatch.setattr(frozen_ownership, "load", lambda: json.loads(json.dumps(saved)))
    monkeypatch.setattr(frozen_ownership, "save", lambda data: saved.update(json.loads(json.dumps(data))))

    first = ownership.build_ownership([2001, 2002])

    assert saved["2001"]["open_stints"]["1"]["weeks_rostered"] == 2
    assert saved["2002"]["open_stints"]["1"]["weeks_rostered"] == 4
    assert ownership.build_ownership([2001, 2002]) == first

    # Recomputing only the later season resumes from the earlier saved state.
    del saved["2002"]
    assert ownership.build_ownership([2001, 2002]) == first


def test_freeze_copies_stints():
    data, closed, open_ = {}, [{"weeks_rostered": 1}], {1: {"weeks_rostered": 1}}
    frozen_ownership.freeze_season(data, 2001, closed, open_)
    closed[0]["weeks_rostered"] = open_[1]["weeks_rostered"] = 9
    assert data["2001"]["closed_stints"][0]["weeks_rostered"] == 1
    assert data["2001"]["open_stints"]["1"]["weeks_rostered"] == 1
