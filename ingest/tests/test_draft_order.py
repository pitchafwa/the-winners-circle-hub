from draft_order import compute_draft_order
from parse import LeagueData, ScheduleEntry, TeamInfo


def game(week, home, away, winner="HOME", tier="NONE"):
    return ScheduleEntry(matchup_period=week, home_id=home, away_id=away, winner=winner,
                         home_score=100.0 if away else 0.0, away_score=90.0 if away else 0.0,
                         is_playoff=tier != "NONE", playoff_tier=tier)


def league(final="HOME"):
    teams = {t: TeamInfo(t, f"Team {t}", f"T{t}", "", "", 0, final_rank=t) for t in range(1, 9)}
    wins = {1: 9, 2: 6, 3: 8, 4: 7, 5: 3, 6: 2, 7: 5}
    games = [game(w, t, 8) for t, n in wins.items() for w in range(1, n + 1)]
    w = "WINNERS_BRACKET"
    games += [game(15, 1, None, "UNDECIDED", w), game(15, 2, None, "UNDECIDED", w),
              game(15, 3, 6, "AWAY", w), game(15, 4, 5, "HOME", w),
              game(16, 1, 4, "HOME", w), game(16, 2, 6, "AWAY", w), game(17, 1, 6, final, w),
              # 3rd place and consolation games change nothing
              game(17, 2, 4, "HOME", "WINNERS_CONSOLATION_LADDER")]
    return LeagueData(season=2024, name="T", team_count=8, reg_season_weeks=14, playoff_team_count=6,
                      playoff_seeding_rule="H2H_RECORD", home_team_bonus=0, playoff_home_team_bonus=0,
                      starting_slots=[0], teams=teams, weeks={}, full_schedule=games)


def test_missed_first_then_by_round_out_worse_record_first():
    # 7 and 8 missed; 5 and 3 out in round one, 2 and 4 in round two, then 6 (runner-up) and champion 1
    assert compute_draft_order(league()) == [8, 7, 5, 3, 2, 4, 6, 1]


def test_none_until_the_title_game_has_a_winner():
    assert compute_draft_order(league("UNDECIDED")) is None
