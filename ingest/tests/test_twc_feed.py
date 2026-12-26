import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import twc_feed  # noqa: E402

OLD = {"season": 2027, "round": 1, "original_team_id": 7, "owned_by_team_id": 5, "via": "traded 2025-11-25"}
PAST = {"season": 2026, "round": 1, "original_team_id": 9, "owned_by_team_id": 4, "via": "x"}
MANUAL = {"_readme": ["r"], "trades": [{"id": "abc", "season": 2026}], "pick_ownership": [PAST, OLD]}
FEED = {"version": 1, "years": [2027, 2028], "picks": [{"season": 2027, "round": 1, "original": 7, "owner": 5}], "trades": []}
TRADE = {"id": 9, "date": "2026-12-26", "season": 2026, "week": 17, "teams": [4, 2], "assets": [
    {"player": "Dario Teague", "player_id": 11, "from": 4, "to": 2}, {"season": 2028, "round": 3, "original": 2, "from": 2, "to": 4}]}


def test_nothing_new_changes_nothing():
    assert twc_feed.merge(MANUAL, FEED) == MANUAL


def test_a_trade_arrives_once_and_leaves_when_undone():
    feed = {**FEED, "trades": [TRADE], "picks": FEED["picks"] + [{"season": 2028, "round": 3, "original": 2, "owner": 4, "date": "2026-12-26", "trade": 9}]}
    once = twc_feed.merge(MANUAL, feed)
    assert twc_feed.merge(once, feed) == once
    assert once["trades"][-1]["id"] == "twc-9" and once["trades"][-1]["assets"][1]["pick"] == "2028 3rd"
    assert once["pick_ownership"][-1] == {"season": 2028, "round": 3, "original_team_id": 2, "owned_by_team_id": 4, "via": "traded 2026-12-26", "trade_id": "twc-9"}
    assert twc_feed.merge(once, FEED) == MANUAL


def test_a_pick_back_with_its_team_leaves_the_ledger_but_past_years_stay():
    assert twc_feed.merge(MANUAL, {**FEED, "picks": []})["pick_ownership"] == [PAST]


def test_a_broken_feed_is_refused():
    for bad in ({}, {"version": 1, "years": [], "picks": [], "trades": []}, {**FEED, "version": 2}):
        with pytest.raises(ValueError):
            twc_feed.merge(MANUAL, bad)
