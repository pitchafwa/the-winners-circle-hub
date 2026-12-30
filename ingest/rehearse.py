"""Play the year forward on a scratch copy and check the season rolls over by itself. Nothing real is written or committed.

    gh workflow run rehearse.yml  (or python rehearse.py)     March, then July / early September / week 2, plus July with a failed fetch and with an empty cache

ESPN has no league for the new year yet, so this season's stands in for it: finished for March, renewed with nothing
played for July and September, week 1 played for week 2. From next March on the stand-in is still used, so results
don't depend on when this is run. The copies are left in the temp folder.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOLATILE = {"generated_at", "fetched_at", "updated_at", "valuation_updated_at"}


def child(day: str, old: int, week: int, broken: bool, script: str, args: list[str]):
    """In the copy: move the clock, stand in for ESPN's new season, run one script."""
    import numpy  # noqa: F401  before the clock moves
    import requests
    shift, real = _dt.datetime.fromisoformat(day + "T12:00") - _dt.datetime.now(), _dt.datetime

    class DT(real):
        @classmethod
        def now(cls, tz=None):
            t = real.now(tz) + shift
            return cls(t.year, t.month, t.day, t.hour, t.minute, t.second, t.microsecond, tzinfo=t.tzinfo)

    class D(_dt.date):
        @classmethod
        def today(cls):
            t = real.now() + shift
            return cls(t.year, t.month, t.day)
    _dt.datetime, _dt.date = DT, D
    new, get, year_ms, opened = old + 1, requests.get, 364 * 86400_000, day[5:7] >= "07"

    def finish(j):
        for m in j.get("schedule") or []:
            if m.get("winner") == "UNDECIDED":
                m["winner"] = "HOME"
        if "scoringPeriodId" in j and "status" in j:
            j["scoringPeriodId"] = 19
        return j

    def renew(j, params):
        if "transactions" in j:
            j["transactions"] = [t for t in j["transactions"] if t.get("scoringPeriodId", 99) < week]
        if "proTeams" in (j.get("settings") or {}):
            for t in j["settings"]["proTeams"]:
                for games in t.get("proGamesByScoringPeriod", {}).values():
                    for g in games:
                        g["date"] += year_ms
        if "draftDetail" in j:
            j["draftDetail"] = {"drafted": False}
        j["schedule"] = [m for m in j.get("schedule") or [] if m.get("playoffTierType", "NONE") == "NONE"]
        won = {}
        for m in j["schedule"]:
            sides = [m[s] for s in ("home", "away") if s in m]
            if m["matchupPeriodId"] < week:
                for s, side in zip(("HOME", "AWAY"), sides):
                    won[side["teamId"]] = (s == m["winner"], side.get("totalPoints", 0))
            else:
                m["winner"] = "UNDECIDED"
                for side in sides:
                    side["totalPoints"] = 0
        for t in j.get("teams") or []:
            t["rankCalculatedFinal"] = 0
            if "record" in t:
                w, pts = won.get(t["id"], (None, 0))
                t["record"]["overall"].update(wins=int(w is True), losses=int(w is False), ties=0, pointsFor=pts, pointsAgainst=0)
                t["record"].get("division", {}).update(wins=0, losses=0, ties=0)
        if "status" in j:
            j["scoringPeriodId"] = week
            j["status"].update(currentMatchupPeriod=max(week, 1), latestScoringPeriod=week, previousSeasons=[*j["status"]["previousSeasons"], old])
        return j

    def go(url, *a, **k):
        r_new = f"/seasons/{new}" in url
        if "fantasy.espn.com" not in url or not (r_new or f"/seasons/{old}" in url):
            return get(url, *a, **k)
        out = requests.Response()
        if r_new and not opened:
            out.status_code, out._content = 404, b"{}"
            return out
        view = str((k.get("params") or {}).get("view", url))
        if broken and r_new and "mTransactions2" in view:
            out.status_code, out._content = 500, b"{}"
            return out
        r = get(url.replace(f"/seasons/{new}", f"/seasons/{old}"), *a, **k)
        if not r.ok:
            return r
        j = json.loads(re.sub(rf'"seasonId":\s*{old}\b', f'"seasonId":{new}', r.text)) if r_new else r.json()
        if isinstance(j, dict):
            j = renew(j, k) if r_new else finish(j)
        out.status_code, out._content, out.encoding = 200, json.dumps(j).encode(), "utf-8"
        return out
    requests.get = go

    sys.path.insert(0, str(Path(script).parent))
    import urllib.error
    import config
    import season as clock

    def via(url):
        r = requests.get(url, cookies={"espn_s2": config.ESPN_S2, "SWID": config.SWID} if config.ESPN_S2 else None)
        if not r.ok:
            raise urllib.error.HTTPError(url, r.status_code, "", None, None)
        return r.json()
    clock._get = via
    if Path(script).name == "season.py":            # run_path would load a second copy that asks ESPN for real
        print("GATE", clock.worth_refreshing(), "NEXT", clock.next_ready())
        return
    sys.argv = [script, *args]
    runpy.run_path(script, run_name="__main__")


