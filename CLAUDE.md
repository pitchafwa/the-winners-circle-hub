# League Hub (The Winner's Circle, fantasy football)

Fantasy-football almanac for ESPN league 29471 ("The Winner's Circle"): Python pulls and computes everything into static JSON; a React site reads it.

**Read first:** `README.md`, `DECISIONS.md`, `DATA.md` (shape of every generated file) and `BACKLOG.md` (approve one at a time).

- Live on GitHub Pages; `.github/workflows/deploy-pages.yml` deploys on every push to `main` (code pushes and the refresh bot's data commits).
- **Don't commit data rebuilt locally** (`web/public/data/`); it conflicts with the bot. Discard it.
- Recording a trade never moves players; rosters come only from ESPN. "Clinches" means mathematically clinched, never a probability threshold.
- The draft report card's valuation source is never named anywhere in the app or docs (Tommy's request).
- **The season is never typed in**: `config.SEASON` is the newest published one and moves on by itself (`ingest/season.py`; README, The new season). Rehearse with `gh workflow run rehearse.yml`.
- `uv` isn't reliably on PATH: call the venv's Python (`ingest/.venv/Scripts/python.exe`) directly.
- Local dev: `pnpm dev` in `web/` → http://localhost:8888 (launch.json entry `league-hub`).
- Repo: private `pitchafwa/the-winners-circle-hub`.
