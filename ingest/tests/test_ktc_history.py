"""ktc_history.py: a top-up adds days and never changes a saved value."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ktc_history as k  # noqa: E402

OLD = {"dates": ["2003-09-01", "2003-09-02"], "players": {"a b": [10, None], "gone": [5, 6]}, "picks": {"2004 Mid 1st": [7, 8]}}
NEW = {"dates": ["2003-09-01", "2003-09-02", "2003-09-03"], "players": {"a b": [99, 11, 12], "new": [None, 1, 2], "gone": [5, 6, 7]},
       "picks": {"2004 Mid 1st": [7, 8, 9]}}
NOW = datetime(2003, 9, 3, 12, tzinfo=timezone.utc)


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(k, "CACHE_PATH", tmp_path / "x.json")
    monkeypatch.setattr(k, "_cache", None)
    k._write_cache(OLD)

    def source(result):
        def fetch():
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(k, "_fetch_and_parse", fetch)
    return source


def test_adds_days_and_blanks_but_keeps_saved_values(saved):
    saved(NEW)
    assert k.ensure_fetched(now=NOW)
    d = k._load()
    assert d["dates"] == NEW["dates"]
    assert d["players"] == {"a b": [10, 11, 12], "gone": [5, 6, 7], "new": [None, 1, 2]}
    assert d["picks"] == NEW["picks"]
    assert k.value_on_date("a b", "2003-09-03") == 12


@pytest.mark.parametrize("bad", [OSError("down"), {"dates": ["2003-09-03"], "players": {}, "picks": {}}])
def test_a_bad_source_changes_nothing(saved, bad):
    saved(bad)
    assert not k.ensure_fetched(now=NOW)
    d = k._load()
    assert {x: d[x] for x in OLD} == OLD


def test_once_a_day_and_never_offline(saved):
    saved(NEW)
    assert not k.ensure_fetched(offline=True)
    k.ensure_fetched(now=NOW)
    saved(OSError("asked again too soon"))
    before = k.CACHE_PATH.read_text()
    assert not k.ensure_fetched(now=NOW + timedelta(hours=5)) and k.CACHE_PATH.read_text() == before
