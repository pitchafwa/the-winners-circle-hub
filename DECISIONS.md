# League Hub — Decisions

Choices made with Tommy and why. Written up 2026-12-05 from the 2026-09 to
2026-11 sessions. How things work is in [`DATA.md`](DATA.md); what's still open
is in [`BACKLOG.md`](BACKLOG.md).

## Refreshing data

- **An outside scheduler (cron-job.org) drives refreshes.** GitHub's own
  `schedule:` trigger silently stopped firing several times in 2026 (offsetting
  cron minutes helped but didn't fix it). Tommy wanted a fix needing no ongoing
  manual work. cron-job.org was chosen over Google Cloud Scheduler (needs a
  billing card) and Cloudflare cron (needs code, and ran late in reports).
- **It's a dumb ping; the workflow decides.** It fires every 5 minutes on a
  static window and sends `repository_dispatch` `external-heartbeat`.
  `is_game_time.py` skips the real work outside games, so no second copy of the
  NFL schedule has to be kept in sync on a third party. The guard fails open.
- The year-round GitHub cron fallbacks use only a month check (September to
  January), deliberately not the cached schedule, so they still work if that
  data goes stale. Manual "Run workflow" always runs.
- **No concurrency limit on `refresh.yml`** (Tommy: keep live updating fast even
  if runs overlap). A very long game outside the window is accepted too.
- Refresh windows running into NFL week 18 are fine.
- **The season moves on by itself** (2026-12-30, `ingest/season.py`), once the
  finished one is published in full and the new one has rosters, a league
  schedule and the NFL schedule. Renewal alone (late March in 2026) isn't enough:
  the page would show an empty season for weeks.
- A season someone picked in the menu is forgotten when a new season starts, so
  nobody stays stuck on last year.

## Historical player values

- **The KTC archive tops itself up** (Tommy, 2026-12-30), at most once a day, in the
  cloud. A saved value never changes; only new days and blanks are added. If the sheet
  is down or looks rearranged, the saved copy stays. It had stopped at 2026-09-01.

- **Current values come from FantasyCalc** (Tommy, 2026-12-30). KTC's page had moved its
  list to a path its robots file disallows; values were stuck from 2026-09-08 and blank
  from 2026-11-23. FantasyCalc's scale is steeper, so its values are put on the archive's
  scale using the players both list (`valuation._on_ktc_scale`; typical miss about 230 for
  anyone worth 3,000 or more, late-round picks run a little high). The archive's trade-day
  value always comes first; a player or pick it doesn't list uses today's value.
- An empty list from a source is never saved over the last good one.

## Standings, seeding and badges

- Standings follow ESPN's seeding. A points-for sort for tied records was built
  and then reverted at Tommy's request.
- One tiebreak implementation (`ingest/tiebreak.py`), matching ESPN's documented
  order. Only the first rule (head-to-head) is visible in ESPN's API; the rest
  assume the commissioner hasn't reordered them.
- No matchup ties exist in this league: an exact score tie goes to the home team.
- **"Clinches" means mathematically clinched**, never a probability threshold.
  It under-claims when only points-for could settle a tie.
- "Must Win" stays probability-based: it's fine as plain "really need it" wording.
- Playoff-swing badges show from week 3.

## Live projections

- One shared model (`parse.best_live_estimate`) feeds both matchup cards and My
  Team. Two separate copies had drifted and broke the fire/ice icons.

## Draft pick values

- Next year's picks are priced from the live season's simulated **draft slot**
  (non-playoff teams first, then by playoff exit), not final standing.
- Two years out uses a labeled estimate (`future_strength.py`): current roster
  55%, dynasty roster 30%, next year's pick capital 15%, with a wide spread.
  The weights are a judgment call.
- The value column is LM Tools only. The already-drafted class is hidden by
  default but kept, because knowing who had whose pick is useful.
- Contend/rebuild uses the same pick values. Trade grades intentionally keep
  historical values from the trade date.

## Draft order

- Missed the playoffs first (worst record, then head-to-head, then fewest
  points), then playoff teams by the round they went out in, champion last;
  same round goes by that same record order. ESPN's final rank is not used: it
  counts the 3rd and 5th place games, which don't count here (2026-12-26).
- One implementation (`draft_order.record_order`), used by the real order and
  the simulated one.

## Trade entry

- **Since 2026-12-26, trades and pick changes come only from the TWC App**
  (`ingest/twc_feed.py`). Hand entry is off, so there is one official record.
  The old pages (`TradeEntryPage`, `PickAdminPage`, `lib/githubTrades.ts`) are
  kept but not linked. The notes below describe that older flow.

- Rebuilt to run on the live site with no LLM parsing; it commits only
  `ingest/manual_trades.json` through GitHub with a token kept in the browser.
  The old local flow rewrote dozens of data files and collided with the bot's
  refresh commits.
- Recording a trade never moves players; rosters come only from ESPN. The
  "already processed in ESPN" switch lists players from the receiving team.
- Tommy runs rebuilds manually or waits for the next refresh; that's fine.

## Site

- Dark mode reloads the page on toggle, because charts read colors once.
- Accepted as is: the casual admin password gate, the Anthropic key kept in the
  browser for the weekly-summary tool, modal and keyboard-sorting accessibility
  gaps, and limited test coverage unless a fix is easy.

## Lessons

- The raw ESPN cache (`ingest/.cache/`) is per machine and gitignored. The
  laptop's copy goes stale while the cloud keeps refreshing.
- Don't commit data rebuilt locally; it conflicts with the bot. Discard it
  (after checking `git status`) or let the refresh workflow produce it.
- A weekly workflow with no commits isn't necessarily broken: check its run
  history first.
- `injuryStatus` in cached box scores reflects when the file was pulled, not
  necessarily that week, and ESPN zeroes the projection of a ruled-out player.
- Tommy likes audits as numbered lists to approve item by item, and to see
  numbers before a new analysis is built into the site.
- A hand-typed player name can belong to two players. Matching prefers whoever
  was on this league's rosters or lineups (`parse.merge_names`). A saved season
  in `frozen_ownership.json` keeps a wrong match until patched by hand.
- Freeze copies of stints, never the live dicts. Until 2026-12-28 the saved
  `open_stints` for 2017-2024 absorbed every later season's weeks. The site was
  unaffected (replay only keeps the latest one, 2025, which was clean). Those
  eight were repaired the same day; site output was identical before and after.
