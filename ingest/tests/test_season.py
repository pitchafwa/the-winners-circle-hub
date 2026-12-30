"""season.py: when does the next season take over?"""
import json
import sys
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import season as clock  # noqa: E402

ROSTER = {"roster": {"entries": [1]}}
LEAGUE = {"teams": [ROSTER, ROSTER], "schedule": [1]}
PRO = {"settings": {"proTeams": [{"proGamesByScoringPeriod": {"1": [1]}}]}}


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SEASON", 2003)
    monkeypatch.setattr(config, "SEASON_FIXED", False)

    def make(over=True, weeks=17, league=LEAGUE, pro=PRO):
        (tmp_path / "2003").mkdir(exist_ok=True)
        (tmp_path / "2003/meta.json").write_text(json.dumps(
            {"season_over": over, "completed_weeks": list(range(1, weeks + 1)), "generated_at": "2004-03-01T00:00:00+00:00"}))

        def get(url):
            if league is None:
                raise urllib.error.HTTPError(url, 404, "", None, None)
            return pro if "proTeam" in url else league
        monkeypatch.setattr(clock, "_get", get)
    return make


def test_starts_when_everything_is_there(site):
    site()
    assert clock.next_ready() == 2004


@pytest.mark.parametrize("missing", [
    {"over": False}, {"weeks": 16}, {"league": None}, {"league": {**LEAGUE, "schedule": []}},
    {"league": {**LEAGUE, "teams": [ROSTER, {"roster": {}}]}}, {"pro": {"settings": {"proTeams": [{}]}}}])
def test_waits_for_each_part(site, missing):
    site(**missing)
    assert clock.next_ready() is None


def test_fixed_by_hand(site, monkeypatch):
    site()
    monkeypatch.setattr(config, "SEASON_FIXED", True)
    assert clock.next_ready() is None


def test_offseason_refresh(site):
    at = lambda m, d, h=0: datetime(2004, m, d, h, tzinfo=timezone.utc)  # noqa: E731
    site(league=None)
    assert not clock.worth_refreshing(at(3, 2)) and clock.worth_refreshing(at(3, 27))
    site()
    assert clock.worth_refreshing(at(3, 2))
    site(over=False, weeks=0)
    assert clock.worth_refreshing(at(3, 1, 6)) and not clock.worth_refreshing(at(3, 1, 2))
