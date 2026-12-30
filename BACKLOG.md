# League Hub — Backlog

Ideas parked for later. Nothing here gets built until Tommy says which ones
to pull off this list. Roughly grouped; not priority-ordered.

Decisions and their reasons live in [`DECISIONS.md`](DECISIONS.md).

## Open items from the 2026-09/11 sessions (written up 2026-12-05)

### Injury burden per team (explored 2026-11, NOT approved to build yet)

Tommy asked whether we can measure points / expected wins each team has lost
to injuries, so that two hurt bench players read as a small burden and a
superstar missing three games reads as a big one. Numbers were run first
("before we implement anything"); no build go-ahead has been given.

Tommy's requirements:
- Bye weeks are disregarded entirely, never counted as injury.
- Past seasons: healthy scratches and suspensions counting as absences is fine.
- Current and future seasons: use actual injury status, since the site pulls
  data often right up to kickoff.
- Prefer ESPN projections (not average actual points) as the expected value,
  to damp outliers.

Method tested (the throwaway scripts were in a temp folder and are gone):
- A missed game = actual 0, projection zero/empty, and not that NFL team's bye
  (ESPN zeroes the projection of a ruled-out player).
- Baseline = mean of the player's own positive projections that season
  (needs at least 2 such weeks).
- Weekly burden = `metrics.best_lineup` with absent players at baseline (IR
  included) minus `best_lineup` of the non-IR roster's actual points.
- Expected wins lost = change in `normal_cdf((score - opp) / WIN_PROB_SIGMA)`
  when those points are added to the real score; also count losses that flip.
- Per player: swap only that player back in. These pieces can sum to more than
  the team total when two starters are out the same week.

Proposed, not yet agreed:
- For real status going forward: a small committed per-week ledger (status and
  last non-zero projection per rostered player, locked at kickoff, like the
  pregame projection pin). Weeks before it exists, and past seasons, use the
  missed-game method.
- Per-season JSON, shown on the League page with a per-team drill-down.
  Public vs LM Tools only: unanswered.

Gaps to solve: players hurt since week 1 have no baseline (idea: use last
season's); bye weeks are only on file for 2025 and 2026 (idea: infer a bye when
every rostered player from that NFL team has no stat line); Questionable players
who play hurt aren't counted.

2026 results through week 9 (points lost / expected wins lost): Fox5 Pitts
119/0.76, anthone's Astounding Team 100/0.53, Chasin Jeremiah Smith 72/0.59,
Daevion's Daring Team 64/0.61, Brandon's Best Team 63/0.50, Remember the Process
53/0.50, HitMob Ent. 32/0.21, Rodger Goodell Jr. 25/0.18, Fresh Prince of
Bel-Air 22/0.19, iH8 Fantasy 13/0.09.

### Known bug / limitation: deleting a re-traded pick (found by reading the code)

The pick ledger keeps only the current holder. If a pick moves A→B in one trade
and B→C in a later one, deleting the LATER trade on `/admin/trades` removes the
ledger entry, so the pick snaps back to its original owner instead of B.
Deleting the earlier trade changes nothing in the ledger
(`web/src/lib/githubTrades.ts: deleteTrade`).

### Waiting on a check

- `update-refresh-schedule.yml` runs weekly and succeeds (seen through
  2026-11-30) but has never had a change to commit, so its push with
  `WORKFLOW_PAT` is untested. On 2026-12-05 ESPN still showed 24 games with no
  kickoff time (4 in week 16, 4 in week 17, 16 in week 18). The first bot commit
  titled "Update refresh schedule ..." should appear when those are set; if it
  doesn't, check that workflow.
- Tokens that expire (dates unknown): the fine-grained token saved in the
  browser for trade entry, and the one in cron-job.org's request header.
- Season rollover is automatic since 2026-12-30 (README, The new season). Still
  worth a look: rehearse in spring, and in August that cron-job.org is firing again.
