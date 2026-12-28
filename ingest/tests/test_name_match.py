import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import parse  # noqa: E402

# Same name, two people: the NFL-wide list holds both, the league only one.
NFL = {1: "Dario Teague", 2: "Dario Teague Jr."}


def test_player_in_the_league_beats_a_namesake():
    for rostered in (1, 2):
        names = parse.merge_names(NFL, {rostered: "Dario Teague"}, {})
        assert parse.player_key_index(names)["dario teague"] == rostered


def test_lineup_beats_roster():
    names = parse.merge_names(NFL, {2: "Dario Teague"}, {1: "Dario Teague"})
    assert parse.player_key_index(names)["dario teague"] == 1