def same(a, b):
    """Equal apart from time stamps."""
    if isinstance(a, dict) and isinstance(b, dict):
        return all(same(a.get(k), b.get(k)) for k in (a.keys() | b.keys()) - VOLATILE)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


def main():
    import config
    old = max(int(p.parent.name) for p in config.DATA_DIR.glob("[0-9]*/meta.json"))
    new = old + 1
    top = Path(tempfile.mkdtemp(prefix="hub_rehearsal_"))
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "FANTASYPROS_API_KEY": "", "SEASON": "",
           "ESPN_S2": config.ESPN_S2 or "", "SWID": config.SWID or ""}
    bad = []

    def copy(src: Path, name: str) -> Path:
        dst = top / name
        shutil.copytree(src / "ingest", dst / "ingest", ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache"))
        shutil.copytree(src / "web/public/data", dst / "web/public/data")
        shutil.copytree(src / ".github", dst / ".github")
        return dst

    def free_gb():
        if os.name != "nt":
            return 9
        import ctypes

        class M(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in ("total", "free", "tp", "ap", "tv", "av", "ae")]
        m = M(n=ctypes.sizeof(M))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.free / 2**30

    def run(dst: Path, day: str, week=0, broken=False, script="build.py", args=()):
        if free_gb() < 1.6:
            sys.exit("Under 1.6 GB of memory free: run the Rehearse workflow on GitHub instead.")
        t = time.time()
        p = subprocess.run([sys.executable, str(HERE / "rehearse.py"), "--child", day, str(old), str(week), str(int(broken)), str(dst / "ingest" / script), *args],
                           cwd=dst / "ingest", env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
        (dst / f"{day}-{script}.log").write_text(p.stdout + p.stderr, encoding="utf-8")
        if p.returncode:
            bad.append(f"{dst.name} {day} {script}")
        print(f"{'FAIL' if p.returncode else 'ran '} {dst.name} {day} {script} {time.time() - t:.0f}s" + (" " + p.stderr[-600:] if p.returncode else ""), flush=True)
        return p.stdout

    def check(what, ok):
        print(f"  {'ok  ' if ok else 'FAIL'} {what}", flush=True)
        if not ok:
            bad.append(what)

    def data(dst, rel):
        return json.loads((dst / "web/public/data" / rel).read_text(encoding="utf-8"))

    def changed(a: Path, b: Path, season: int) -> list[str]:
        x, y = a / f"web/public/data/{season}", b / f"web/public/data/{season}"
        names = {str(p.relative_to(r)) for r in (x, y) for p in r.rglob("*.json")}
        # draft.json also moves with today's player values
        return sorted(n for n in names if n != "draft.json" and not ((x / n).exists() and (y / n).exists() and same(json.loads((x / n).read_text(encoding="utf-8")), json.loads((y / n).read_text(encoding="utf-8")))))

    def rolled(dst, label, weeks, before):
        s = data(dst, "seasons.json")
        if not (dst / f"web/public/data/{new}/meta.json").exists():
            return check(f"{label}: {new} started: " + " | ".join(x for x in "".join(p.read_text(encoding="utf-8") for p in dst.glob("*.log")).splitlines() if "ERROR" in x or "NOT STARTED" in x)[:600], False)
        m = data(dst, f"{new}/meta.json")
        check(f"{label}: opens on {new}, {len(s['seasons'])} seasons listed", s["default_season"] == new and [x["season"] for x in s["seasons"]] == list(range(new, 2011, -1)))
        check(f"{label}: {new} weeks played {m['completed_weeks']}, started {m['season_started']}", m["completed_weeks"] == weeks and m["season_started"] == bool(weeks))
        for y in (old, old - 1):
            diff = changed(before, dst, y)
            check(f"{label}: {y}'s pages unchanged {diff[:6]}", not diff)
        f = [json.loads((dst / "ingest" / n).read_text(encoding="utf-8")) for n in ("frozen_history.json", "frozen_ownership.json")]
        check(f"{label}: {old} saved for good", all(str(old) in x for x in f))
        check(f"{label}: playoff odds for all teams", len(data(dst, f"{new}/sim.json")["teams"]) == m["team_count"])
        board = data(dst, "pick_futures.json")["board"]
        check(f"{label}: pick board {sorted({p['season'] for p in board})}, {new} order set", {p["status"] for p in board if p["season"] == new} <= {"projected", "resolved"})
        check(f"{label}: badges for {old}", any(b["season"] == old for t in data(dst, "badges.json")["teams"].values() for b in t))

    real = HERE.parent
    march = copy(real, "march")
    run(march, f"{new}-03-10")
    m, s = data(march, f"{old}/meta.json"), data(march, "seasons.json")
    check(f"March: stays on {old}, over, {len(m['completed_weeks'])} weeks", s["default_season"] == old and m["season_over"] and len(m["completed_weeks"]) == 17 and not (march / f"web/public/data/{new}").exists())
    check(f"March: {old - 1}'s pages unchanged", not changed(real, march, old - 1))
    check("March: next draft's order is set", {p["status"] for p in data(march, "pick_futures.json")["board"] if p["season"] == new} == {"projected"})
    check("March: nothing to refresh next day", "GATE False NEXT None" in run(march, f"{new}-03-11", script="season.py"))
    check("April: refreshed once a month", "GATE True" in run(march, f"{new}-04-10", script="season.py"))
    check("July: refresh starts the new season", f"GATE True NEXT {new}" in run(march, f"{new}-07-15", script="season.py"))

    year, failed, empty = (copy(march, n) for n in ("year", "failed", "empty"))
    for d in (empty / "ingest/.cache").glob("20*"):
        shutil.rmtree(d)

    def keep(name):
        if os.getenv("REHEARSAL_OUT"):
            shutil.copytree(year / "web/public/data", Path(os.environ["REHEARSAL_OUT"]) / name)

    def whole_year():
        run(year, f"{new}-07-15")
        rolled(year, "July", [], march)
        keep("july")
        run(year, f"{new}-09-05")
        rolled(year, "September", [], march)
        run(year, f"{new}-09-05", script="generate_refresh_schedule.py", args=("--write",))
        yml = (year / ".github/workflows/refresh.yml").read_text(encoding="utf-8")
        check(f"September: refresh times follow {new}'s games", f"{new}-09" in yml and f"{old}-09-1" not in yml.split("BEGIN GENERATED")[1].split("END GENERATED")[0])
        run(year, f"{new}-09-16", week=2)
        rolled(year, "Week 2", [1], march)
        keep("week2")

    def fetch_fails():
        run(failed, f"{new}-07-15", broken=True)
        check(f"Failed fetch: stays on {old}", data(failed, "seasons.json")["default_season"] == old and not (failed / f"web/public/data/{new}").exists() and not changed(march, failed, old))

    def cache_lost():
        run(empty, f"{new}-07-15")
        rolled(empty, "Empty cache", [], march)
    with ThreadPoolExecutor(3) as ex:
        for f in [ex.submit(x) for x in (whole_year, fetch_fails, cache_lost)]:
            f.result()
    print("copies left in", top)
    print("ALL OK" if not bad else f"{len(bad)} PROBLEM(S): {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5] == "1", sys.argv[6], sys.argv[7:])
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.exit(main())
