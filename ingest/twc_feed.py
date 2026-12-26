"""Trades and pick ownership from the TWC App, the league's official record.

Rewrites manual_trades.json before each build: the TWC App's trades (ids
"twc-<n>") replace the ones from the last sync, so an undone trade goes away
by itself, and its pick holders replace the ledger for every draft year it
covers. Trades entered here before the switch, and older draft years, stay.

    python twc_feed.py --check   exit 0 if the feed has something new
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

FEED = "https://twc-app.tommy-valtin.workers.dev/api/feed"
PATH = Path(__file__).resolve().parent / "manual_trades.json"


def _ord(n: int) -> str:
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n, 'th') }"


def merge(manual: dict, feed: dict) -> dict:
    if feed.get("version") != 1 or not feed.get("years"):
        raise ValueError("unexpected feed")
    trades = [t for t in manual.get("trades", []) if not str(t.get("id", "")).startswith("twc-")]
    for t in sorted(feed["trades"], key=lambda t: t["id"]):
        assets = [
            {"player": a["player"], "player_id": a["player_id"], "from": a["from"], "to": a["to"]} if "player" in a
            else {"pick": f"{a['season']} {_ord(a['round'])}", "from": a["from"], "to": a["to"]}
            for a in t["assets"]
        ]
        trades.append({"id": f"twc-{t['id']}", "season": t["season"], "date": t["date"], "week": t["week"],
                       "teams": sorted(t["teams"]), "assets": assets})

    key = lambda p: (p["season"], p["round"], p["original_team_id"])  # noqa: E731
    before = {key(p): p for p in manual.get("pick_ownership", [])}
    ledger = [p for p in manual.get("pick_ownership", []) if p["season"] not in feed["years"]]
    for p in sorted(feed["picks"], key=lambda p: (p["season"], p["round"], p["original"])):
        entry = {"season": p["season"], "round": p["round"], "original_team_id": p["original"], "owned_by_team_id": p["owner"]}
        old = before.get(key(entry))
        if p.get("trade"):
            entry |= {"via": f"traded {p['date']}", "trade_id": f"twc-{p['trade']}"}
        elif p.get("date"):
            entry["via"] = f"set by a commissioner {p['date']}"
        elif old and old["owned_by_team_id"] == p["owner"]:
            entry = old  # from before the switch: keep how it got there
        else:
            entry["via"] = ""
        ledger.append(entry)
    return {**manual, "trades": trades, "pick_ownership": ledger}


def _read() -> tuple[dict, dict]:
    manual = json.loads(PATH.read_text(encoding="utf-8"))
    req = urllib.request.Request(FEED, headers={"User-Agent": "league-hub"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return manual, merge(manual, json.load(r))


def sync() -> bool:
    """True if something changed. If the TWC App can't be read, the last copy stays."""
    try:
        manual, new = _read()
    except Exception as e:  # noqa: BLE001
        print(f"TWC App feed not read, keeping the last copy: {e}", file=sys.stderr)
        return False
    if new == manual:
        return False
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(PATH)
    return True


if __name__ == "__main__":
    if "--check" in sys.argv:
        try:
            manual, new = _read()
        except Exception as e:  # noqa: BLE001
            sys.exit(f"TWC App feed not read: {e}")
        sys.exit(0 if new != manual else 1)
    print("updated" if sync() else "no change")