- **Current KTC values are blank since 2026-11-23** (and were stuck at 2026-09-08
  before that). KTC's rankings page now loads its list from `/dynasty-rankings/player-pool`,
  which its robots file disallows: don't fetch it. The page gives an empty list, which
  `valuation.py` saved over the last good copy. Affected: `current_market` prices in trade
  and draft grades (rookies the archive doesn't list, all 2027+ picks), dynasty values,
  ages, contend/rebuild, pick values (static curve instead). A trade with an unpriced
  asset counts it as nothing, so its grade is lopsided. Needs another source (Front
  Office uses FantasyCalc) or no verdict on those trades. Not decided.
- Local branch `backup/local-trades-2026-10-06` holds trades Tommy planned to
  re-enter with the new page. Delete once Tommy agrees it isn't needed.

### Offered or asked, never answered (ideas, not approved)

- Standalone projected-standings view in LM Tools. Tommy asked to see projected
  standings and keep them "for myself as LM tools info"; what got built is the
  draft-slot projection behind Pick Futures values.
- Move "reassign a pick" (and the draft-result, draft-order and data admin
  pages) to save through GitHub like trade entry; they still need `pnpm dev`.
- "Days leading up to the next week" content (matchup previews, key matchups,
  players to watch) and where it should live. Brainstorm only.
- If the "Huge Swing" / "Playoff Stakes" badges feel too frequent, raise their
  thresholds rather than the start week.
- Simulated championship game: an exact score tie goes to the first team listed,
  not strictly the home team (no practical effect on odds).
- Tune `future_strength.py` weights (two-years-out pick values) if any look off.

## IN PROGRESS: build our own live in-game scoring + projection (2026-09-13)

Tommy noticed ESPN's iPhone app shows a real live-recalculating
projection (confirmed app-exclusive — not on ESPN's website, not in the
data feed this app pulls from). Asked to build League Hub's own version
instead of chasing ESPN's app-only number, flagging the hard part:
points come in bunches (a 20-yard catch 10 seconds into the game isn't a
300-point pace), so this needs a real, backtested, defensible formula.

**Full writeup: `ingest/LIVE_PROJECTION_RESEARCH.md`** — read that file
before continuing this. Scope grew mid-session (Tommy's call, agreed):
rather than only using the newly-found public ESPN feed as a projection
MODEL input, compute this league's real live "actual" scores ourselves
too, directly from that feed — no more waiting on the slow, cookie-gated
private fantasy API for live scores at all.

**Every position is now built and validated, not just researched**:
`ingest/scoring.py` (this league's real scoring rules applied to raw
stats — validated exact against 5,312 real ESPN-scored player-weeks),
`ingest/live_public_stats.py` (skill positions from the new public feed
— validated exact against 9 real players across 2 fully-finished games,
including catching and fixing a real negative-yardage bucketing bug),
and `ingest/live_public_dst_kicking.py` (D/ST and kickers — validated
exact against 3 more real known scores: Rams D/ST, Harrison Mevis,
Jason Myers). Every scorable position in this league now has a proven,
validated path from the free public feed to the correct fantasy point
total. Two rare categories (2-point conversions, blocked kicks/safeties)
are still unhandled — no real example of either has happened in any game
checked yet, so there's nothing real to validate a parser against; not
guessing at those until one occurs.

**Now wired into the real live build, not just standalone modules**:
`ingest/live_score.py` computes a whole week's scores from the public
feed; `simulate.run()`/`parse.optimal_week_projection()` use it for the
Matchups page and My Team's live scores while a game is still in
progress, falling back to ESPN's own official number once a game's
decided. Validated through the actual production code path (not just
the pieces standalone) — 12 known-correct scores across every position
came out exact via a real `simulate.run()` call. Caught and fixed a real
bug during this wiring: the live fetch was firing even during
`--offline` builds before it got gated on that flag. Live on `main` now,
so the currently-running Sunday refresh cycle should already be picking
it up. NOT yet switched over: each player's own card
(`roster_card.py`'s `week_actual`/`week_projection`) still reads the old
private-feed numbers — same page could show two different "current"
scores for the same player until that's done too, flagged in the
research doc.

**The projection model itself is now built, real-backtested, and tuned**
— not just scoring. `ingest/backtest_live_projection.py` replays a full
real 2025 NFL season, play by play (free nflverse data), reconstructing
exactly how 985 real skill players' scores actually accumulated —
proving out any formula against reality, not plausibility. Caught
another real bug this way: bucketing each play's yardage separately
instead of the running total (ESPN buckets the cumulative game total)
was silently cutting real scores roughly in half.

Backtested three approaches head to head: naive pace (MAE 4.18, and the
literal failure mode Tommy named — one real case projected 68 points off
a 5-touch hot start; the player finished at 17), this app's CURRENT
frozen-at-pregame behavior (MAE 4.85, actually worse than naive on
average), and a new shrink-toward-pregame-by-real-touches-plus-cap model
(MAE 3.44, beats both — the same 68-point blowup case now projects to
exactly 17.0). The model's two constants were tuned by sweeping real
values against backtest error, not guessed. Built as
`ingest/live_projection.py`.

**Now wired into the live build (2026-09-14)**, per Tommy's explicit
requirement that this actually move a team's projected score and win
probability, not just sit there computed: `live_score.py` now also
tracks each player's real touches and each game's live clock (the exact
same definition the backtest was validated against), and
`parse.optimal_week_projection()` calls the real projection model for
any in-progress player instead of the old frozen-blend behavior.
Verified the real effect directly — ran the actual production sim with
and without the model and confirmed all 10 teams' projected score AND
win probability genuinely moved (one team's win odds shifted from 52%
to 67% once its players' live pace was factored in), not just that the
code runs without erroring.

## Week MVP / LVP awards (2026-09-14)

Tommy: "can we add that week's MVP and LVP (meaning the player with the
highest and lowest WPA) to the cards at the top? same way we have
projection buster."

- New `mvp`/`lvp` weekly award types (`metrics.compute_superlatives()`),
  built the exact same way `projection_buster`/`bust` already are —
  biggest single-player swing that week, one per team-of-real-matchups,
  playoffs included — just swapping "actual minus projected" for real
  win-probability-added (`metrics.weekly_wpa()`, the same shared
  computation the MVP Race chart/Players page/franchise leaderboards
  already use, so this is genuinely free — one more read of a
  computation this app already had, not a new one).
- Needed no new frontend wiring for the actual ribbons/headline cards —
  `mvp`/`lvp` are just two more entries in the same `Award` list every
  other weekly award already flows through end to end. Only real
  frontend change: WPA values are tiny compared to points (a single
  week's swing is usually well under ±0.3), so the value display needed
  3-decimal precision instead of the default 1 — same fix in
  `MatchupsPage.tsx`'s headline cards and `SuperlativeCard.tsx`'s trophy
  certificates, matching what the MVP Race chart's own tooltip already
  does for the same stat. Also added to `TrophyCasePage.tsx`'s season
  tally table/column order, which has its own explicit award allowlist.
- Verified live: real 2025 data showed sensible MVPs/LVPs (Derrick Henry,
  C.J. Stroud, Jonathan Taylor, Puka Nacua...) appearing correctly in
  both the headline row at the top of the Matchups page AND as a ribbon
  badge on the actual matchup card — same two places Projection Buster
  already shows, as asked. Confirmed back to 2017 (as far back as this
  app has real box-score data to compute WPA from at all) and a full
  rebuild of every season stayed clean.

## Fix: home-field bonus missing from the live running score (2026-09-14)

Tommy: "my team has only puka nacua who has played and scored 12 points,
and my team's points are 12, but should be 15 since I start the matchup
with 3 points right?"

- **Root cause**: `simulate.py`'s live matchup-card builder always added
  the home bonus to `home_projected` (the final projection) but
  deliberately left it out of `home_current` (the live running score) —
  reasoning at the time was that "current: 3.0" would look odd before
  anyone had scored. Tommy's real complaint shows why that reasoning was
  backwards: once real points ARE on the board, a home team's live score
  that's missing its own real, already-banked bonus just reads as wrong.
- **Caught in the same spot**: this league runs a bigger home-field bonus
  in the playoffs (5 points) than the regular season (3) — the matchup's
  own `is_playoff` flag was never checked here at all, so a playoff
  week's home team was always getting the smaller regular-season number.
- Verified against the real matchup Tommy described: Puka Nacua's real
  12 points, home team, now shows `home_current: 15.0` exactly. A full
  rebuild of every season came back clean.

## Fix: 2026 game logs missing from player cards (2026-09-14)

Tommy: "now that the 2026 season has started, can we add 2026 gamelogs
to the cards?"

- **Two stacked bugs, both from the same root cause this session kept
  running into**: the app's usual signal for "has this week happened"
  (`completed_weeks`/a matchup's real `winner`) needs EVERY game in a
  fantasy week fully decided, not just some of them — so for hours after
  real week 1 games had started, this season still read as having zero
  completed weeks.
  1. The player card's game log reads `matchups/week-N.json`, which (by
     design) only gets written once a week's fully decided — so it had
     nothing to show for the live week at all.
  2. Worse: `meta.json`'s `season_started` used the exact same
     all-decided check, so with real games actively being played, the
     season still read as NOT STARTED — hiding 2026 from the player
     card's own season picker entirely. Nobody could even get to the
     game log to find bug #1.
- **Fixes**: `season_started` now also turns `true` the moment
  `league.scoring_period_id > 0` (real games airing this week — same
  signal `parse.current_fantasy_week()` already trusts, just never
  reused here). `playerGameLog.ts` now falls back to `roster.json` for
  the one CURRENT week when the decided matchups file isn't there yet —
  that file rebuilds continuously all season regardless of whether the
  week's done. Needed one new field to make that work:
  `roster.json` player cards gained `week_actual` (real points scored so
  far this week) — existed internally already, just was never exposed on
  the card itself.
- Verified live end to end: 2026 now appears in the season picker,
  defaults to it, and Puka Nacua's real week 1 line (12 actual, 20.1
  projected, ice icon, "Remember the Process") shows up correctly while
  every other week still honestly reads "data not available." Full
  rebuild of every other season stayed clean — nobody's `season_started`
  flipped unexpectedly.

## Resolved: ESPN's live projection does NOT update mid-game (2026-09-13, real Sunday test)

Follow-up to the fix below — Tommy pushed back on how confident that
fix's own writeup was: "I think espn does offer live projections... espn
does live update the team's total projection." Fair catch at the time:
every comparison behind the original "confirmed live, does NOT move"
claim was really a BEFORE-kickoff vs. AFTER-the-game-ended pair, never
two snapshots both taken while a game was still genuinely in progress
with real time between them.

**Now actually tested, real Sunday, week 1 of 2026, 8 games in progress**:
pulled every rostered player's live ESPN numbers directly from the raw
`mMatchupScore`/`mScoreboard` API response (not through the app's own
cache), waited 13 real minutes while games kept being played, pulled the
exact same numbers again, and diffed. Result: **zero movement** in the
`statSourceId: 1` projected value for all 189 players compared — while
36 of those same players' real `actual` score changed in that same
window, several by double digits (e.g. Bijan Robinson 4 → 14 points,
Joe Burrow 0 → 4). The `projected` figure sat at the identical value to
7 decimal places before and after in every single case, regardless of
how much the player's real score moved.

**Conclusion, now confirmed rather than inferred**: ESPN's live
"projected" number is computed once — before kickoff — and then frozen;
it never reacts to what actually happens in the game, whether the game
is still being played or has ended. The original fix (trust the real
`actual` once a game is likely over, never blend in `projected`) was
right, and the same logic could safely apply earlier too, since
`projected` was never going to move regardless of game state. Not
changing the shipped behavior over this — the `pro_game_likely_over`
timing gate is still the correct "is this actually final" signal (a
frozen `projected` blended with a still-accumulating `actual` mid-game
is harmless, since `max(actual, projected)` just quietly defers to
`actual` once it overtakes the frozen number anyway) — this entry exists
to retire the open question with real evidence, not to prompt a change.

## Fix: on_fire/on_ice never triggered for a finished game (2026-09-11)

Same-day follow-up, caught by Tommy checking real results: "I'm seeing
Puka Nacua 8.1 points below projection, Devante Adams 8.8 points below,
Matthew stafford 13.1 points below, and AJ brown 9 points below and none
have an icon. All those games are finished."

- **Root cause**: yesterday's fix assumed ESPN's `projected` number for
  the current week keeps live-updating during a game (a reasonable read
  of what Tommy described, and what an earlier version of this app's own
  code/docs claimed). What's actually confirmed: Stafford's real final
  line — 2 actual points sitting right next to a `projected` of 17,
  identical to his pregame number — well AFTER his game had ended. Every
  comparison behind this was a before-kickoff-vs-after-the-game pair,
  never two snapshots both taken while a game was still genuinely live
  with real time between them, so "ESPN never updates this" is a
  narrower claim than it sounds — flagged as still-unverified above,
  revisit Sunday. What's certain regardless: the moment a game's over,
  blending in `projected` at all is wrong, since that number was — at
  minimum — stale by kickoff+4h in the one case actually checked. Every
  place computing "current best estimate" as `max(actual, projected)`
  was therefore permanently blending in a frozen, stale rosy number for
  anyone whose game was already over — real busts could never trigger
  the ice cube at all, since the frozen `projected` almost always sat
  above their real final score.
- **No real "game is final" flag exists in what this app fetches** — the
  one candidate, `statsOfficial` on the pro schedule, was confirmed
  still `false` for a game Tommy confirmed was already over, but `true`
  for every game in a season that ended months ago — it tracks OFFICIAL
  corrected stats posting, not the game ending. Fell back to a
  time-based guess instead: `parse.pro_game_likely_over()`, 4 hours from
  kickoff (generous — a real NFL game is essentially always decided well
  inside that, and calling a still-live game "over" too early would show
  a deflated score before it's actually final, worse than the reverse).
- Once a game's likely over, every place that used to blend
  `max(actual, projected)` now uses `actual` alone, full stop — the
  team's live projected score (`parse.optimal_week_projection`'s
  `_best_estimate()`), and on_fire/on_ice in all three spots that read
  it (`sim.json`'s live cards, `roster.json`, `matchups/week-N.json`'s
  rare edge case).
- Verified against the real players Tommy flagged: Stafford (2 actual vs.
  17.09 frozen projected, QB margin 9) now reads on_ice once his game's
  past the 4-hour mark, same for Nacua/Adams/Brown, without touching
  anyone whose game is still genuinely in progress.

## Refine: pregame projection pin locks 30 min before kickoff, not first sight (2026-09-11)

Same-day follow-up to the fix below. Tommy: "I wouldn't freeze the first
projection you see, I think you'd want to compare against the projection
closest to the game start. Like maybe freeze the pre game projection 30
minutes before that games kickoff or something." Real gap in the
original version: a build often runs for the first time days before
kickoff, so pinning right then could lock in a stale number and miss
real injury/inactive news that comes out closer to game time.

- New `parse.PREGAME_FREEZE_MINUTES` (30) and
  `parse.pregame_projection_locked(kickoff_ms, now)`: the pin now keeps
  copying the live ESPN number on every build until 30 minutes before
  that player's real kickoff (from `parse.pro_game_dates()`, already
  cached), then holds whatever it last recorded. A player whose kickoff
  time isn't known yet (bye week, schedule not published) never locks.
  Threaded through all three places that read/write the pin
  (`sim.json`'s live cards, `roster.json`, `matchups/week-N.json`'s rare
  edge case) — `parse.optimal_week_projection()`'s lineup entries also
  gained `pro_team_id` so the two downstream consumers that didn't
  already have it could look up kickoff time.
- Verified the boundary math directly (2 hours before: not locked; 31
  minutes before: not locked; 29 minutes before: locked; at and after
  kickoff: locked; unknown kickoff: never locked) before touching real
  data, then ran a real live build (in-progress week 1 games) and a full
  rebuild of every season — nothing broke, in-progress players' pins
  matched their already-locked pregame numbers as expected.

## Fix: live matchup scores/on_fire/on_ice broke the moment a game started (2026-09-10)

Tommy, two related bugs in the same message: "when a play is mid game,
their score will start at 0 and work upward... that means that for our
calculation of that team's projected score, it shouldn't consider that
player's projected score to be 0 the minute the game starts... ESPN does
live projections for players whose games are in progress. can we pull
those values and use them" — and "we shouldn't assign the ice indicator
to a player whose game just started and thus has few points... the time
to add the icons... is when that player's live projection exceeds their
pre-game projected by whatever amount we determined qualifies."

- **Root cause, confirmed live against real in-progress games (2026-09-10,
  week 1)**: `PlayerWeek.played` (and the equivalent flag everywhere a
  team's live projected score gets summed) flips `True` the INSTANT ESPN
  creates a real stat line for a player's game — which happens at
  kickoff, with `actual: 0.0`, before anything's happened. Every place
  that summed "actual if played else projected" was therefore dropping a
  player's ENTIRE pregame projection to 0 the second their game started,
  not just showing a genuinely low score once one existed. Separately
  confirmed live that ESPN's own `projected` field (`statSourceId: 1`)
  is NOT frozen at the pregame number the way this app's own code (and
  docs) assumed — it keeps live-updating for a game actually in
  progress, which is exactly the signal Tommy asked to use instead.
- **Team projected score**: `parse.optimal_week_projection()` (backs
  `sim.json`'s live matchup cards) now uses `max(actual, projected)` per
  played lineup member instead of `actual` alone — a new `_best_estimate()`
  helper, applied consistently everywhere that function needed "how good
  is this player right now" (filling a blank slot, the joke-lineup bench
  comparison, and the final team total).
- **on_fire/on_ice**: needed a real pre-game baseline, not just a
  different current-value formula — `parse.hot_cold_status()`'s "played"
  branch now compares that live-adjusted current estimate against a
  PINNED pre-game projection, not the live-updating one. The pin itself
  (`pregame_projected`, new field on `matchups/week-N.json`,
  `sim.json`'s live lineups, and `roster.json`'s player cards): captured
  the first time a player's projection is ever seen that week, then held
  forever after by reading it back from `sim.json`'s/`roster.json`'s own
  previous build — the committed output as durable memory across runs,
  same pattern `frozen_history.py`/`frozen_ownership.py` use for a
  different reason, so no new cache file was needed. Threaded through
  build.py -> `simulate.run()` / `roster_card.build_roster_cards()`.
- **A real bug caught mid-fix, not shipped**: the live-week pin was
  first wired to read back from `matchups/week-N.json`'s own previous
  build — wrong, since that file (by design) only ever gets written once
  a week is fully DECIDED, so during the actual live-game window it
  never exists yet and the "pin" would've silently re-seeded from
  today's live value on every single build, never actually holding
  still. Fixed by reading from `sim.json` instead, the one file that
  genuinely rebuilds throughout the live window. Caught by tracing where
  each file actually gets written, not just by the code looking right.
- **A second real bug, caught by a real offline rebuild crash**: the
  live-pinning branch wasn't gated to the app's actual current season —
  a fully-finished past season's `current_matchup_period` can coincidentally
  collide with one of ITS OWN real week numbers, wrongly triggering
  live-game logic (and crashing on 2017, which has no projection data at
  all — `TypeError` on `max(actual, None)`). Fixed by gating on `season
  == config.SEASON and not league.season_over`, and made the live
  estimate computation null-safe regardless.
- **Verified, not just plausible**: real in-progress week 1 build showed
  a team's `projected_final` no longer collapsing at kickoff; direct unit
  checks of `hot_cold_status()` confirmed all four real scenarios (just
  kicked off, live projection cratered, live projection surged, a mild
  move within margin) return the right icon; the pin was confirmed to
  hold still across two live rebuilds AND an intervening full offline
  rebuild of every other season; a full offline rebuild of every season
  came back byte-identical to before except for the new field.

## Players page: FP rank + KTC dynasty value, LM-Tools-gated (2026-09-09)

Tommy: "can we add their fantasy pros rank (rest of season or whatever
we're using for contending value) and KTC dynasty value to the table
when lm tools is activated?"

- **New `valuation.fantasypros_redraft_rank_by_name()`**: the RAW
  FantasyPros consensus redraft rank (1 = best), not the 0-9999-ish value
  `fantasypros_redraft_values_by_name()` already derives from it — same
  cached cheat-sheet fetch, no extra request. Tommy asked for the rank
  itself, not another rescaled number.
- **New `parse.ranks_by_pid()`**: name-resolved to player_id, same
  rostered+free-agent name universe `values_by_pid()` already covers.
  Missing entirely (never a fabricated `0`) for anyone outside
  FantasyPros' ranked universe — a rank of 0 isn't a real rank the way a
  value of 0 is a real (if low) value.
- **`player_pool.json`** gains `dynasty_value` (the same KTC number
  `player_values.json` already carries, just resolved for free agents
  too, not only current rosters) and `fp_rank` on every player.
- **`PlayersPage.tsx`**: two new columns, FP Rank and Dynasty, rendered
  only when `adminUnlocked` — same LM-Tools gate `RosterTable`'s
  FantasyPros projection column already uses (real market data, not core
  league content).
- Verified live with `adminUnlocked` toggled both ways: columns render
  with real, sane data when unlocked (Jahmyr Gibbs FP #2 / 9999 dynasty;
  Brandon Aubrey, a kicker, correctly shows "—" dynasty — outside KTC's
  ranked universe) and disappear entirely when locked. Full offline
  rebuild across every season clean. `tsc --noEmit` and production build
  both clean.

## Fix: `ownership.json` lost historical seasons to CI cache eviction (2026-09-09)

The flagged-but-deliberately-unfixed follow-up from the badges/h2h fix
below finally hit in the wild. Tommy: "the dropdown is showing the
option for all the years but the app is again only looking back to
2024ish for things like roster legends."

- **Root cause**: exactly what the follow-up predicted — `ownership.py`'s
  `build_ownership()` reads straight from `ingest/.cache/` per season
  (the same evictable GitHub Actions cache badges/h2h were fixed for),
  and `build.py`'s `all_seasons = cached_seasons()` only lists seasons
  whose cache dir still physically exists — an evicted 2017-2023 simply
  never gets iterated at all, silently dropping those seasons' whole
  contribution to `ownership.json` (career leaderboards, "Roster
  legends," the new "Franchise MVPs" leaderboard).
- **The harder design the follow-up flagged**: a player's ownership
  stint can start in one season and close in a later one (carried across
  the season loop in `open_stints`), so it can't freeze as an
  independent per-season fact the way one badge or h2h record can. New
  `ingest/frozen_ownership.py` freezes the FULL resumable state instead
  — every stint that closed during a season (a real delta) plus the
  `open_stints` dict as it stood at that exact moment — so a later run
  can replay a frozen season (extend `stints[]`, overwrite
  `open_stints`) and then resume the live computation from exactly
  where a fresh run would have left off, without ever touching that
  season's raw cache again. `build_ownership()` also now unions its
  `seasons` argument with whatever's already in the frozen ledger, so a
  frozen year gets replayed even when it's missing from `cached_seasons()`
  entirely (fully evicted).
- **Verified the actual failure mode, not just the diff**: after a full
  local rebuild froze all 9 real historical seasons (2017-2025, 2863
  total stints, matching the pre-fix count exactly), moved every
  2012-2025 raw cache directory out of `ingest/.cache/` entirely
  (simulating the real CI eviction) and rebuilt offline again —
  `ownership.json` came back with the exact same 2,863 stints and all 4
  leader categories identical once sorted (list ORDER differs run to
  run, a pre-existing, unrelated non-determinism from Python's randomized
  set-iteration order — the CONTENT is byte-identical), proving the
  replay path really doesn't need the evicted cache at all.

## New "Players" page: browse every rostered player + free agent (2026-09-09)

Tommy: "Can we add a tab... to just view the list of players? ESPN does
this well, I'd like to be able to view available players, players on
rosters, filter by a specific team, players by position, etc."

- **New raw fetch** (`fetch.fetch_free_agents_raw()`): ESPN's
  `kona_player_info` view, `FREEAGENT`/`WAIVERS` filter, capped at 3,000
  results (comfortably above the real ~850 fantasy-relevant free agents
  in a given week) — the one piece of data nothing else in this app had
  ever needed: everyone NOT on a roster. Rostered players needed no new
  fetch at all — `mRoster` (already cached for `roster.json`) already
  covers every team in the league, not just the user's own.
- **New `ingest/player_pool.py`**: merges both into one flat list —
  `{season}/player_pool.json`, current-season-only (same live-snapshot
  lifecycle as `roster.json`/`sim.json`, not a historical record).
  1,036 real players end to end on a live test build (183 rostered + 853
  free agents).
- **New `PlayersPage.tsx`**, top-level nav tab "Players" (between
  Matchups and the History dropdown, matching ESPN's own top-level tab
  placement Tommy already knows): search by name, filter by position or
  by team (including a "Free agents" pseudo-team), full column sorting —
  same headshot/player-card/team-link components every other player
  table in this app already uses.
- Verified live end to end, not just types: real search/position/team
  filters cross-checked together (e.g. searching "kelce" + TE filter
  correctly narrowed to exactly Travis Kelce), free-agent filter
  confirmed showing real unrostered players including D/ST logos,
  column-sort confirmed reordering correctly. `tsc --noEmit` and
  production build both clean.

## Fix: MVP Race Y-axis clipping a negative tick's minus sign (2026-09-08)

Follow-up to the screenshot fixes below, flagged as a known-but-unfixed
issue in that same report: a negative WPA tick (e.g. `-0.069`, whenever a
player's cumulative total dips below zero early in the season) rendered
as `.069` — the leading minus and zero clipped off by the chart's own
fixed-width Y-axis. Tommy: "Please fix the Y axis bug."

- **First fix attempt was itself wrong, caught before shipping**: sized
  the axis width from whichever of `domainMin`/`domainMax` had the larger
  numeric magnitude — backwards, since `-0.069` is a LONGER string (6
  characters) than `1.468` (5 characters) despite being the smaller
  number. Verified in-browser with a real negative-domain season (2025)
  that this still clipped (`textLeft < svgLeft` via direct
  `getBoundingClientRect()`, not just eyeballing it) before diagnosing
  the actual bug and fixing it for real: measure BOTH endpoints' real
  rendered width (canvas `measureText`, same approach the label-width fix
  already used) and take whichever is actually wider.
- Reverified the same way after the real fix: the "-0.069" tick's
  bounding box now sits safely inside the SVG's own left edge, and the
  full un-clipped string is present in the live DOM.

## WPA everywhere: playoffs included, My Team table, Franchise MVPs leaderboard (2026-09-08)

Same day as the WPA revision below. Tommy asked to see a real regular-
season-only vs. playoffs-included comparison before deciding: "Give me
the top 5 year by year from 2023-2025 as we have it now, side by side
with what those top 5s would look like if we included playoff
performances... I'm trying to decide if that adds to the feature or
detracts from it." After reviewing real numbers for all three seasons:
"I like including the playoffs. It's still basically the same list but
with minor changes for big playoff performances, which is a good thing.
Let's update to include it." Then, same message: "I want to update our my
team and franchise history pages — my team's current 'points over
projection' table should be swapped out for a WPA table, and franchise
history should have a leaderboard added for top WPA players across their
full careers on that franchise."

- **Playoffs folded into WPA everywhere it's computed**: `metrics.py`
  gained a new shared `weekly_wpa()` (the real per-player-week
  computation, `WINNERS_BRACKET`-only during any playoff week — same
  "still meaningfully playing" rule `ownership.py`'s `_meaningful_teams`
  already used) that `mvp_race_by_week()`, `build.py`'s per-team report,
  and `ownership.py`'s career stats all now share — one computation, read
  three ways, instead of three copies that could drift.
- **My Team page**: "Who contributed more than expected" (season actual
  vs. projected) replaced with "Who contributed the most win probability"
  — real cumulative WPA per started player this season, playoffs
  included. New `wpa_report[]` on `teams.json` (was `projection_report[]`).
- **Franchise page**: new "Franchise MVPs" leaderboard (career WPA,
  playoffs included) alongside the existing scorers/starters/busts/
  stashes leaderboards — sourced from a new `points_wpa` field on
  `ownership.json`'s stints, merged across a player's separate stints on
  the same franchise the same way every other career leaderboard already
  does (`careerStints()`).
- Verified: real 2023-2025 comparison run and shown to Tommy before
  building (playoffs move the needle for real playoff performances,
  never a one-way boost — a bad playoff week can pull a player's total
  DOWN, confirmed with Tyreek Hill's 2023 total actually dropping once
  playoffs were folded in). Full offline rebuild confirmed real,
  sensible output (2019's real top-5 WPA led by Christian McCaffrey's
  historic season, etc.) — `tsc --noEmit` and production build clean,
  browser-verified on both pages with real data.

## Screenshot fixes: MVP Race chart cut off, name truncation, label stacking (2026-09-08)

Same day, reported against a real screenshot Tommy took: "Screenshots
don't work fully yet. I think it's expanding the chart horizontally
successfully but taking the screenshot before the lines have a chance to
extend rightward. It's also important to me that there be enough room
for the names to be written out in full (no ellipses)... I also think the
vertical placement of the names can be refined slightly... Ideal would be
to optimize for average closeness to line end."

- **Root cause of the cut-off lines, found via a real before/after
  capture comparison, not guessed**: not (only) a resize-timing race —
  Recharts animates every `<Line>`/`<Area>` drawing in from zero length
  by default on mount/data-change (~1.5s), which was still mid-animation
  when the capture fired even after the chart's own resize had settled.
  Fixed at the source: every chart line in the app now sets
  `isAnimationActive={false}` (serves no purpose on a dashboard, and was
  actively breaking screenshot reliability). `useForceDesktopCapture` also
  swapped its flat 150ms guess for actually polling the rendered `<svg>`'s
  own `width` attribute against the container's real width, so a genuine
  resize delay still can't race the capture either.
- **Full names, never ellipsis-truncated**: the chart's right margin used
  to be a flat 108px guess. Now computed from the ACTUAL rendered pixel
  width of the 5 real names currently on the chart (`mvpTextWidth`, canvas
  `measureText`) — can't undershoot a long real name the way a fixed
  guess could, on mobile or desktop alike.
- **Label stacking optimizes for average closeness, not first-collision**:
  the old de-collision greedily pushed each label straight down past
  whichever one came before it, compounding every time the cluster got
  crowded. Replaced with isotonic regression (Pool Adjacent Violators) —
  the least-squares-optimal way to stack labels with a minimum gap while
  keeping the WHOLE cluster as close as possible to its real values,
  which can mean pulling an earlier label back UP, not just pushing later
  ones down. Tommy: "I would the bottom 4 of our 5 leaders to all be a
  little higher... Ideal would be to optimize for average closeness to
  line end" — exactly what this solves for.
- Verified against a real captured PNG, not just code review: before the
  fix, lines visibly stopped a few weeks in despite the axis already
  spanning the full season; after, they run the full real season. Full
  names confirmed present with no clipping via direct DOM measurement.

## MVP Race revision: points-over-projection → Win Probability Added, plus historical backfill (2026-09-08)

Same day as the original MVP Race ship below. Tommy's critique of the
original metric: "cumulative points over projection isn't necessarily the
clean, sole mark of an MVP... A player that is projected for 26 points
every week and scores 30 points every week is probably more of an mvp
than a player projected for 5 and scores 10 every week." Discussed
alternatives; landed on a positional-replacement-level baseline (VOR/WAR-
style — same bar for every player at a position, not each player's own
projection), then went further per Tommy's ask ("what really is valuable
from a player is how much win probability they contribute to a team over
the course of a season") to convert points-above-replacement into real
win probability added, reusing the app's own calibrated win-probability
model (`WIN_PROB_SIGMA`/`normal_cdf`, relocated from `simulate.py` into
`metrics.py` as the shared single source of truth).

- **Validated against real 2025 data before shipping**: Tommy asked to
  "run the numbers for last season and give me the top 10." First pass
  had a real sign-inversion bug — the away side's win probability was
  computed as the home team's and attributed to the away player with the
  sign flipped, crediting bad away-side performances as if they helped
  their own team. Produced an implausible top 10 (C.J. Stroud at #3
  despite two terrible away starts; Jahmyr Gibbs and Bijan Robinson
  missing entirely) — caught because Tommy's own memory of the season
  didn't match: "This doesn't pass the smell test at all... I'm shocked by
  these results honestly." Fixed by always computing "my score minus the
  opponent's score," never sign-flipped by home/away side. Reran and got
  a top 10 led by Christian McCaffrey that Tommy confirmed matched his own
  read of the season exactly.
- **Historical backfill**: the original version was gated current-season-
  only, copying `sim.json`'s convention without re-justifying it — but
  unlike `sim.json` (which needs today's live roster for its
  roster-strength nudge), MVP Race is built entirely from historical
  box-score data already cached back to 2017. Tommy: "add the data for
  whichever previous seasons we have enough [data] to actually include
  it." `build.py` now writes `mvp_race.json` for every season with real
  data, not just the current one. Verified via a full offline rebuild:
  2017–2025 all produced real leaderboards (2012–2016 correctly have
  none, same box-score-data gap as everywhere else in this app); spot-
  checked 2019's real output (led by Christian McCaffrey's historic 2019
  season) as a sanity check.
- `DATA.md`'s `mvp_race.json` section rewritten to document the new
  formula and gating. Browser-verified the chart renders correctly with
  real 2019 WPA data and correctly shows the "not enough of the season
  played yet" empty state for preseason 2026.

## MVP Race chart (2026-09-08)

Tommy: "let's add an 'MVP race' to the League tab right below the
division race tables that shows the top 5 players in cumulative points
over projection as a starter." Design was discussed before building —
offered a compact leaderboard table, a horizontal bar chart, a "race"
line chart (reusing the existing Bump Chart pattern), and a trophy-card
grid; Tommy picked the race chart with a refinement: "could we include,
say, the top 15 players on the line graph but only highlight the current
top 5 with names and headshots at the end of their line ... that way we
can see how they are tracking compared to the rest of the league."

- **New backend metric** (`metrics.mvp_race_by_week()`): cumulative
  points-over-projection for every genuinely STARTED appearance this
  regular season, tracked by real player identity (not fantasy team — a
  mid-season trade doesn't reset a player's line). Only counts a week
  ESPN actually published a projection for; K/D-ST excluded (same
  exclusion `redraft_lineup_value()` already applies — not a real "MVP"
  candidate). New `{season}/mvp_race.json`, current-season-only lifecycle
  (same "deleted once season_over" rule as sim.json).
- **New `MvpRaceChart`** (`HistoryCharts.tsx`): top 15 players shown as a
  muted "field" for context, top 5 given a real color each (new
  `CHART_QUALITATIVE` 5-color palette in `tokens.ts` — deliberately not
  this app's usual single-accent-vs-muted binary, since there's no one
  "mine" line here) plus a headshot+name label past the chart's right
  edge. Labels are a hand-computed absolutely-positioned HTML overlay
  (not Recharts' own `label` prop) — an explicit Y-domain keeps the
  overlay's pixel math in sync with what Recharts actually renders, with
  simple vertical de-collision for labels whose values are close
  together.
- Verified with real data, not just types: temporarily forced a REAL
  past season (2025) to render as-if-in-progress (never committed) to
  confirm the chart renders correctly end to end with genuine
  season-long data — real headshots, correct top-5 ranking/colors, no
  label overlap. Separately confirmed the real preseason (2026, 0 weeks
  played) and real past-season (file absent) paths both show the correct
  empty state. `tsc --noEmit` and production build both clean.

## Fix: refresh.yml broke entirely, depended on a secret that never existed (2026-09-02)

Tommy: "I got an email around 8:16 pm on September 2 that my refresh data
workflow failed." Every `refresh.yml` run since 18:11 UTC Sept 2 (right
after the earlier same-day fix below) had failed at the very first step.

- **Root cause**: that earlier fix switched `refresh.yml`'s checkout/push
  to authenticate with `secrets.WORKFLOW_PAT` instead of the default
  `GITHUB_TOKEN`, based on the (wrong, unverified) assumption that this
  secret already existed and worked — `update-refresh-schedule.yml`'s own
  header comment described it as already-set-up. It was never actually
  created ("we never made that"). Every run failed immediately with
  "Input required and not supplied: token" — worse than the original bug,
  since now the workflow couldn't even fetch/commit data at all, not just
  fail to trigger a redeploy. Confirmed the secret's absence predates this
  entirely: `update-refresh-schedule.yml` (the only other workflow that
  referenced it) had failed the identical way on its own first-ever run
  (2026-08-31) and nobody noticed, since it only runs weekly.
- **Real fix, not just restoring the secret**: `refresh.yml` no longer
  depends on any manually-created token at all. Reverted checkout to the
  plain default `GITHUB_TOKEN`, and added an explicit "Trigger deploy"
  step that dispatches `deploy-pages.yml` directly via the Actions API
  (`gh workflow run`, `actions: write` permission) instead of relying on
  a push to trigger it — `GITHUB_TOKEN` can dispatch a workflow run even
  though it can't trigger one via `on: push` (the original anti-recursion
  problem). Only fires when the commit step actually made a new commit
  (`steps.commit.outputs.changed`). No secret to create, expire, or
  forget renewing.
- Tommy created `WORKFLOW_PAT` anyway while this was being fixed (expires
  8/30/2027) — not needed by `refresh.yml` anymore, but it's exactly what
  `update-refresh-schedule.yml` has been missing since its first-ever run,
  so that workflow (regenerates the game-time refresh cron block weekly,
  currently 0-for-1 all-time) should now actually work. Worth a manual
  `workflow_dispatch` run to confirm rather than waiting for next Monday.
- YAML syntax verified with a real parser (pyyaml) before shipping, not
  just read back by eye.

## Roster strength never fades to zero + real "Game of the Week" (2026-09-02)

Two more follow-ups from Tommy, addressing real modeling gaps in the
playoff-odds explanation and the matchup-cards work above.

- **Roster strength no longer fully fades away** (`simulate.py`): Tommy
  — "there are many situations where even by week 8, a team that has
  scored less points on average should be considered the stronger team
  for the remainder of the season (for example, if one of their star
  players had been injured until week 8). the fantasy pros 'rest of
  season' player rankings will update throughout the year ... it won't
  be stuck as a pre-season prior, it updates." Real gap: the roster-
  strength nudge (`redraft_values`, refetched every ~12h all season —
  a genuinely live signal, not a frozen preseason snapshot) was only
  ever applied to the PRIOR side of the shrinkage blend, which fades to
  near-zero influence by design as real games accumulate (~73% real-
  results weight by week 8) — conflating "this input is stale" (never
  true here) with "real results should count for more" (true, and
  already handled elsewhere). Fixed by applying the nudge AFTER the
  results/prior blend at a weight that decays only down to
  `ROSTER_STRENGTH_FLOOR` (0.35), never to zero — verified the decay
  curve directly: by week 14 (~end of season) roster strength now
  retains ~46.5% of its full effect vs. ~17.6% under the old design
  (roughly 2.6x more persistent), while real results still dominate the
  blend outright. Preseason behavior (week 0) is bit-for-bit unchanged
  (`roster_influence` = 1 either way), so the existing calibration
  (best roster ~85-90% preseason odds, worst ~35-40%) still holds.
- **Game of the Week, actually calculated now**: Tommy — "should be
  calculated by some combination of strongest power rankings matchup,
  highest standings matchup, highest combined projected score that
  week, and how close the outcome of projected to be." Used to just be
  whichever game had the single biggest playoff-odds swing
  (`playoff_impact_score`). New `game_of_week_score` in `sim.json`
  (equal-weight average of all four factors Tommy named, each min-max
  normalized across just that week's games) — `this_week_matchups[]` is
  now sorted by this instead, so the frontend's existing "Game of the
  Week" headline (just `[0]`) picks it up with no frontend change
  needed. `playoff_impact_score` kept as a tiebreaker, and unchanged for
  the Playoff Stakes/Huge Swing badges. Browser-verified: the headline
  now names the real highest-composite-score matchup, not just whatever
  had the single biggest odds swing.
- Verified: `tsc --noEmit` clean, full local rebuild, sanity-checked the
  roster-influence decay curve numerically (0/3/5/8/14 games), and
  browser-confirmed the new Game of the Week pick.

## Power score on standings + joke-lineup detection + tag polish (2026-09-02)

Same-day follow-ups to the power score / matchup tag work above, all
from Tommy in one message plus a quick follow-up.

- **Power score added to `standings.json`** (and `standings_by_week.json`):
  `power_score` column, positioned right before All-Play (moved there per
  Tommy's follow-up; originally shipped right after Team). Only real for
  whichever season is `config.SEASON` right now — every other season
  (including every week of `standings_by_week.json`'s "as of week N"
  picker) gets `null`, since this is fundamentally a "right now" market
  snapshot, not something that ever existed historically. **Real bug
  caught in browser-verification before shipping**: the first version
  left `power_score` out of `standings_by_week.json`'s row-builder
  entirely, so a JS `undefined` (not `null`) reached
  `StandingsTable.tsx`'s `.toFixed(1)` call and crashed the whole "as of
  week N" picker — reproduced live (selecting "As of week 5" on a real
  past season threw `Cannot read properties of undefined`), fixed by
  writing `power_score: None` there too, re-verified crash-free.
- **Upset alert**: dropped the `< 0.5` upper cap on this-week win
  probability (Tommy: "power rankings underdog could even have a HIGHER
  than 50% chance to win, so it should be 40+ not just 40-50") — a
  clearly-worse roster that's actually favored this week is still an
  upset story. Also lowered `POWER_GAP_THRESHOLD` 15 → 10 per Tommy's
  follow-up.
- **Team name links app-wide** (`TeamLink.tsx`, used everywhere a team
  name renders as a link — matchup cards, standings, etc.) now go to
  that team's current-season page (`/team/:id`) instead of its
  cross-season franchise history page (`/franchise/:id`) — matching the
  Franchises nav menu's own pivot from 2026-09-01. The historical page
  is still one click away (MyTeamPage's "View full franchise history →").
- **Matchup tags shortened**: Tommy's follow-up — "no need to explain
  what they mean (maybe do so in a hover tooltip). Just put 'Upset
  Alert' or whatever the tag is." Every ribbon badge (must-win, clinch,
  playoff-stakes/huge-swing, upset alert) now shows a short label with
  the full explanation (percentages, thresholds, real numbers) moved
  into a hover `title` tooltip instead of being spelled out in the badge
  text itself.
- **Joke-lineup detection** (`parse.optimal_week_projection()`, new
  `JOKE_LINEUP_GAP`): the existing "blank slot gets auto-filled from the
  bench" system now also catches a REAL started player who hasn't played
  yet and projects (or, once their game's live, actually scored) at
  least 10 points below the best eligible bench alternative — a gap that
  large isn't a real start/sit decision, it's a stale preseason/practice
  lineup. Real case that prompted this (Tommy): a team started Tank Dell
  (projected 0.0) over a benched A.J. Brown (14.02) and Omar Cooper Jr.
  (5.04) over a benched Jahmyr Gibbs (21.0). Deliberately a large
  absolute-point gap only, no relative/percentile threshold, so an
  ordinary "I think this guy scores more than the model thinks" call
  (Tommy: "sometimes a team owner genuinely believes a player projected
  for a little less will score more") is never touched. Each swapped
  lineup entry carries `assumed_start`/`replaced_name` so the matchup
  card shows it transparently (🎭 icon, hover tooltip naming who got
  replaced) rather than silently overriding a real decision. Verified
  live against the real case: A.J. Brown/De'Von Achane correctly swapped
  in for Tank Dell/Omar Cooper Jr. on the actual matchup card, plus 3
  more real swaps caught league-wide the same run.
- Verified: `tsc --noEmit` clean, production build clean, full local
  rebuild, and browser-verified every change above end to end (including
  deliberately reproducing and then re-verifying the standings_by_week
  crash).
- **Matchup card tag row, follow-up**: Tommy — "put the matchup tags on
  the same line as the week 1 marker so the rest of the content stays
  vertically level with other matchup cards whether there's a tag or
  not." The ribbon badges (`MatchupFlags`) used to render in their own
  block below the "Week N" label, adding real height only on cards that
  had a tag — a two-up row of cards misaligned below that point whenever
  one card had a tag and its neighbor didn't. New `.mu-card-head` flex
  row holds both the label and the tags on one line
  (`justify-content: space-between`, wraps to a second line only if
  there's genuinely no room), so a tagged and untagged card's team
  rows/scores/lineups line up again. Browser-verified side by side.

## All-in-one power score (1-100) + matchup card tag redesign (2026-09-02)

Tommy: "I want us to develop an all-in-one power ranking metric. I think
this is essentially our 'contending value' score? ... I want to convert
it to a roughly 1-100 scale." Confirmed via AskUserQuestion: yes, and
specifically the redraft-market roster-value signal (`contending_value`
/ `redraft_lineup_value`) — not the separate, already-existing weekly
`power.json` (all-play win% + points-for + trend + roster blend), which
Tommy was pointed to as an alternative and explicitly declined in favor
of the market-value signal he'd already correctly identified as a real
playoff-odds input.

- **New `metrics.power_score_1_100()`**: rescales `redraft_lineup_value()`'s
  raw dollar figure onto 1-100 via FIXED anchors (`POWER_SCORE_FLOOR_VALUE`
  35,000 → 1, `POWER_SCORE_CEILING_VALUE` 75,000 → 100, clipped) — same
  "pegged to today's valuation scale, not a league-relative min-max"
  philosophy `spectrum.py`'s Contending/Rebuilding labels already use, so
  an average roster reads near 50 instead of the field always spanning
  the full 1-100 range regardless of how close the league actually is.
  Real current spread: 30.0-74.5 across the 10 teams (2026 preseason).
- **`simulate.py` refactor**: extracted `_roster_values()` (the roster-
  value computation `roster_strength_prior_shift()` used to do inline)
  so `run()` computes it once and feeds BOTH the existing playoff-odds
  prior shift AND the new `power_score` field on every team in
  `sim.json` — one shared reading of "how strong is this roster," not
  two independently-drifting copies. Also added to `spectrum.json`
  alongside the existing `contending_value` for consistency.
- **Matchup card tags, redesigned**:
  - *Playoff stakes / huge swing* moved from a full-width banner (shown
    on every card, even a "Low stakes" line) to a ribbon badge alongside
    must-win/clinch/upset-alert — AND gated to `matchup_period >=
    ceil(reg_season_weeks / 2)`. Tommy: "do week 1 games really have
    much playoff stakes? it currently applies to every week 1 matchup" —
    real bug: the raw swing score fires easily early in the season
    because the Monte Carlo sim is maximally uncertain then (nothing's
    decided yet), which isn't the same thing as real stakes. Verified
    live: a real preseason week 1 matchup that would have shown
    "Playoff stakes" under the old always-on logic now shows nothing.
  - *Upset alert* redesigned around the new power_score. Tommy: "Right
    now it just tracks which underdogs have the highest probability of
    winning. But that just indicates that they're less of an underdog...
    the better approach would be to compare the two teams' power
    rankings scores and see which teams that are reasonably large
    underdogs by that measure have a 40%+ chance to win." Implemented
    exactly that: needs a real power_score gap (`POWER_GAP_THRESHOLD`,
    15 points — a meaningful chunk of the real ~30-75 observed spread)
    AND a live this-week win probability of 40-50% (`UPSET_WIN_PROB_
    THRESHOLD`) — a genuinely worse roster that still has a real shot
    at this specific game, not just whichever underdog happens to be
    closest to a coin flip.
  - Confirmed the complete current tag set for Tommy's "what are our
    other tags?" question: must-win (elimination), clinches-with-a-win,
    upset alert, and playoff-stakes/huge-swing — no others exist on
    matchup cards.
- Verified: `npx tsc --noEmit` clean, production `pnpm build` clean, a
  full local rebuild wired `power_score` through to both `sim.json` and
  `spectrum.json` correctly (spot-checked against each other — same
  number per team in both files), and the browser-verified week 1
  matchup card correctly shows no playoff-stakes badge under the new
  gate.

## Fix: badges/h2h lost historical seasons to CI cache eviction (2026-09-02)

Tommy caught it live, right after the deploy-trigger fix above finally
let him see real CI-refreshed data for the first time: "My Team and
Franchise History pages only show 1-2 badges per team. my own team for
example only shows one icon for my 2025 championship whereas there were
a bunch previously." Real, longstanding bug — traced back to the day
after the historical backfill shipped, just never visible until now.

- **Root cause**: `badges.json`, `h2h.json`, and `ownership.json` are
  all built by re-reading `ingest/.cache/` (raw ESPN API responses) —
  a GitHub Actions cache, evictable (7-day-unused, 10GB repo-wide cap).
  `seasons.json` hit this exact failure mode once already (2026-08-29,
  shrank from 15 real seasons to 3) and got fixed by reading from the
  committed, self-healing per-season JSON instead of the raw cache —
  but that fix was deliberately NOT applied to badges/h2h/ownership at
  the time, on the reasoning "badges/h2h aggregation genuinely needs a
  fresh cache-backed parse.load_league() per season." That stopped being
  true the moment (2026-08-31) the historical-backfill loop started
  skipping any already-built year regardless of whether its raw cache
  was still intact, to stop wasteful re-fetching/429 flooding — from
  then on, an evicted-and-never-refetched year's badges/h2h contribution
  had no way to ever come back. Confirmed by walking the commit history:
  badges.json had 16 badges for team 10 right after the historical
  backfill shipped (2026-08-25); the very next automated CI refresh
  (2026-08-26) already showed the reduced set (1 badge) that persisted
  in every refresh since — invisible until today's separate deploy-
  trigger fix finally let a real CI refresh reach the live site.
- **Fix**: new `ingest/frozen_history.py` — a committed, versioned
  snapshot (`ingest/frozen_history.json`) of each truly-finished past
  season's (`season_over`, and not the current live `config.SEASON`)
  badge and head-to-head contribution. `build_badges()`/`_all_time_h2h()`
  now replay a season from this snapshot when one exists, instead of
  reloading its raw ESPN cache — so once a season is frozen, it's frozen
  forever; no future run ever needs that season's cache again to
  reproduce it. The historical-backfill loop's already_built skip now
  also requires already_frozen, so an evicted-but-unfrozen season still
  gets refetched (once, ever) instead of silently staying broken.
  `ownership.json` has the same underlying exposure but doesn't
  decompose into independent per-season snapshots as cleanly (a
  player's ownership stint can span a season boundary) — not fixed
  here, flagged below as a follow-up.
- **Verified locally, not just by the diff**: full offline rebuild
  restored team 10 to 16 badges / team 5 to 9 (both 0 before), h2h to
  all 45 real team-pair records. Then simulated the actual CI failure
  mode directly — moved every 2012-2025 raw cache directory out of
  `ingest/.cache/` entirely and rebuilt offline again: badges and h2h
  came back byte-for-byte the same (16/9/45), proving the replay path
  really doesn't touch the evicted cache at all, not just that it
  happens to still be warm locally.

### Follow-up: `ownership.json` has the same cache-eviction exposure — FIXED 2026-09-09

Was exactly the gap flagged here; see "Fix: `ownership.json` lost
historical seasons to CI cache eviction (2026-09-09)" near the top of
this file for what shipped (`ingest/frozen_ownership.py`).

## Fix: the live site had been stuck one refresh behind, always (2026-09-02)

Tommy caught it live: "localhost version is showing the full projections,
just not the github page" — right after the FantasyPros fix above had
already gone out in a real data refresh. Turned out to be a much bigger,
pre-existing bug, not anything specific to that fix.

- **Root cause**: `refresh.yml` (the data-refresh workflow, runs every
  6h+ during the season) commits and pushes its data changes using the
  default `GITHUB_TOKEN`. GitHub deliberately does not let a push
  authenticated with the default `GITHUB_TOKEN` trigger other workflows'
  `on: push` — an anti-recursion safeguard — so every one of those pushes
  silently failed to fire `deploy-pages.yml`. Confirmed directly against
  the Actions history: 72/72 "Refresh league data" runs, zero matching
  "Deploy to GitHub Pages" runs. The live site only ever redeployed on a
  real code push (a Claude Code commit), and sat on whatever data existed
  at that moment until the next one — potentially many refresh cycles
  behind, worst case during an active game window (every 15 min) with no
  code push for days.
- **Fix**: `refresh.yml` now checks out and pushes with `WORKFLOW_PAT` (a
  real PAT, already a repo secret and already used by
  `update-refresh-schedule.yml` for the identical reason) instead of the
  default `GITHUB_TOKEN` — same one-line pattern that workflow already
  established. A push authenticated as a real token isn't subject to the
  anti-recursion rule, so it correctly triggers `deploy-pages.yml` same
  as any human push would.
- **Not yet verified against a real post-fix refresh run** — the next
  scheduled `refresh.yml` run (every-6h fallback, since no game window is
  active this week) should be the first real test; confirm a matching
  "Deploy to GitHub Pages" run appears right after it, and that the live
  site's `roster.json` `generated_at` matches the refresh's own instead
  of lagging behind it.

## Fix: FantasyPros WR/K/D-ST projections were silently stuck at 0% (2026-09-02)

Tommy caught it live: "I'm starting to see the fantasy pros projections
population now but only a handful of them." Real bug, confirmed and fixed.

- **What was actually happening**: league-wide match rate was 88/180
  (49%), but broken down by position it was a clean cliff, not scattered
  gaps — QB 21/21, RB 48/48, TE 19/19 (100% each) vs. WR 0/70, K 0/10,
  D/ST 0/12 (0% each). On Tommy's own team every RB/QB/TE had a
  projection and every WR (including Justin Jefferson) had none.
- **Root cause**: `fp_projections.py`'s `_fetch_all()` iterates
  `ids_by_position.items()`, issuing one FantasyPros API call per <=10-id
  chunk. FantasyPros' daily quota (or a burst rate limit) was running out
  partway through that iteration — the chunks for whichever positions
  came first (QB/RB/TE) succeeded, the rest (WR/K/D-ST) all failed and
  were silently dropped by the per-chunk try/except. The real bug: the
  cache was one blob with a single `fetched_at` timestamp for the WHOLE
  fetch, so that partial result got written to disk and treated as fully
  fresh for the next `MIN_REFETCH_INTERVAL` (12h) — nothing distinguished
  "this position failed" from "these players just have no projection,"
  so WR/K/D-ST stayed silently blank until the whole cache aged out, with
  no guarantee the retry wouldn't just fail on a different set of
  positions depending on where the quota ran out that time.
- **Fix**: restructured the cache to track freshness per POSITION —
  `{"positions": {"QB": {"fetched_at": ..., "points": {...}}, "RB": {...},
  ...}}` instead of one blob. `_fetch_position()` now fetches all of one
  position's chunks and raises if any fail, so the caller only stamps
  that position's cache entry on a real, complete success; a position
  that fails keeps whatever it had before (stale-but-real beats nothing)
  and is retried in full on the very next build — no fixed wait, and
  positions that already succeeded aren't wastefully refetched either
  (skipped once fresh, freeing quota for whatever's still missing).
  Self-correcting regardless of iteration order: whichever positions
  failed last time get first crack at the budget next time, since the
  ones that succeeded are now skipped for free.
- **Verified live, not just by the diff**: ran a real build twice in a
  row. First run: `RB (48/48)`, `TE (19/19)`, `QB (21/21)`, `WR (66/69)`,
  `K (10/10)`, `DST (12/12)` — all six positions fetched fresh in one
  run, league-wide match rate 88/180 → 176/180 (98%, matching the
  crosswalk's own 179/180 ceiling — the 4 remaining misses are real
  crosswalk gaps, not projection gaps). Second run: zero fetch calls
  logged, all six positions correctly reused from the now-per-position
  cache, same 176/180 result.

## Fix: draft grades' historical pricing was silently never running (2026-09-02)

Tommy caught it live: 2024's draft board showed Raheem Mostert at 0
value, despite the real historical archive clearly having a real value
for him around the 2024 draft. Real bug, confirmed and fixed.

- **Root cause**: `build.py`'s per-season historical-overlay loop
  (added in the "Real historical KTC values" work, 2026-08-31) read
  `p.get("player")` for each drafted pick — but `parse.load_manual_draft()`'s
  pick dicts carry the name under `player_name_raw`, not `player`. That
  key never existed, so `name` was always `None`, the loop's `if not
  name: continue` fired on literally every pick, and
  `season_dynasty_values` never actually got a single historical value
  overlaid — for EVERY season, since the feature shipped. It silently
  fell back to today's live `dynasty_values` dict for every single
  drafted player the whole time.
- **Why Mostert specifically surfaced it, and why it wasn't 100%
  invisible**: his real value on the actual 2024-08-20 draft date
  (3413, confirmed directly against the archive) is high enough to
  matter, but by TODAY he's fallen off KTC's live rankings entirely —
  not in `dynasty_values` at all, so the live-value fallback's
  `.get(name, 0)` produced a real, visible 0 instead of a merely-wrong-
  but-plausible-looking number. Most other players' live and historical
  values were probably close enough in the same ballpark to not look
  obviously broken at a glance — this bug was real for every draft,
  just not always this visible.
- **Fix**: read `player_name_raw` instead. One-line root cause, but
  verified properly rather than trusting the diff: rebuilt every
  season with a manual draft (2024/2025/2026) and checked the real
  zero-value rate before/after — 2024 dropped from a real player
  showing 0 to 2/35 zero-value picks (both D/ST, the documented,
  correct "outside the market's ranked universe" case), 2025 same
  pattern (2 D/ST), 2026 down to a single genuinely-unranked deep pick
  (confirmed directly against the archive, not just assumed). Spot-
  checked several other real players' values changed too (a Marvin
  Harrison Jr./Malik Nabers/etc. first-round class now prices at real
  2024 draft-day numbers, not today's).
- No frontend changes needed — this was purely a backend data-pricing
  bug, not a display bug.

## Playoff probability by week + Franchises nav pivot (2026-09-01)

Three related changes: the My Team "regret chart" (cumulative bench points
lost) wasn't interesting — replaced with a real playoff-probability-by-week
trend for the CURRENT season only (past seasons keep the regret chart,
unbackfillable — see below); the League page gets the same trend overlaid
across all 10 teams; the header's "Franchises" menu now links to a team's
CURRENT-SEASON page instead of their historical career page (one click
away from there instead).

- **Key finding that made this cheap to build**: `ingest/simulate.py`'s
  whole Monte Carlo engine never trusts `league.current_matchup_period` —
  every "how much of the season has happened" signal comes from inspecting
  `league.weeks`/`full_schedule` directly. So the real, existing engine
  could be reused completely unmodified for "odds as of week N": new
  `_league_as_of_week()` shallow-copies the league with `weeks` filtered
  `<= N` and any later `full_schedule` entry forced back to
  `winner: "UNDECIDED"`, same truncate-by-`matchup_period` idea
  `metrics.standings_by_week()` already established for the analogous
  "standings as of week N" feature.
- New `simulate.playoff_pct_by_week()`: `{week: {team_id: pct}}` for every
  completed regular-season week. Expensive (a full 10,000-sim run per
  week), so incrementally cached — a week already in the previous build's
  own `sim_by_week.json` is reused as-is UNLESS it's the single most-
  recently-completed one, same "completed weeks are immutable, only the
  current one refreshes" convention `fetch.py`'s box-score fetching
  already follows. Verified live: a cold run across a real 14-week season
  took ~23s, a cached rerun (only the latest week recomputed) took ~1s.
- New `{season}/sim_by_week.json` (`build.py`, same file-lifecycle rule as
  `sim.json` — actively deleted, not skipped, the moment `season_over`
  flips true). One accepted simplification, documented in `DATA.md`:
  `roster_strength_prior_shift()` always reads TODAY's live roster, not
  week N's, so a reconstructed past week's roster-quality nudge isn't
  perfectly period-accurate — only matters around a since-happened trade,
  before real results dominate the model.
- **Verified the engine's correctness against real history, not just
  code review**: ran it against the real, completed 2025 season
  (temporarily patched in-memory to look "in progress" for testing only,
  never shipped) — the real 2025 champion's odds climbed to 100% by week
  10 and held; the team that actually finished 2-12 faded to 0% by week
  12. Exactly the shape a correct model should produce.
- New `PlayoffOddsChart` (`HistoryCharts.tsx`), structurally identical to
  the existing `BumpChart`/`PointsPaceChart` (your team in accent,
  everyone else muted) except its rows come straight from the new
  backend file rather than being reconstructed client-side — playoff odds
  genuinely need the ingest-side simulation, unlike standings/scoring
  pace. Takes `onlyTeamId`/`accentTeamId` so My Team's single-line version
  and the League page's full 10-team overlay share one component.
- `LeaguePage.tsx`: new "Playoff odds by week" section, same
  `ScreenshotButton`/`useForceDesktopCapture` pattern as every other chart
  on the page. `MyTeamPage.tsx`: swaps to the new chart only when
  `!meta.season_over`; a past season's page is byte-for-byte unchanged
  (still the regret chart).
- **Nav pivot**: new `team/:teamId` route (`App.tsx`) renders the same
  `MyTeamPage` — confirmed via exploration that every one of its data
  fetches is already season-keyed with the specific team's slice picked
  out client-side, so this needed zero new data fetches, just resolving
  `teamId` from the route param (falling back to the global `myTeamId` on
  the plain `/team` route, which keeps its exact original behavior) and
  swapping about a dozen `myTeamId` references. New "Team not found" state
  for a bogus id, distinct from the existing "pick your team" empty state.
  `Layout.tsx`'s Franchises dropdown now points at `/team/{id}`; the
  existing "View full franchise history →" link (already on the page)
  generalized to the resolved `teamId` — that's the click-through back to
  `/franchise/:teamId`.
- Verified live: Franchises menu correctly lands on another team's
  current-season page without touching the globally-selected team
  selector (confirmed the header dropdown still reads the original team
  after navigating); the "View full franchise history" link resolves to
  the right team; `/team/999` (bogus id) shows "Team not found" instead of
  crashing; `/team` (no param) is unchanged. New chart verified visually
  with real data (temporary test data generated the same way the engine
  was verified above, removed before shipping — 2026 itself has zero
  completed weeks yet this preseason, so nothing to show live there until
  real games are played): 10 lines rendered, the selected team correctly
  accent-colored, real non-trivial week-to-week variation in the path
  data. `npx tsc --noEmit` and production build both clean, no console
  errors.

## Real historical KTC values for trade & draft grades (2026-08-31)

Tommy found a real resource: a community-maintained Google Sheet
(gid `699541356`, "1QB Historical Data" tab) snapshotting KTC's full 1QB
dynasty rankings once a day since 2020-04-01 — confirmed live, 2,344 rows,
~464 named players plus 37 draft-pick columns already shaped like KTC's
live Early/Mid/Late round-tier format. Used it to fix a real accuracy gap:
trade grades and draft grades were both pricing every asset at TODAY's
value, not what it was actually worth when the transaction happened.

- **New `ingest/ktc_history.py`**: one-time fetch of the archive's CSV
  export (public, no auth), cached forever
  (`ingest/.cache/ktc_history/1qb-daily.json`, gitignored like every other
  raw fetch cache — re-fetching costs nothing if a CI cache eviction ever
  loses it, since it's the same immutable historical rows either way, so no
  special persistence handling needed beyond the existing `actions/cache`).
  `value_on_date(name, date)` and `pick_value_on_date(pick_year, round,
  round_pick, date)` / `pick_round_average_on_date(pick_year, round, date)`
  — the pick functions reuse `valuation.py`'s existing
  `_TIER_ANCHOR_SLOT`/`_interpolate_round()` interpolation math directly
  rather than reimplementing it, since the archive's columns are already
  shaped exactly like KTC's live fetch. Missing means missing everywhere
  (a player/pick not in the archive, or a date outside its range, returns
  `None` — never fabricated).
- **Real bug caught during verification, not shipped**: the first pass
  derived a traded pick's draft-class YEAR from the trade's own date
  instead of the pick's own designated year (e.g. a "2026 1st" traded in
  November 2025 needs the 2026 columns, not 2025's) — every future-year
  pick in a real trade silently came back `unavailable` even though the
  archive plainly had the data, because it was reading a column that never
  existed ("2025 Early 1st" instead of "2026 Early 1st"). Caught by
  actually cross-checking real trades from `manual_trades.json` against the
  archive by hand rather than trusting the code path looked right — fixed
  by threading the pick's own year through as a real, separate parameter
  from the lookup date everywhere. `unavailable` count dropped from 22 to
  18 assets after the fix, and every remaining one was confirmed
  individually legitimate (a genuinely unranked recent rookie, or a
  2-years-out pick the archive has no data for that far ahead yet).
- **Trade grading** (`trade_grades.py`): every asset is now priced fresh on
  every build from the trade's real `date`, never stored/frozen.
  Retired the earlier "freeze market value at submission time"
  mechanism entirely (`trade_tool.py cmd_submit` no longer computes or
  writes a `value` at all) — a trade from years ago is now priced as of
  its own real date, not whenever it happened to get typed into this tool
  (or, for the 22 trades that predated that mechanism, the single
  2026-08-25 backfill date regardless of when they actually happened).
  `value_source` simplified from `"snapshot"/"current_fallback"/
  "unavailable"` to `"historical"/"unavailable"`; `uses_current_value_fallback`
  removed from the schema entirely (nothing "falls back to current" for
  trades anymore — genuinely missing data is just `unavailable`).
- **Draft grading** (`build.py`'s `compute_draft()` call site): reverses an
  earlier, deliberate design choice — `valuation.py`'s docstring explicitly
  said draft grading should use "today's" value on purpose (within-class
  normalization already handles cross-season fairness, hindsight from a
  bust/breakout isn't real draft skill). Confirmed directly with Tommy
  before touching it: he explicitly wants real draft-day values instead,
  since that measures a genuinely different, also-legitimate question
  ("was this a smart pick given what was knowable then" vs. "how good does
  this asset look today"). Manual draft CSVs have no per-pick date at all
  (round/pick/team/player only) — checked git blame on all three
  `manual_draft/*.csv` files first (all added within the same two-week
  window in one bulk-import session, so not a usable signal either) — uses
  a single documented proxy date per season instead (`DRAFT_DATE_PROXY_MD =
  "08-20"`, Tommy's explicit choice over digging up exact dates, since a
  whole rookie draft happens in one sitting). Falls back to the existing
  live/static curve per-player or per-round wherever the historical archive
  has no data for that specific season's proxy date.
- Updated `DATA.md`'s `trades.json` and `{season}/draft.json` contract
  sections, and `valuation.py`'s module docstring (which used to document
  the now-reversed "draft grading is deliberately not season-scoped"
  reasoning as current fact).
- Verified end-to-end: ran a full offline rebuild across all 15 seasons —
  clean, no crashes. Spot-checked real trades from `manual_trades.json`
  against the archive by hand (this is what caught the year-derivation
  bug above); confirmed 2025's draft class now prices e.g. Ashton Jeanty
  (the real 2025 1.01) at his real 2025-08-20 value rather than today's,
  and confirmed the historical pick curve genuinely differs from the live
  one at the same round/pick (not silently still reading the live curve).
  `npx tsc --noEmit` clean.

## FantasyPros weekly projections on the My Team roster (2026-08-31)

Tommy got a FantasyPros API key (free tier, 50 requests/day) and wanted
weekly projections shown next to ESPN's own on the My Team roster,
LM-Tools-gated.

- **The free tier hard-caps every browse-style response at 10 players,
  no matter what** — confirmed live by downloading and reading the raw
  OpenAPI spec (no `limit`/`page`/`offset` param exists at all) and by
  testing `limit`/`page`/`offset` anyway (identical 10 players back
  every time). The response payload itself self-labels this:
  `{"limit":10,"public_api_limited":true,"tier":"free"}`. Talked
  through the implications with Tommy directly before building around
  it — his read: 10-per-call plus 50-calls/day explicitly implies up to
  500 players/day is within the API's own stated rules, not a
  workaround of them, and chunking requests to use exactly that is
  legitimate. Confirmed technically too: an explicit
  `players=<id1>:<id2>:...` request for specific FantasyPros ids (not a
  broad position browse) DOES return real, non-fabricated data for
  players outside the top-10 — tested live with Brock Purdy and Kyler
  Murray, both well outside any top-10-by-position list, both came back
  with real projections.
- **Getting from an ESPN player to a FantasyPros id doesn't cost
  anything against the 50/day budget**: new
  `valuation.fantasypros_player_ids_by_name()` reuses the SAME free,
  uncapped HTML-scrape cheat-sheet fetch `fantasypros_redraft_values_by_name()`
  already makes every build for the redraft valuation feature (~517
  players, every position including all 32 D/ST, real numeric FantasyPros
  `player_id` per entry) — zero extra requests against the rate-limited
  API.
- New `ingest/fp_projections.py`: crosswalks this season's actually-
  rostered ESPN players (NOT the ~2,600-player global name pool —
  found and fixed a real bug where the first pass matched against that
  instead, tripling the real chunk count for names that could never
  appear on a roster card) against FantasyPros ids by name, with a
  from-scratch D/ST nickname matcher (ESPN: "Jaguars D/ST", FantasyPros:
  "Jacksonville Jaguars" — matches on the last real word once the D/ST
  marker is stripped, no hardcoded team table needed since every current
  NFL nickname is one word). Chunks the matched ids into <=10-id
  `players=` requests per position, one real API call per chunk — a
  10-team league's ~180 rostered players is ~19 calls, comfortably
  inside the 50/day cap even cached at a 12h refetch interval (same
  convention `valuation.py` already uses). Per-chunk failure handling
  (one bad chunk doesn't cost every other chunk's results) plus a
  `MAX_CALLS_PER_FETCH=45` hard ceiling regardless of how large the
  matched-id set ever gets.
- New `fp_projection` field on every `roster.json` player card
  (`DATA.md` updated). `RosterTable.tsx`: new "FP" column, rendered
  (header and cells) only when `adminUnlocked` — verified live both
  ways, present when LM Tools is unlocked, completely absent from the
  DOM when it's locked.
- `FANTASYPROS_API_KEY` added to `.env` (gitignored, mirrors
  `ESPN_S2`/`SWID`'s existing convention) and to `refresh.yml` as a new
  repository secret reference — **Tommy still needs to add the actual
  secret value in GitHub's repo settings himself**, same as he did for
  `ESPN_S2`/`SWID` originally; no `gh` CLI available in this
  environment to do it directly.
- Verified the crosswalk end-to-end offline (no live calls needed):
  178/179 rostered players matched a real FantasyPros id, the one miss
  being a genuinely deep bench player FantasyPros' own ~517-player
  universe doesn't cover. Ran a full offline rebuild across all 15
  seasons to confirm zero regressions (every unrelated file changed
  only its `generated_at` timestamp) and a live single-season rebuild
  end-to-end with no crashes.
- **Known limitation, not yet resolved**: real live-fetched projection
  numbers aren't in production yet — this session's own testing (many
  manual API calls made while diagnosing the 10-result cap and proving
  the chunking workaround) used up today's real 50-request daily quota
  before the actual roster fetch could complete, so `roster.json`
  currently ships with every `fp_projection` still `null`. The code
  path itself is proven correct (crosswalk + a handful of live
  `players=` calls both confirmed working before quota ran out) — this
  self-heals on the next scheduled CI run once FantasyPros' daily quota
  resets, no code change needed, but real numbers won't appear on the
  live site until that happens (and until the GitHub secret above is
  actually set).

## Standings table: "as of week N" picker (2026-08-29)

Tommy's follow-up to the playoff-finish standings change: "Implement the
as-of standings for any seasons where we can actually compute them" —
the week-picker idea he'd floated and deliberately deferred earlier.
Answer: every season with real schedule data can compute this (2012
on) — box-score-dependent columns just degrade gracefully per-season,
same fallback the season-total numbers already use.

- New `metrics.standings_by_week()`: for every completed regular-season
  week, recomputes the exact same shape `standings.json`'s rows use —
  record/PF/PA/division standing/streak/all-play/luck (pure
  schedule-derived, works for every season on file) plus
  lineup/optimal/coach/bench-lost/consistency (reuses
  `compute_all_play()`'s and `compute_coach()`'s own per-week
  breakdowns, cumulative-summed through week N, rather than
  recomputing optimal lineups per snapshot — those come back `None`
  for a week/season with no box-score cache, exactly like the existing
  season-end fallback). No playoff-adjusted `standing_rank` here —
  every snapshot is a regular-season week, so applies the same real
  tiebreak `division_race()` uses (wins → H2H → PF), league-wide.
- Refactored `division_race()`'s internal tiebreak/ranking logic into
  two shared helpers (`_tiebreak_order`, `_rank_with_cutoff`) so
  `standings_by_week()` could reuse the exact same real tiebreak
  math for its own division-rank and league-wide Rank column, instead
  of a second, drifting copy of the logic. Verified this refactor was
  a pure no-op: diffed the full rebuild, every `standings.json`
  (division_race's actual output) changed only its `generated_at`
  timestamp, byte-identical otherwise.
- New `{season}/standings_by_week.json`: `{generated_at, weeks: {"1":
  [...rows], "7": [...], ...}}`, one entry per completed regular-season
  week. `DATA.md` + `types/data.ts` (`StandingsByWeek`) updated
  alongside.
- **Real bug found and fixed during verification, not just eyeballed**:
  the first pass folded ties into `wins`/`losses` as 0.5 each (the
  convention `current_records()`/the tiebreak helpers actually need
  internally) and used that SAME folded value for the row's own
  `wins`/`losses`/`record` fields — produced a real `"5.0-2.0"`-style
  record string instead of `"5-2"`. Fixed by tracking true integer
  win/loss/tie counts separately from the folded tiebreak-only values;
  re-verified via the exact same real-data check that first caught it.
- **Frontend** (`LeaguePage.tsx`): new "as of week" `<select>` next to
  the existing "click a column to sort" hint in the Standings
  section-head — "Current" (default, unchanged) or any completed
  regular-season week, populated from whatever weeks
  `standings_by_week.json` actually has for that season. Resets to
  "Current" on every season switch (`useEffect`) so a stale week
  selection can't silently carry over into a different season's data.
  `StandingsTable` itself needed zero changes — a snapshot row is the
  same `StandingsRow` shape, just fed in instead of the live one.
- Verified against real data end-to-end: hand-computed 2025's week-7
  snapshot independently and matched it against the live-rendered
  table exactly (after the wins/losses fix); confirmed week
  `reg_season_weeks`'s snapshot matches the season-end `standings.json`
  record/PF/PA/division/all-play/luck fields exactly for every season
  checked (documented the one deliberate, expected exception:
  `coach_rating` at the final regular-season week won't quite match
  season-end, since the season-end number folds in playoff weeks too
  and every `standings_by_week.json` snapshot is regular-season-only
  by design). Verified live in the browser: 2025's week-7 dropdown
  selection matches the hand-computed data exactly, switching back to
  "Current" correctly restores the playoff-aware order, and 2013 (no
  box-score cache at all) renders real record/PF/PA/streak/all-play
  numbers with the box-score-dependent columns correctly showing "—"
  instead of a fake number. `npx tsc --noEmit` and production build
  both clean, no console errors.

## Standings table: real playoff finish, not just regular-season seed (2026-08-29)

Tommy's request: once playoff rounds are decided, the standings table
should reflect each team's actual finish (champion 1st, runner-up 2nd,
3rd/4th decided by regular-season PF among the semifinal losers, etc.),
progressively as each round locks in — not just at season's end. Teams
that missed the real playoffs keep exactly their current record-based
order underneath. Confirmed with Tommy up front (via AskUserQuestion):
progressive round-by-round, not all-or-nothing; the week-by-week
"standings as of week N" dropdown he also floated is a separate
follow-up, not part of this pass.

- **Checked ESPN's own `rankCalculatedFinal` first and rejected it**:
  pulled real 2025 cache data and found it reorders NON-playoff teams
  by their consolation-ladder ("toilet bowl") results, not regular-
  season record — exactly the opposite of what Tommy asked for
  ("teams that didn't make the playoffs... I believe you already have
  their standings calculated correctly"). Building this from the real
  `WINNERS_BRACKET` game results instead, same "material games" signal
  already established for the Points race chart, rather than trusting
  ESPN's own field or its `playoffSeed` number for who qualified —
  spot-checked live and found a real case where a team with a *worse*
  seed number made the actual bracket over two teams with better
  seeds, confirming seed-based qualification would have been wrong.
- New `metrics.compute_playoff_standing()`: walks `WINNERS_BRACKET`
  games in matchup-period order, tracks who's been eliminated and in
  which round: champion = the sole team with zero bracket losses once
  the last round played has been decided, runner-up + every other
  round's group of eliminated teams tied and broken by regular-season
  PF (descending), most-recently-eliminated round ranked above earlier
  ones. Teams still alive mid-bracket share the current best remaining
  tier (ordered by seed for a stable display, not a final ranking)
  until they actually win or lose — this is what makes it progressive
  rather than all-or-nothing. Returns `{}` before any `WINNERS_BRACKET`
  game exists, so the fallback is exactly today's seed-only order with
  zero behavior change pre-playoffs.
- New `standing_rank` field on each `standings.json` row
  (`build.py`): playoff-bracket teams get their computed tier; every
  non-bracket team keeps its current seed-based relative order,
  appended as a block underneath. `rows` are now pre-sorted by this
  field instead of raw `seed` (`seed` itself is untouched in the JSON,
  still there for reference — nothing else in the codebase reads
  standings.json's seed value besides this table, confirmed via a full
  grep before touching its meaning).
  `DATA.md` updated alongside.
- **Frontend** (`StandingsTable.tsx`): the leftmost column (was
  "Seed") is now "Rank", sourced from and default-sorted by
  `standing_rank` — everything else about the table (the other 9
  sortable columns, click-to-sort behavior) is unchanged.
- Verified against real data, not just logic review: ran a full
  `python build.py --offline` (real local cache, all 15 seasons) and
  hand-checked the regenerated `standing_rank` for 2025 and 2024
  against the actual bracket results and PF totals by hand — matched
  exactly in both seasons, including the correct PF-broken order
  within each tied round-elimination group. Confirmed 2026 (preseason,
  no bracket yet) comes back with `standing_rank` identical to `seed`,
  i.e. zero behavior change before playoffs exist. Diffed the full
  283-file rebuild: every unrelated file changed only its
  `generated_at` timestamp. Verified live in the browser: 2025's table
  now opens with the actual champion (a middling 8-6 regular-season
  team) at rank 1 above two teams with better records who lost earlier
  in the bracket, and clicking a different column (Record) still
  re-sorts correctly, confirming the new default rank didn't disturb
  the existing sort machinery. `npx tsc --noEmit` and production build
  both clean, no console errors.

## Fix: season dropdown had shrunk to 2024-2026 (2026-08-29)

Tommy's report: "Year select dropdown only shows 2024-26, please fix."

Root cause was in `ingest/build.py`, not the frontend. `seasons.json` —
the file the season dropdown reads — is rebuilt from `cached_seasons()`
every run: every season directory under `ingest/.cache/` that has a real
`league.json`. The `9a49786f` fix (2026-08-26) added `actions/cache` so
CI's cache would persist across runs instead of starting cold every
time, but that cache still only ever holds whatever this repo's Actions
cache storage happens to still have — GitHub evicts caches over the 10GB
repo-wide cap or after 7 days unused, and this workflow saves a brand
new cache entry under a unique key every single run (by design, since
the cache only ever grows), which means cache storage accumulates fast
under a 15-minutes-during-games schedule. Confirmed live: `seasons.json`
had quietly shrunk from all 15 real seasons (2012-2026, added by the
`0a4c909b` historical backfill on 2026-08-25) down to just 3 over the
last several automated commits, even though 2012-2023's own per-season
JSON files sat on disk in `web/public/data/`, committed and completely
correct, the entire time — nothing was actually lost, `seasons.json`'s
listing had just stopped trusting data it didn't personally have fresh
in this run's cache.

- New `built_seasons()` in `build.py`: every season with a real
  `meta.json` already sitting in `DATA_DIR` (`web/public/data/`),
  independent of whether `ingest/.cache/` has that season's raw data
  this run. `seasons.json`'s own season list is now
  `set(all_seasons) | set(built_seasons())` — self-healing against a
  thin/evicted cache from here on, since the real signal for "does this
  site have a real, browsable season" is whether the built JSON exists,
  not whether this particular run's ephemeral cache happens to.
  Deliberately NOT applied to `all_seasons` itself (used for
  `build_badges`/`_all_time_h2h`, which genuinely need a fresh
  cache-backed `parse.load_league()` per season) — a season only
  appears in `built_seasons()` once it has a real, previously-built
  `meta.json` on disk, so this can't cause those cross-season
  aggregates to run against stale/half-built data.
- Ran a full `python build.py --offline` locally (real local cache has
  all 15 seasons back to 2012) to regenerate every file, confirming the
  fix end-to-end rather than just reading the code. Diffed the full
  279-file result: every historical file changed ONLY its
  `generated_at`/`fetched_at` timestamp, byte-identical otherwise — a
  real no-op on content, confirming this was purely the listing bug and
  not stale/wrong underlying data. `seasons.json` now correctly lists
  all 15 seasons again.
- Verified live: the season `<select>` now renders all 15 options
  (2012-2026); switching to 2012 (the thinnest historical season —
  meta.json's `completed_weeks` reads `[]` for the pre-2017 years since
  that's derived from box-score availability, which doesn't exist that
  far back) renders real standings/records with no crash, and the new
  Points race chart still renders a real 17-week line from that
  season's `schedule.json` even though `meta.completed_weeks` is empty
  for it — confirms the chart's own week-derivation (from
  `schedule.entries` directly) doesn't depend on that field either.
  `npx tsc --noEmit` and production build both clean.

## Points race chart: include real playoff games (2026-08-29)

Tommy's follow-up: "add playoff weeks for the teams that made the
playoffs, again only counting actual material playoff games and not
consolation."

- ESPN's `playoff_tier` on each `ScheduleEntry` distinguishes three
  `is_playoff: true` buckets: `WINNERS_BRACKET` (the real championship
  bracket), `WINNERS_CONSOLATION_LADDER`, and
  `LOSERS_CONSOLATION_LADDER` (5th-10th place games for teams that
  already missed the real playoffs). Confirmed this directly against
  real 2025 data before writing any code. The filter in
  `PointsPaceChart` now admits `!e.is_playoff || e.playoff_tier ===
  "WINNERS_BRACKET"` instead of excluding all playoff weeks outright —
  the previous `matchup_period <= meta.reg_season_weeks` cutoff is gone
  too, since it's now redundant with the tier filter.
- **A team that misses the playoffs (or gets eliminated from
  `WINNERS_BRACKET`) needs its line to stop, not flatline.** Added a
  per-week `playedThisWeek` set built from that week's actual decided
  `WINNERS_BRACKET`/regular-season entries; a team's `row[t{id}]` is
  only written for weeks it actually played. Combined with the
  existing `connectNulls` on each `<Line>`, this renders as a real gap
  in a missed/eliminated team's line rather than repeating its last
  known rolling average indefinitely into playoff weeks it didn't
  play — the code previously would have kept recomputing a "trailing
  average" from stale scores since `weeklyScores` never got a fresh
  push, silently faking data for weeks with no real game.
- Subtitle updated: "3-week rolling average PPG, playoffs included —
  your team in green".
- Verified against real 2025 data end-to-end, not just visually:
  independently recomputed the whole per-team weekly series via a live
  `fetch()` in the browser console (same filter/window logic,
  hand-written separately from the component) and it matched the
  chart's rendered path data exactly, including Tommy's own team's
  values through week 17. Separately confirmed via the rendered SVG
  path endpoints that exactly the 4 teams that missed the real
  `WINNERS_BRACKET` (`[2, 7, 8, 9]` this season) have lines stopping
  at week 14, and the 6 teams that made it (`[1, 3, 4, 5, 6, 10]`)
  extend into weeks 15-17, each stopping at its own real elimination
  point rather than every playoff team's line ending at the same week.
  `npx tsc --noEmit` and production build both clean, no console
  errors.

## Points race chart: cumulative total → 3-week rolling PPG (2026-08-29)

Tommy's feedback on the just-shipped cumulative version: "given the range
of the Y axis (roughly 0-2000) you can't really learn much from it."
Right diagnosis — with 10 lines all climbing toward ~2000, the real
variation between teams was a few pixels of vertical spread. Talked
through three alternatives (trailing rolling average, raw weekly, and
cumulative-vs-league-average pace); Tommy picked a 3-week trailing
average, with the added ask that the first two weeks not be blank —
week 1 shows that week's raw score, week 2 shows the 2-week average,
week 3+ uses a true trailing 3-week window.

- **`HistoryCharts.tsx`**: `CumulativePointsChart` renamed
  `PointsPaceChart` (no longer cumulative, so the old name was actively
  misleading); `PointsTooltip` renamed `PaceTooltip` and now formats to
  one decimal place (`pts(value, 1)`) since PPG figures, unlike whole
  cumulative totals, need it. Computation swapped from a running total
  to `weeklyScores.get(id).slice(-3)` averaged per week — the shrinking-
  window behavior for weeks 1-2 falls out naturally from `slice(-3)` on
  a short array, no special-casing needed. Y-axis domain set to
  `["auto", "auto"]` (recharts default was fine for the 0-2000 cumulative
  scale but needs to actually rescale to the ~60-180 PPG range now).
  `connectNulls` added to the `<Line>`s as a defensive measure in case a
  team is winless-so-far in some future small-sample edge case.
- `LeaguePage.tsx` updated to import/render `PointsPaceChart` and the
  section subtitle changed from "cumulative points scored, week by
  week" to "3-week rolling average PPG".
- Verified the math directly against real 2025 schedule data (not just
  visually): pulled Tommy's own 14-week score list via a live `fetch()`
  in the browser console and hand-computed the same trailing-window
  average client-side — matched the chart's rendered path data exactly
  (week 1 = 127 raw, week 2 = 126 = avg(127,125), week 3 = 125.3 =
  avg(127,125,124), etc.). Confirmed live: Y-axis now reads ~60-180
  instead of 0-2000, my-team line still renders in accent color with a
  real non-flat path, `npx tsc --noEmit` and production build both
  clean, no console errors.

## Points race chart (2026-08-29)

Tommy's request: "add a chart similar to the season timeline and 'regret'
charts that shows cumulative season points scored for each team as a
10-line line graph." New "Points race" section on the League page,
directly below Season Timeline.

- **`CumulativePointsChart`** (`HistoryCharts.tsx`) — reuses `BumpChart`'s
  exact filtering (regular-season, decided-games-only, skips the
  all-zero-score placeholder rows) but accumulates `home_score`/
  `away_score` into a running per-team total instead of computing a
  weekly rank. Same 10-line recharts `LineChart`, same accent-for-
  my-team/muted-for-everyone-else coloring, same `forwardRef` +
  `forceDesktop` prop shape as `BumpChart` so it drops into the existing
  screenshot pipeline with no new capture logic.
- New `PointsTooltip` (local, not exported) — same idea as the existing
  `BumpTooltip` but sorted descending by point value instead of
  ascending by rank, since here bigger is what's good.
- **`LeaguePage.tsx` refactor**: the `useState`/`flushSync`/optional-
  `setTimeout` boilerplate for force-desktop capture had been hand-
  written twice already (Playoff Probability, Season Timeline); factored
  it into a local `useForceDesktopCapture(asyncDelayMs?)` hook before
  adding a third copy for Points Race. All three call sites (`odds`,
  `bump`, `points`) now share one implementation.
- Verified live against real 2025 season data (2026 is preseason, no
  completed weeks): all 10 lines render, tooltip logic mirrors the
  already-shipped `BumpTooltip` pattern exactly. Confirmed via canvas
  pixel sampling of a real capture — corner pixel matches the frame's
  `#FAF3E1` background exactly (not transparent), multiple rows through
  the image show real non-background content (chart lines, gridlines),
  and ~218 dark-ink pixels confirm the title text rasterized. Captured
  image was 1396×734 at pixelRatio 2 (698×367 CSS px) — consistent with
  the 650px forced-desktop chart width plus frame padding. No console
  errors.
- Same caveat as `BumpChart`'s existing entry above: the accent line
  (`#0FA894`, "your team") did not rasterize through this capture in
  the test environment — 0 accent-colored pixels found in the pixel
  scan, matching the exact pre-existing, already-documented browser/
  color-specific SVG rasterization limitation, not a new bug. Every
  other line and the title rasterized correctly.

## Trade analyzer + buy-low targets (2026-08-27) — built, Tommy-only

Two new LM Tools, password-gated like the rest, local-dev-only (need the
admin-api dev middleware) — see `ingest/trade_analyzer_tool.py`'s
docstring and the code review above for the full design.

- **Trade Analyzer** (`/admin/trade-analyzer`) — pick two teams, check
  players/picks off each roster to give up, get a before/after comparison:
  contending value, dynasty roster value, future pick capital, rebuilding
  value, and a per-position starter-tier/depth split, for both teams. Pure
  what-if — nothing written to disk.
- **Buy-Low Targets** (`/admin/buy-low`) — every other team's player with
  real dynasty value above a floor whose last-3-games PPG has dropped hard
  below their own season average.
- Found and fixed a real, previously-latent bug at the shared source
  (`parse.py:recent_player_performance()`) while building this: a player
  genuinely inactive/IR one week can still show `played:True` with a real
  all-zero stat line, which was silently dragging down every consumer of
  that function's "recent form" data (roster_card.py's on_fire/on_ice/
  recent_avg_diff, not just the new buy-low tool) — same fix already
  applied to the player card's PPG calc, now shared.
- Also found and fixed, during live verification, a real duplicate-pick
  bug (not just a console warning): a team can legitimately hold two picks
  of the same season/round (its own natural pick plus one acquired via
  trade — confirmed live, team 10 holds five different 2027 2nds), and the
  original `${season}-${round}` selection key collapsed them into one
  checkbox.

## Home-screen icon for "Add to Home Screen" (2026-08-29)

Tommy's iPhone "Add to Home Screen" (Chrome) was auto-generating a plain
letter-on-grey tile instead of a real icon — iOS reads `apple-touch-icon`
specifically for this, separate from the favicon and ignoring
manifest.json entirely.

- Generated `apple-touch-icon.png` (180×180), `icon-192.png`, and
  `icon-512.png` — navy `#12213D` background (matches the masthead
  exactly) with the same 🏈 emoji the existing favicon already uses, so
  the home-screen icon and the browser tab read as the same app. Real
  emoji glyph, not a generated letter tile: rendered via Pillow using
  Windows' own Segoe UI Emoji color font (`embedded_color=True`), run in
  an ephemeral `uv run --with pillow` environment rather than adding
  Pillow to the project's own venv for a one-off asset generation task.
- `index.html` gained `apple-touch-icon`, `apple-mobile-web-app-capable`
  (launches without Safari's URL bar/chrome, closer to a real installed
  app), `apple-mobile-web-app-title` (name under the icon — "League Hub"
  instead of the full page title), and — for Android/Chrome parity, which
  reads these instead — a `manifest.json` + `theme-color`.
- All new asset references use RELATIVE paths (`apple-touch-icon.png`,
  not `/apple-touch-icon.png`) rather than root-absolute — confirmed via
  a real `GITHUB_PAGES=1` build that Vite only rewrites recognized
  script/link[stylesheet] tags with the `/the-winners-circle-hub/` base
  prefix, not arbitrary `<link>` hrefs, so a root-absolute path would
  have 404'd on the actual deployed site while working fine locally.
  Relative paths resolve correctly under either base with no rewriting
  needed at all.
- Verified live: both build modes (plain and `GITHUB_PAGES=1`) checked
  directly by inspecting build output; confirmed the icon file itself
  actually loads and decodes (tab title showed real "180×180" dimensions,
  not a broken-image state) and all new `<meta>`/`<link>` tags resolve to
  correct absolute URLs in the live DOM, no console errors.

## Screenshot capture: force-desktop for the two bar/chart blocks (2026-08-29)

Tommy's follow-up after seeing real captures: Season Timeline looked
good, but Playoff Probability's mobile-wrapped layout (name+pct on one
line, bar squeezed onto its own line below) reads worse in a static
screenshot than it does live — wants both to capture the roomier
desktop layout instead, same idea as the matchup cards.

- **Playoff Probability** (`PlayoffProbabilityTracks.tsx`): new
  `forceDesktop` prop adds a `.playoff-tracks-force-desktop` class,
  overriding the `@media (max-width: 640px)` mobile wrap back to a
  single-row desktop layout (`!important`, since a plain media query is
  keyed off the real viewport — still mobile-width during capture — not
  something a class can conditionally opt out of) plus a fixed 600px
  container width. The width matters as much as the un-wrapping: with
  no width of its own, `.playoff-track`'s flex:1 auto bar has zero
  intrinsic content size, so even single-line it would've collapsed
  toward 0 in an unconstrained shrink-to-fit capture frame — the same
  "squeezed bar" problem the original mobile fix existed to solve in
  the first place, just relocated.
- **Season Timeline** (`BumpChart`): new `forceDesktop` prop widens its
  wrapping div to 650px. Unlike the playoff bars (pure CSS, settles
  instantly), recharts' `ResponsiveContainer` only re-renders its SVG
  at the new width after its own `ResizeObserver` actually fires — a
  real async step. `ScreenshotButton`'s `prepareCapture` hook now
  accepts returning a `Promise`, and this one does: flips the width via
  `flushSync`, then waits a short fixed 150ms (not
  `requestAnimationFrame` — confirmed elsewhere in this feature that
  rAF never fires in a backgrounded/non-compositing tab) before the
  capture proceeds, giving the resize+re-render time to actually
  finish.
- Both driven from `LeaguePage.tsx` (owns the `forceDesktop` state +
  flushSync setters, same pattern as `MatchupCard`), not
  self-contained, since the `ScreenshotButton` for each lives in the
  section-head, separate from the block it's capturing.
- Verified live: Season Timeline capture now 698×367 CSS px (650px
  chart + padding) with real title/gridline/line colors present;
  Playoff Probability now 648×399 CSS px (600px forced width + padding,
  visibly shorter than the old all-wrapped capture since rows are
  single-line again) with real title/bar colors present, and confirmed
  the live page cleanly reverts to its normal mobile layout
  (class stripped, width back to 335px) after the capture completes.

## Screenshot capture: title + padding frame (2026-08-28)

Tommy's feedback after the charts pass: tables and matchup cards looked
great, but captures of things without their own visible border/header
(Playoff Probability, Season Timeline) looked "cut off right when the
content ends," with no title. Fixed once, at the source
(`ScreenshotButton.tsx`), rather than reworking every page's own markup.

- `capture()` now builds a small offscreen frame — a heading (the
  block's title, defaulting to a title-cased version of `filename` when
  no explicit `title` prop is given) plus real padding — around a CLONE
  of the target, and captures that instead of the bare target. Explicit
  nicer titles added at the two dynamic per-item sites where the
  filename slug would've looked awkward (`MatchupCard`, `TradeCard` in
  `ActivityFeed.tsx`); every other call site rides the auto-derived
  default.
- Found and fixed two real bugs building this, both confirmed live
  before and after:
  1. Positioning the offscreen frame with `left:-9999px` (the obvious
     first approach) silently produced a fully TRANSPARENT capture —
     html-to-image's coordinate math breaks on negative positions,
     shifting the rendered content entirely outside the exported SVG's
     viewBox. Fixed by nesting the frame (`top:0;left:0`, no negative
     coordinates anywhere) inside a zero-size `overflow:hidden` stage
     instead — invisible to the user the same way, without the negative
     offset.
  2. Reparenting the clone broke recharts' `ResponsiveContainer`
     specifically: its `width:100%` resolves against whatever it's
     actually mounted in, and the synthetic frame has no real width of
     its own — the Season Timeline capture came out squashed to ~246px
     instead of its real ~335px. Fixed by walking the original/clone
     trees in parallel and freezing any percentage-width element to the
     ORIGINAL element's real measured pixel width before capture. (Also
     had to fix the fix: the first attempt checked
     `getComputedStyle(original).width.endsWith("%")`, which is always
     false — computed style always resolves to a pixel value, even for a
     percentage source rule. Had to check the element's own inline
     `style.width` instead, which does preserve the specified
     `"100%"`.)
- Verified live across all three capture patterns: Standings table,
  Season Timeline chart (real title/gridline/line colors all present at
  the correct positions via pixel sampling, correct ~383×367 CSS px
  frame size), and a matchup card (title + full card content both
  present, force-desktop layout unaffected) — all with an opaque
  background frame (no transparency regression) and no console errors.

## Screenshot rollout: charts (2026-08-28)

Second pass, covering the two blocks deferred from the first rollout:

- **Playoff Probability** (`PlayoffProbabilityTracks.tsx`) — plain CSS
  progress bars, not an SVG chart (a mislabel in the original "defer as a
  chart" call — corrected here). Same `forwardRef` + `ScreenshotButton`
  recipe as every table. Verified live: real floor/risk/upside bar
  colors (`--accent-2`/`--negative`/`--positive`) all present in the
  capture via pixel sampling, no console errors.
- **Season Timeline** (`BumpChart` in `HistoryCharts.tsx`) — the real
  recharts SVG chart. Wrapped in a plain `<div ref={ref}>` around
  `ResponsiveContainer` (recharts doesn't cleanly forward a ref to
  anything useful itself) and captured the same way as everything else.
  Verified live with real season data: gridlines (`--rule`) and 9 of 10
  teams' lines (`--ink-muted`) all present with exact color matches via
  pixel sampling — genuinely legible, working capture.
  - **One verified, narrow limitation**: the "your team" highlighted
    line (`--accent`, #0FA894) specifically does not rasterize through
    the `<img>` + canvas pipeline in this session's test browser, while
    every other line/gridline/color renders correctly. Root-caused
    thoroughly, not just observed: reproduced with `html-to-image`
    bypassed entirely (raw `XMLSerializer` on the live SVG), reproduced
    regardless of the line's z-order (moved to front, no change), and
    reproduced when the SAME color was applied to a DIFFERENT, otherwise
    fully-working path (still failed identically) — meaning it's
    specific to that exact color value going through this browser's
    SVG-image rasterizer, not a bug in the capture code, not a z-order/
    occlusion issue, and not a CSS-override issue (confirmed no
    stylesheet rules on the SVG, computed style matches the attribute
    exactly). Most likely an artifact of this session's specific
    automated-browser/GPU compositing environment rather than something
    that reproduces on a real phone — shipped as-is; if Tommy sees the
    same missing highlight on his actual iPhone, worth a follow-up
    (probably switching the "mine" line's differentiation to something
    less color-dependent, e.g. a marker or heavier dash, since
    strokeWidth alone already differs 2.4 vs 1).

## Screenshot rollout: every table/card block, league-wide (2026-08-28)

Full rollout of the "save as image" button (`ScreenshotButton.tsx`) beyond
the Standings/Matchups test run, to every block Tommy greenlit:

- **League tab**: Division Race (both divisions, self-contained buttons
  next to each division's own label), Contend/Rebuild table, Positional
  strength heatmap, Week N Superlatives card grid.
- **My Team**: current roster table.
- **Draft report card**: Haul grade + Efficiency grade tables (each
  self-contained next to its own `<h3>`), full draft board table.
- **Trades**: the team net-value ledger table.
- **Pick futures board**: the full picks table.
- **Trophy Case**: the season tally table, latest-certificates card grid.
- **Franchise pages**: head-to-head table, draft history table.
- **History**: Record Book's by-franchise leaders table, all-time
  Head-to-Head matrix, Franchise Careers table.
- **LM Tools**: Positional Strength, Buy-Low Targets, and Trade
  Analyzer's per-team position-table results (self-contained per
  `TeamResultCard`) all got buttons; Trade Partners' card grid got one
  button for the whole grid.
- **Recent Activity**: each of the top-3 trade cards gets its own corner
  button (`TradeCard`, new small component factored out of
  `ActivityFeed.tsx` so each card can hold its own ref) — same
  `.card-shot` corner-overlay pattern the matchup cards use, generalized
  from `.mu-card-shot` (renamed) since it's no longer matchup-specific.

Mechanically, this was almost entirely `forwardRef` plumbing: any
sortable table component now forwards its `<table>` ref so the owning
page can render `<ScreenshotButton>` inline next to that block's own
subheader/label — same recipe proven on Standings, applied to every
`<table className="stat">` in the app except the ones deliberately
deferred (see below). Card-grid blocks (auto-reflow `display:grid`, no
overflow-clipping like a table) just get a ref on their own container —
no special handling needed, since — unlike matchup cards — they aren't
flex-shrunk into a different, much-taller mobile layout; they just
reflow columns, which is a legitimate thing to capture as-is.

**Explicitly deferred** (per Tommy, wants them but as a separate pass):
Season Timeline bump chart and Schedule Swap matrix (recharts SVG /
gradient-heavy — real risk of broken captures, worth its own testing
pass) and Playoff Probability's progress bars.

**Explicitly excluded** (per Tommy): Recent Activity's non-trade feed
list (unbounded length), and all admin data-entry forms (Trade/Draft/
Pick admin pages — input forms, not shareable content).

Verified live at a 375px mobile viewport across a representative spread
(League tab's Contend/Rebuild table, a Recent Activity trade card,
History's Franchise Leaders table, LM Tools' Positional Strength table)
— every capture produced a correctly-sized full-content image, no
console errors, and the button is confirmed CSS-hidden again above
640px.

## Screenshot button: icon-only placement + matchup cards (2026-08-28)

Follow-up to the Standings test run, now generalized: renamed
`TableScreenshotButton.tsx` → `ScreenshotButton.tsx` (it's no longer
table-specific) and reworked it into a small icon-only camera button
(no text label) that sits inline next to a block's own subheader/label,
instead of a separate full-width bar above the content.

- **Standings**: `StandingsTable` converted to `forwardRef` so
  `LeaguePage.tsx` can hold the `<table>` ref itself and render
  `<ScreenshotButton>` directly inside the section-head, right next to
  "click a column to sort" — the placement Tommy asked for.
- **Matchup cards**: each card gets its own small camera icon in its
  top-right corner (no shared header row to sit next to, since each
  card in the list is its own capture target). Per Tommy's ask, the
  capture always renders the roomier DESKTOP side-by-side layout
  (`.mu-grid`), never the vertically-long mobile stacked list
  (`.mobile-lineup`), regardless of the real device viewport — both
  layouts already exist in the DOM at all times (this app's established
  CSS-only responsive pattern, one hidden via `@media` at a time), so
  capture just needs to temporarily flip which one is showing.
  - New `.mu-card-force-desktop` CSS class does three things while
    applied: shows `.mu-grid`, hides `.mobile-lineup`, and forces the
    card to a fixed 600px width (`.mu-card`'s width is normally
    flex-shrunk to fit the real viewport, not just visually clipped
    like a scrollable table — un-hiding the grid alone would still
    render it squeezed into a narrow mobile-width box).
  - `ScreenshotButton` gained optional `prepareCapture`/`cleanupCapture`
    hooks so a caller can toggle this kind of override right before/
    after capture — kept generic rather than matchup-specific, for
    reuse anywhere else a similar "always capture the desktop version"
    need comes up.
  - Drives the toggle through real React state + `flushSync` (not a raw
    `classList.add` on the DOM node) — a direct DOM mutation is
    invisible to React's reconciler, so a re-render for any unrelated
    reason during the capture's async gap would silently wipe it;
    `flushSync` commits synchronously so there's no gap for that race.
- Also new: `.mu-card-force-desktop .mu-card-shot { display: none }` —
  the camera icon hides itself during its own capture so it doesn't
  show up inside the screenshot.
- Verified live for both: Standings capture still works correctly at
  the new placement; a real 2025 matchup card's screenshot rendered at
  1200×1158px (600×579 CSS px desktop grid, 2x pixel ratio) versus its
  live mobile rendering of 335×1158px (same numeric height by
  coincidence — 579×2 — but a completely different, far more compact
  layout, confirmed via canvas pixel sampling that real varied content
  fills the desktop capture, and that the card cleanly reverts to its
  normal mobile size afterward).

## Mobile "save table as image" — test run on Standings (2026-08-28)

Tommy wanted a mobile-only button to screenshot a table's FULL contents
(including columns currently scrolled off-screen) so he can send it to
the group chat, without having to scroll-and-stitch multiple screenshots
by hand. Test run on the Standings table only, per his ask — roll out to
other tables once he's happy with it.

- **The trick**: `html-to-image` renders straight from the DOM tree, so
  it reads a target element's own natural width, not the viewport's
  clipped visible area. A `<table>` inside `.table-wrap`'s
  `overflow-x: auto` ancestor still lays out at its own full content
  width — only the ANCESTOR clips/scrolls it — so pointing the capture
  at the `<table>` itself (never at `.table-wrap`) gets the whole thing
  in one shot, no scrolling or stitching. New `TableScreenshotButton.tsx`,
  wired into `StandingsTable.tsx`; CSS-hidden above 640px (desktop
  already shows the whole table).
- Tries the Web Share API first (`navigator.share` with files) where
  supported — opens the native share sheet directly, pick a group chat
  or Save to Photos in one tap. Falls back to an in-page image preview
  (long-press to save/share) everywhere else.
- Found and fixed two real bugs during testing, not just environment
  quirks:
  1. The originally-planned `window.open()` fallback got silently
     popup-blocked — calling it after an `await` loses the browser's
     "this came from a real tap" flag on most mobile browsers. Replaced
     with the in-page preview overlay above, which needs no popup at all.
  2. html-to-image's own `toBlob()`/`toPng()` resolve the loaded capture
     inside a `requestAnimationFrame` callback, which only fires while
     the tab is actively compositing — normally invisible, but a real
     way to hang forever if the tab loses visibility mid-capture (OS
     share sheet stealing focus, backgrounding, etc). Rewrote the final
     step to use the library's `toSvg()` (DOM→SVG serialization, the
     part that actually needs the library) and then manually load+draw
     to a canvas — same output, one fewer way to get stuck. Also passed
     `skipFonts: true`: by default the library re-fetches every
     `@font-face` on the ENTIRE page (all ~30 of this app's IBM Plex Mono
     weight/subset files) to inline as base64, which is slow for no
     benefit here — the table only needs its own text legible, not exact
     kerning.
  - Verified the fix caught a real hang, not a false alarm: confirmed
    `requestAnimationFrame` genuinely never fires in a backgrounded/
    non-compositing tab (a real, if edge-case, browser condition) before
    rewriting around it.
- Verified live: captured image is 1712×904px against a 375px mobile
  viewport (pixel-ratio-2'd, so ~856px logical — over double the visible
  width), confirmed via canvas pixel sampling that real table content
  (not blank space) renders across the full width, no console errors.

## Redraft value source switched: KTC → FantasyPros ECR (2026-08-28)

Tommy didn't buy the redraft/contending-value rankings KTC's own
`fantasy-rankings` page was producing — specifically, Antonio's team
(Fresh Prince of Bel-Air) reading as top-2 in the league. Swapped the
"how good is this roster RIGHT NOW" side of the model to a second,
independently-sourced opinion instead of tuning the same one further:

- `valuation.fantasypros_redraft_values_by_name()` (new) fetches
  FantasyPros' PPR draft cheat sheet
  (fantasypros.com/nfl/rankings/ppr-cheatsheets.php), which embeds its
  full 517-player consensus-rank (ECR) list as inline JS the same way
  KTC's pages do (`var ecrData = {...}`, no JS execution needed to
  scrape). `redraft_values_by_name()` (the original KTC version) stays
  in the file, unused, in case this ever needs revisiting.
- Player rank gets remapped onto roughly the same 0-9999 value scale
  KTC's own redraft numbers used — piecewise-linear interpolation
  against 12 anchor points sampled straight off KTC's real redraft
  curve (rank 1 → 9999 down to rank 375 → 0) — specifically so
  `spectrum.py`'s dollar-level Contending/Balanced/Rebuilding thresholds
  and everything else built assuming that scale keep working unmodified.
  Only WHO ranks where changes, not the numeric range values live in.
  `_Source` generalized with a `parser` callback so this and the two KTC
  fetches share the same fetch/cache/offline-fallback machinery.
- **Verified the actual complaint is fixed**: recomputed both old (KTC)
  and new (FantasyPros) team rankings side by side — Antonio's team goes
  from #1 under KTC to #7 under FantasyPros, no longer top-2, confirmed
  live on the League tab's Contend/Rebuild table (Balanced, 58698, down
  from 63360 and a #1 finish).
- Every consumer downstream (Trade Analyzer/Trade Partners' client-side
  port, the League tab's spectrum table) needed no code changes — they
  all read whatever's in `player_values.json`'s `redraft` field, which
  is source-agnostic by design.
- Footer/docstring wording updated everywhere it said "KTC" for the
  redraft half specifically (`Layout.tsx`'s footer, `spectrum.py`,
  `DATA.md`) — now reads "KTC dynasty / FantasyPros redraft".

## Positional Strength: drop D/ST-K, add heat coloring (2026-08-28) — built, Tommy-only

- Dropped the D/ST and K columns — both carry no meaningful dynasty
  value in this league (`VALUATION_EXCLUDED_SLOTS`), so every team read
  ~0 for both; pure width with no signal. The League tab's own
  positional table (`PositionHeatmap.tsx`, real weekly scoring rather
  than dynasty value) keeps them, since actual points scored there very
  much isn't zero.
- Added conditional formatting: each cell tints green (stronger) or red
  (weaker) by how far that team's starter-tier value sits from the
  league's own average AT THAT POSITION — scaled per column, not one
  scale across all four, since raw dynasty value ranges differ hugely by
  position (RB starter tiers run ~3x a TE's); a shared scale would've
  made TE always read pale regardless of real relative strength. Same
  rgba/alpha formula as the League tab's existing heatmap so the two
  read the same way despite different underlying stats.

## Trade Partners + LM Tools now work on the deployed site (2026-08-28) — built, Tommy-only

Tommy asked why Positional Strength/Trade Analyzer/etc only worked on
`pnpm dev` and not the real deployed site — the honest answer was that
they called a local Python backend (a Vite dev-middleware bridge,
`web/vite-plugins/admin-api.ts`, spawning `trade_analyzer_tool.py`) that
simply doesn't exist once deployed (GitHub Pages is 100% static, no
server at all). Four of the five LM Tools were read-only (no writes to
disk), so all four moved to a pure client-side port:

- **Trade Partners** (`/admin/trade-partners`) — new LM Tool: every other
  team ranked by mutual positional fit — how much their positional
  surplus overlaps this team's need, and vice versa. Value = starter tier
  + depth per position (reusing Positional Strength's rating); need/
  surplus expressed as a fraction of the league average so positions with
  very different value scales (RB pool vs. TE pool) compare fairly. Fit
  score sums (my need × their surplus) + (their need × my surplus) over
  every position.
- **Positional Strength, Buy-Low Targets, Trade Analyzer, and the new
  Trade Partners all ported to TypeScript** (`web/src/lib/teamValue.ts`,
  `buyLow.ts`, `leaguePerformance.ts`), reading two static files instead
  of calling a backend: `player_values.json` (new — every rostered
  player's dynasty/redraft value + real ESPN eligible slots, the one
  piece of data nothing else already shipped) and `pick_futures.json`'s
  new `value` field (each pick's real market value, computed once at
  build time). Both regenerate on the normal scheduled refresh, same as
  every other page's data.
- The one non-trivial piece — Trade Analyzer's "best possible starting
  lineup" (contending value) — needed porting the same bipartite-matching
  logic `metrics.redraft_lineup_value()` uses server-side
  (`scipy.optimize.linear_sum_assignment`). Ported as a greedy-with-
  augmenting-paths algorithm (`teamValue.ts`'s `redraftLineupValue()`) —
  provably exact for this case (a player's value is the same regardless
  of which of their eligible slots they fill), not an approximation.
  Verified live: ran the identical trade through both implementations,
  every number matched exactly, including a real ~3-point rounding
  discrepancy found and fixed in `pick_futures.json`'s `value` field
  (was rounding each pick before summing; now sums first, matching
  Python's round-once-at-the-end behavior).
- `trade_analyzer_tool.py` kept in the repo as the reference
  implementation the TS port was matched against (still runnable via
  CLI), but nothing in `admin-api.ts` routes to it anymore.
- Verified on the actual static production build (`vite build` + a plain
  static file server, no dev server, no Python) — all four tools render
  correctly with zero console errors, proving they'll work the same way
  on the real deployed GitHub Pages site.

## Trade analyzer follow-ups + positional strength tool (2026-08-27) — built, Tommy-only

- **Pick picker now names the real original team** on every pick, not just
  acquired ones (`(Tyus's pick)`, `(Marquel's pick)`, etc.) — previously
  showed the literal placeholder text "original owner" as link text, a real
  display bug.
- **Positional Strength** (`/admin/positions`) — new LM Tool, quick-glance
  table of every team's per-position starter-tier/depth dynasty value at
  once (same `_position_ratings()` computation the Trade Analyzer already
  does for two teams, run for all ten), sortable by any position column.
  New `league_positions` subcommand on `trade_analyzer_tool.py`.
- Found and fixed a real Rules-of-Hooks bug while building this: the
  table's rendering function called `useApp()`/`useSorted()` but was
  invoked as a plain conditional function call inside the page's render
  body rather than as its own JSX component — React saw a different hook
  count between the loading and loaded render, crashing with "Rendered
  more hooks than during the previous render." Fixed by making it a real
  component (`RatingsTable`) rendered via JSX.
- **Trade Partners** (`/admin/trade-partners`) — every other team ranked
  by mutual positional fit: per position, value = starter + depth (from
  the same rating used by Positional Strength); a team's need at a
  position is how far below the league average it sits, surplus how far
  above, both as a fraction of that average so positions with very
  different value scales compare fairly. Fit score between two teams =
  Σ over positions of (my need × their surplus) + (their need × my
  surplus) — ranks teams by "where I'm thin and they're deep, and vice
  versa," instead of guessing who might want to talk trade. New
  `trade_partners` subcommand on `trade_analyzer_tool.py`; card-per-team
  layout with readable "They can fill your X" / "You can fill their X"
  chips and a jump link into the Trade Analyzer.

## Full-app page review (2026-08-26)

Requested: a page-by-page pass with small/medium/large ideas across the
whole site, using everything learned building it so far. Nothing here is
built — greenlight individually.

### Cross-cutting (small, applies to most pages)

- **Team names aren't linked to their Franchise page almost anywhere** —
  confirmed by reading the actual components: `StandingsTable.tsx` (the
  league-wide standings, the single most-viewed table in the app),
  `CareerTable`/`FranchiseLeaders`/`H2HMatrix`/`RecordBook` in
  `HistoryCharts.tsx`, `TradesPage.tsx`, `DraftPage.tsx`,
  `PickFuturesPage.tsx`, and `FranchisePage.tsx`'s own trade-history section
  (doesn't even link the OTHER team in a trade it's displaying) all render
  team names as bare text, not `<Link to={/franchise/:id}>`. This was
  flagged as "not yet done" back when the Franchise pages were first built
  and never got picked up. Single highest-value small fix on this list —
  one component-level change (wrap team-name renders in a `Link`) fans out
  correctly everywhere since they all already resolve team_id → name.
- **There's no `/franchises` index page** — despite being described as
  built in earlier project notes, `App.tsx` only has `franchise/:teamId`;
  the only entry point is the "Franchises ▾" nav dropdown listing all 10
  teams by name. A real index page (grid of team cards — record, titles,
  current posture) is listed separately below as a medium item, but even
  just confirming this gap is worth a look.

### League page

- Small: streak isn't shown on the league-wide Standings table (only on
  the divisional Division Race tables) — cheap to add, data already exists
  on `StandingsRow`.
- Medium: **waiver wire activity leaderboard** — this league has heavy
  waiver activity and no FAAB; `ownership.json` stints already carry
  `acquired_via` and `points_started`, so filtering to `"waiver"/"fa"`
  (instead of `"trade"/"draft"`, same as the Franchise page's "roster
  legends") gets most of the way there almost for free. Could ship as one
  feature with a "recent" time-windowed view (see below) rather than two.
- Medium: **recent transactions impact tracker** — same mechanism,
  windowed to the last 2-3 weeks instead of all-time: "here's how your
  recent free-agent moves are panning out." Near-zero new computation once
  the leaderboard above exists.
- Large: **dynasty Power Rankings variant** — parked, not declined. Plain
  Power Rankings (all-play/PF/trend/roster) got folded into Division Race
  and deleted from display since it was redundant with standings — but a
  genuinely *dynasty*-flavored ranking (blending current redraft roster
  strength with held pick capital) would answer a different question than
  the Contend/Rebuild spectrum does: not "which direction is this team
  headed" but "who's actually built the best long-term team right now."

### Matchups page

- Small: **elimination-game flag** — badge a card when
  `playoff_pct_if_lose_next` drops below some real threshold for either
  team. Field already exists on `SimTeam`.
- Small: **upset-alert flag** — badge when the projected underdog still
  has a real (>35%) win chance. Same data already computed for the WP bar.
- Small: visually distinguish the single biggest game of the week (already
  sorted first by `playoff_impact_score`) with its own ribbon/border
  instead of just position in the list.
- Small: "jump to my game" anchor link at the top of a full week's card
  list — the `mine` team's card is already accent-bordered, just no way to
  scroll straight to it.

### My Team page

- Small: add a one-line tooltip/subtitle on the "Left on bench" stat
  clarifying it's the sum of weekly (optimal − actual) shortfalls, not
  Optimal PF minus PF — came up directly in conversation; those two read
  as the same idea but aren't (Optimal PF − PF mixes in home-field bonus
  and skips bench-blind weeks). Cheap to prevent the same question landing
  again.
- Medium: a compact "this week's opponent" preview card — H2H record,
  streak, win probability — reusing the same data `WeeklyMatchupProjections`
  already renders on the Matchups page, just surfaced here too so My Team
  doesn't require a tab switch to see the upcoming game at a glance.
- Medium/Large: **player pop-up cards** — already spiked and de-risked
  (see "Kept on backlog" below): a public ESPN endpoint (no league auth
  needed) returns season game log, news, and real analyst blurbs
  (Rotowire) for any player, fetchable directly from the browser on click.
  Roster table is the natural first place to wire it in. The real lift is
  the modal/card component and picking which fields to show, not the data
  — this is probably the single most ESPN-app-like feature left on the
  list.

### Franchise page

- Small: color/label each trade-history line as "acquired"/"sent" relative
  to the franchise being viewed, instead of a flat list of `player → team`
  arrows the reader has to parse direction from.
- Small: explicit "Championships: N · Playoff appearances: N" stat block —
  the badge shelf shows championship chips visually, but there's no
  countable number next to Seasons/Record/PF in the hero stats.
- Medium: **head-to-head vs. every other franchise** — `h2h.json` already
  has every pair's all-time record; a small table on this page filtered to
  the one team ("this franchise's record against everyone it's ever
  played") is a natural rivalry-flavored addition, near-zero new backend.
- Medium: a small career PF-by-season or record-by-season sparkline in the
  hero stats — reuses the app's existing small-chart pattern (My Team's
  ScoringChart/BenchChart), gives the career numbers some shape instead of
  three flat totals.
- Large: **a real `/franchises` index page** — grid of all 10 franchise
  cards (record, titles, current contend/rebuild posture, badge count),
  each linking into its own `/franchise/:teamId`. See the cross-cutting
  note above — this was apparently scoped originally but never actually
  built; the nav dropdown is the only current entry point.

### Trophy Case page

- Small: this page still has the same headline+paragraph `.hero` block
  Tommy just had removed from the League page for being distracting — same
  visual pattern, worth deciding whether it gets the same treatment or
  whether the Superlative Champion callout earns its keep here (it's a
  genuine "who's winning the season" signal the League page's version
  wasn't).
- Small: link team names in the tally table to their Franchise page.
- Medium: an **all-time tally** (across every season, not just the current
  one) alongside the current-season table — "most Highest-Score awards
  ever," career trophy leaders — reuses the same award data via
  `useAllSeasons()`.

### Trades page

- Small: the team-ledger table renders as `table.stat` but isn't wired
  into the app's usual `useSort` pattern — every other stat table in the
  app sorts on click, this one doesn't.
- Small: filter the trade-card list by team.
- Small: link every team name (ledger + trade cards) to its Franchise page.
- Medium: a "biggest trade" or "most lopsided trade all-time" callout,
  pulled straight from data already computed (`net` per trade).

### Draft page

- Small: link team names to Franchise pages.
- Medium: a global, all-time "Draft Hall of Fame" view — best value pick
  ever, biggest bust ever, across every class — the per-team version of
  this already exists on each Franchise page, but there's no cross-season,
  cross-team leaderboard.

### Pick Futures page

- Small: per-team summary strip above the table ("Team X holds 2 firsts,
  1 second over the next 3 classes") — cheap aggregation over data already
  on the board.
- Small: filter by team or by draft year.
- Small: link team names to Franchise pages.

### History pages (Records / H2H / Careers)

- Small: link every team name across all three sub-pages to Franchise
  pages (`CareerTable`'s Franchise column is the most obvious miss).
- Medium: **streak-based records** — Record Book currently only tracks
  Highest/Lowest scores and Biggest blowouts (checked `RecordBook` in
  `HistoryCharts.tsx` directly). No longest win streak, no longest active
  title drought, no longest playoff-miss streak — all computable from data
  already on file (`StandingsRow.streak` per season, badge history).

## Parked (2026-08-26)

Tommy's call, explicitly not building these for now:

- **Recent transactions impact tracker** (League page section above) — the
  Recent Activity feed already exists and already shows who added/dropped/
  traded whom; this was specifically the extra "how's it panning out"
  layer (points started since pickup, vs. projection) on top of it. Parked
  as-is, not built.
- **Waiver wire activity leaderboard** (see "League dashboard ideas" below)
  — same status, parked.
- **Record Book streak-based records** (History pages section above) —
  longest win streak / title drought / playoff-miss streak. Parked, not
  built.

## Built (2026-08-15)

All of the below shipped in one batch: roster-ownership timeline (new
`ingest/ownership.py`, `web/public/data/ownership.json`) plus the three
tenure stats built on it, trade grades (`ingest/trade_grades.py`,
`trades.json`), pick futures board (`pick_tracking.all_picks_board()`,
`pick_futures.json`), contend/rebuild spectrum (`ingest/spectrum.py`,
`spectrum.json`), a per-team Franchise page + index, and the nav reorg
(hand-rolled `NavDropdown` — no UI-primitive dependency existed to reuse —
for "History ▾" and "Draft ▾"). Not yet committed/pushed/deployed — waiting
on Tommy to review and batch with his own trade entries.

Not yet done: linking team names elsewhere in the app (standings, career
table, matchups) through to `/franchise/:teamId` — the Franchise pages
exist and are reachable via the Franchises index, just not cross-linked
from every mention of a team yet.

## Re-added (2026-08-24)

- **Data backup/restore** (`/admin/data`) — was parked 2026-08-16 pending a
  simpler design, but Tommy asked to add it back exactly as originally
  built, no simplification. Re-wired the route (`App.tsx`) and footer nav
  link (`Layout.tsx`); the page/API code itself (`ingest/data_tool.py`,
  `web/src/pages/DataAdminPage.tsx`, `web/src/lib/dataAdminApi.ts`,
  `web/src/types/dataAdmin.ts`) was never deleted, so nothing needed
  rebuilding. Verified live: export hits the real backend and returns a
  correct bundle (real trades, pick ownership, etc.).

## Declined

- Draft class survival rate
- "On this day" callouts
- League Constitution page
- "Closest to the belt / closest to the cellar" recap blurb

## Kept on backlog (not approved yet)

- **Player pop-up cards** (click a player's name anywhere → a modal/card with
  season game log, recent news, and analyst evaluations, like ESPN's own
  app) — Tommy asked for a lift estimate + research spike (2026-08-27).
  Findings:
  - **Very feasible, moderate lift, no backend needed.** A single public
    ESPN endpoint —
    `https://site.web.api.espn.com/apis/common/v3/sports/football/nfl/athletes/{playerId}/overview`
    (their general sports site API, NOT the private fantasy league API this
    app already calls, so no `ESPN_S2`/`SWID` cookie needed) — returns
    everything this feature wants in one response: `statistics`,
    `gameLog` (real per-game stat lines for the season — covers "season
    game log" outright, no need to extend `recent_player_performance`),
    `news` (real headlines, several are video-clip items with thumbnails
    and a link out to espn.com, not always plain text), `rotowire`
    (**this is the real find** — genuine analyst prose, e.g. a real
    2026-08-21 blurb on Nico Collins' target share outlook, with a
    `published` date — exactly the "recent evaluations" Tommy described),
    and `nextGame`/`fantasy` sections.
  - **CORS is wide open** (`access-control-allow-origin: *`, confirmed via
    a live request with an `Origin` header) — the frontend can fetch this
    directly from the browser on click, same direct-fetch pattern the
    trade/weekly-summary tools already use for the Anthropic API. No proxy,
    no new backend, no admin-api.ts route.
  - **Real lift**: per-player on-demand fetch (not bulk-cached at build
    time — fetching this for every rostered player during `build.py` would
    be slow and mostly wasted, since most players' cards never get opened)
    triggered on click, a loading state, and a modal/popover component to
    render it — stats table, a short news list, the Rotowire blurb.
    Genuinely a multi-hour feature, not a quick add, but no open technical
    risk left — the spike's whole point was confirming the data exists and
    is reachable, and it clearly is.
  - Not yet scoped: exactly which fields to show (the full response has a
    lot more than a card needs), where "click a player's name" should be
    wired up first (roster table is the obvious start; trades/drafts/
    activity feed could follow), and whether `PlayerHeadshot.tsx` (built
    2026-08-27 for the roster table) gets reused inside the card too
    (yes, trivially — it's already a standalone component).

### Built (2026-08-26)

Tommy greenlit the spike above, scoped to League/My Team/Matchups only —
explicitly NOT Franchise pages or Record Book.

- New `lib/playerCard.ts` (fetch + types), `state/PlayerCardContext.tsx`
  (a `PlayerCardProvider`/`usePlayerCard()` context so any component can
  open a card without prop-drilling a callback down through every layer —
  mounted once in `Layout.tsx`, wrapping every route), `components/
  PlayerCardTrigger.tsx` (wraps a player's name, opens the card on click;
  a D/ST's synthetic negative player_id renders as plain non-interactive
  text — nothing to fetch, real ESPN athlete ids are always positive), and
  `components/PlayerCardModal.tsx` (the card itself: fantasy rank/owned%
  stat row, next game, latest Rotowire report or ESPN news as fallback,
  season outlook paragraph, awards, recent games and season stats tables —
  each table renders its own section label or nothing at all, rather than
  the parent pre-checking "is there data" separately, after a real bug
  where a stale duplicate of that check let an empty "Recent games" header
  through for a rookie whose gameLog events didn't fully match the shared
  per-game metadata dict).
- Wired into: League's Recent Activity feed (trade players, waiver/FA/drop
  events), My Team's roster table + season projection-report table +
  schedule's top-scorers column, and every Matchups lineup row (completed-
  week desktop grid, the mobile stacked list shared by both matchup card
  types, the pre-game projection cards, and a completed week's award
  headline cards). Verified NOT present on Franchise or Record Book pages,
  per Tommy's scoping.
- One real thing learned live: `gameLog` always reflects the CURRENT real
  NFL season/week (it's a live ESPN endpoint, not scoped to whatever past
  fantasy season the app happens to be displaying) — during the 2026
  preseason this means "Recent games" is empty for literally everyone,
  correctly hidden rather than showing an empty table.
- Verified live end-to-end: real fetch/render for a League activity
  player, a My Team roster player (with position/team subtitle), and a
  completed 2025 Matchups player (real "Season stats" row); Escape key,
  clicking the overlay, and the close button all close it; D/ST rows have
  no trigger; zero triggers found on Franchise or Record Book pages; no
  horizontal overflow at 375px width. `tsc --noEmit` and `pnpm build` both
  clean, no console errors.

### Refined (2026-08-27)

- **Replaced ESPN's position/draft rank/ownership% stat block** with the
  player's real PPG, position rank in PPG, and age — all sourced from our
  own data instead of ESPN's generic-scoring stats. PPG/rank come from a
  new full-season scan (`lib/playerGameLog.ts:fetchPlayerSeasonData`) of
  the same `matchups/week-N.json` files the game log itself reads — while
  scanning for the target player it tallies every other player at the
  same position too, so a season-wide points-per-game rank falls out for
  free. Age comes from a genuinely new backend output, **`player_ages.json`**
  (`valuation.ages_by_name()` + `parse.ages_by_pid()`) — KTC's dynasty-
  rankings `playersArray` carries a real `age` field right alongside
  `oneQBValues.value`, confirmed live (e.g. `24.4`), so this piggybacks on
  the exact same already-scheduled 12h KTC fetch, zero extra requests.
  KTC itself can't be fetched client-side (no CORS headers, confirmed —
  unlike the ESPN endpoint the rest of the card uses), which is why this
  needed a real backend addition instead of another live browser fetch.
- **Injury status investigated, disregarded** — checked both this app's
  own weekly box scores (no per-week injury field ever recorded) and the
  ESPN overview endpoint's full raw response (only generic "team injuries
  page" links, no per-game designation) — genuinely not available from
  either source on file, so this was dropped per the explicit fallback
  instruction rather than faked.
- **Game log**: now week 1 first (was most-recent-first), always shows
  all 17 weeks even with no data ("Data not available", not just a
  missing row), and includes which franchise held the player that week
  (linked to its Franchise page). Moved to the bottom of the card, below
  the ESPN content — season selector moved up next to the new PPG/rank/
  age block and now drives BOTH sections together (one shared season,
  not two that could drift out of sync).
- Verified live: real PPG/rank/age for an active 2025 player (e.g. a real
  WR1 season correctly ranked #1 of ~78 at the position); switching the
  season selector to a year before a player's career updates BOTH the
  stat block (PPG/rank show "—", age stays — it's not season-scoped) AND
  the game log (all 17 weeks "Data not available") together; real
  franchise names/links render per week; no horizontal overflow at 375px
  (the 5-column game log table scrolls in its own `.table-wrap`, not the
  page). `tsc --noEmit` and `pnpm build` clean, no console errors. Ingest
  rebuild (`--offline`) confirmed timestamp-only diff across every
  existing file plus the one new `player_ages.json`.

- Dynasty Power Rankings variant
- League-wide positional trends over time (multi-week chart on top of the
  existing single-snapshot heatmap) — parked, Tommy's not sold it's needed.

## League dashboard ideas (2026-08-24)

- **Waiver wire activity leaderboard** — this league doesn't use FAAB, but
  waiver activity is heavy; Tommy wants to see who's gotten the most points
  from waiver pickups and which individual adds were the best value. This
  is almost entirely free once picked up: `ownership.json`'s stints already
  track `acquired_via` ("waiver"/"fa") and `points_started` per stint —
  the exact same computation that already powers the Franchise page's
  "roster legends" (career value leader etc.), just filtered to a
  different `acquired_via` value instead of "trade"/"draft". Overlaps with
  the "recent transactions impact tracker" idea below — could ship as one
  feature (an all-time leaderboard + a "recent" filtered view) rather than
  two.

## From Tommy (2026-08-15) — dynasty tenure stats

This is a 17-keeper dynasty league, so plenty of players have been on the
same roster for years. Wants ways to surface that:

- **Career value leader** — which player(s) have given a team the most
  value over their whole tenure on that roster (not just this season).
- **Biggest headache** — most points under projection, tallied across every
  season a player's been rostered (a career-long version of the existing
  single-week `bust` superlative).
- **Favorite stashes** — players who've been rostered the longest with the
  fewest actual starts (kept purely for speculative future value).

All three need the same underlying thing, which doesn't exist yet: a
continuous per-player "who owned this player, and was he started or
benched, in every week going back to when they joined the roster" timeline.
The raw ingredients are already in the data (manual drafts, manual trades,
ESPN waiver/FA activity) — nobody's stitched them into one ownership
timeline yet. Worth building that once as a shared primitive rather than
solving it three separate times; several of the ideas below need the exact
same thing.

## Implemented (was "Recommended," reconciled 2026-09-29)

Both "Recommended" sections below were written 2026-08-24 and never
pruned as their own ideas shipped — by the 2026-09-29 site audit, 5 of
the 7 were already built (3 of THOSE were also separately sitting in
`## Declined` above, flatly contradicting this list). Reconciled here;
see each feature's real code/DATA.md section for what actually shipped
rather than what was originally proposed.

- **Trade grades** — built (`ingest/trade_grades.py` → `trades.json` →
  `TradesPage.tsx`; DATA.md's `trades.json` section).
- **Pick futures board** — built (`ingest/pick_tracking.py` →
  `pick_futures.json` → `PickFuturesPage.tsx`).
- **Contend/rebuild spectrum** — built (`ingest/spectrum.py` →
  `spectrum.json` → `ContendRebuildTable.tsx`).
- **A real "Franchise" page per team** — built (`FranchisePage.tsx`).
- **Draft class survival rate** — declined, see `## Declined` above.
- **"On this day" callouts** — declined, see `## Declined` above.
- **League Constitution page** — declined, see `## Declined` above.

## Recommended (still open)

- **Dynasty Power Rankings** — the current Power Rankings are single-season
  (all-play, points-for, trend, roster). A dynasty variant blending in
  current roster dynasty value + held draft-pick capital would answer a
  different, very dynasty-specific question: who's actually building the
  best long-term team, not just who's winning this year.
- **Division Pro Bowl (added 2026-09-29)** — an idea for NFL week 18
  (already inside the refresh schedule's window even though it's after
  this league's own championship — see `generate_refresh_schedule.py`'s
  docstring). The two divisions face off as an all-star exhibition: each
  team in a division contributes real players to that division's combined
  all-star roster (some real selection mechanism TBD — best remaining
  redraft value? a vote? highest scorer at each position across the
  division?), and the site tracks the resulting Southside-vs-Westside
  matchup like a real one. Not scoped yet — needs a selection rule, a
  scoring format decision (real week 18 stats? something else?), and a
  UI treatment distinct enough from a real matchup to not be confusing.

## Structural note

If more than one or two of the "career tenure" ideas get greenlit, build
the roster-ownership timeline as its own ingest-side primitive first
(likely a new `ownership_history` computed structure, probably keyed by
team_id/player_id/week), then layer the individual stats on top — cheaper
than solving the same underlying problem three separate times.
