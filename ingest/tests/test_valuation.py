"""valuation.py: FantasyCalc's values on the KTC archive's scale."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ktc_history  # noqa: E402
import valuation as v  # noqa: E402


def feed(n=150):
    rows = [{"player": {"name": f"P{i}", "position": "WR", "maybeAge": 25.0}, "value": i * 10} for i in range(1, n + 1)]
    picks = {"2004 1st": 1000, "2004 1st (Early)": 1200, "2004 1st (Mid)": 1000, "2004 1st (Late)": 800, "2005 1st": 500}
    return json.dumps(rows + [{"player": {"name": k, "position": "PICK"}, "value": x} for k, x in picks.items()]
                      + [{"player": {"name": "Rookie", "position": "RB"}, "value": 700}])


@pytest.fixture(autouse=True)
def archive(monkeypatch):
    monkeypatch.setattr(ktc_history, "latest_values", lambda: {f"p{i}": 3000 + i * 40 for i in range(1, 151)})


def test_values_land_on_the_archive_scale():
    got = {p["playerName"]: p["oneQBValues"]["value"] for p in v._parse_fantasycalc(feed())}
    assert abs(got["P100"] - 7000) < 50 and abs(got["Rookie"] - 5800) < 50
    assert abs(got["2004 Mid 1st"] - 7000) < 50
    order = [got[f"P{i}"] for i in range(1, 151)]
    assert order == sorted(order)


def test_a_year_without_tiers_borrows_the_spread():
    got = {p["playerName"]: p["oneQBValues"]["value"] for p in v._parse_fantasycalc(feed())}
    assert got["2005 Early 1st"] > got["2005 Mid 1st"] > got["2005 Late 1st"]
    assert abs(got["2005 Mid 1st"] - 5000) < 60


def test_too_few_shared_players_is_refused():
    with pytest.raises(ValueError):
        v._parse_fantasycalc(feed(40))


def test_an_empty_list_never_replaces_the_saved_one(tmp_path, monkeypatch):
    src = v._Source(url="x", cache_path=tmp_path / "a.json", parser=lambda t: [])
    v._write_cache(src, [{"playerName": "kept"}], datetime(2003, 1, 1, tzinfo=timezone.utc))

    class R:
        text = ""

        def raise_for_status(self):
            pass
    monkeypatch.setattr(v.requests, "get", lambda *a, **k: R())
    assert v._get_players(src)[0] == [{"playerName": "kept"}]
