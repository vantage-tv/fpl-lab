"""FPL Lab live gameweek: every player's live points with provisional bonus, and which matches are over, written to
site/live.json. Each device applies its own team's captain, chips and auto-subs (liveMine in site/index.html).
This is the backup: the app asks the relay's /live.json (worker/src/live.js) every 30 seconds and uses this file when that fails.

Runs while matches are on (.github/workflows/live.yml, started by timer/). Uses only public FPL endpoints.
    python engine/live.py --out site/live.json
"""
import argparse, json, os, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fpl_engine import API, fpl_session   # noqa: E402

POS_LIMITS = {1: (1, 1), 2: (3, 5), 3: (2, 5), 4: (1, 3)}


def provisional_bonus(fixture):
    """3, 2 and 1 bonus points from one match's BPS table, shared on ties, as FPL awards them."""
    rows = []
    for st in fixture.get("stats", []):
        if st.get("identifier") == "bps":
            rows = [(r["element"], r["value"]) for side in ("h", "a") for r in st.get(side, [])]
    rows.sort(key=lambda r: -r[1])
    out, awarded, i = {}, 0, 0
    values = sorted({v for _, v in rows}, reverse=True)
    for v in values:
        if awarded >= 3 or v <= 0:
            break
        tied = [e for e, val in rows if val == v]
        pts = 3 - awarded
        for e in tied:
            out[e] = pts
        awarded += len(tied)
    return out


BONUS_FROM = 20   # minutes: FPL shows provisional bonus from here


def bonus_to_add(fixtures, elements):
    """{player: bonus FPL's totals don't have yet}. Each match's bonus is FPL's own once it has given any (in the players' points, or in
    the match's list), otherwise ours; what a player's points already include is then taken off, so none is lost or counted twice.
    The same rules as build() in worker/src/live.js."""
    given, longest, had = {}, {}, {}
    for e in elements:
        explain, own = e.get("explain") or [], {}
        for x in explain:
            for s in x.get("stats") or []:
                if s["identifier"] == "bonus" and s.get("points"):
                    own[x["fixture"]] = own.get(x["fixture"], 0) + s["points"]
                elif s["identifier"] == "minutes":
                    longest[x["fixture"]] = max(longest.get(x["fixture"], 0), s.get("value") or 0)
        split = sum(own.values())
        had[e["id"]] = max(split, (e.get("stats") or {}).get("bonus") or 0)
        if had[e["id"]] > split and len(explain) == 1:           # in his bonus, but not broken down by match: he has only one
            own[explain[0]["fixture"]] = had[e["id"]]
        for f, b in own.items():
            given.setdefault(f, {})[e["id"]] = b
    due = {}
    for f in fixtures:
        listed = {r["element"]: r["value"] for st in f.get("stats") or [] if st["identifier"] == "bonus" for side in ("h", "a") for r in st.get(side) or [] if r["value"]}
        on = f.get("started") and max(f.get("minutes") or 0, longest.get(f["id"], 0)) >= BONUS_FROM
        for e, b in (given.get(f["id"]) or listed or (provisional_bonus(f) if on else {})).items():
            due[e] = due.get(e, 0) + b
    return {e: b - had.get(e, 0) for e, b in due.items() if b > had.get(e, 0)}


CODES = {"minutes": "m", "goals_scored": "g", "assists": "a", "clean_sheets": "c", "goals_conceded": "gc", "own_goals": "og", "penalties_saved": "ps",
         "penalties_missed": "pm", "yellow_cards": "y", "red_cards": "r", "saves": "s", "bonus": "b", "defensive_contribution": "d"}


def breakdown(explain):
    """FPL's own account of a player's points, one list a match: [match, code, value, points, ...]. The same as breakdown() in worker/src/live.js."""
    out = []
    for x in explain or []:
        row = [x["fixture"]]
        for s in x.get("stats") or []:
            if s.get("points") or (s["identifier"] == "minutes" and s.get("value")):
                row += [CODES.get(s["identifier"], s["identifier"]), s.get("value") or 0, s.get("points") or 0]
        if len(row) > 1:
            out.append(row)
    return out


def valid_xi(xi, pos_of):
    count = {1: 0, 2: 0, 3: 0, 4: 0}
    for e in xi:
        count[pos_of[e]] += 1
    return all(lo <= count[k] for k, (lo, hi) in POS_LIMITS.items()) and len(xi) == 11


def auto_subs(picks, played, finished_team, pos_of, team_of):
    """FPL's auto-sub rules: a starter who didn't play, once his match is over, is replaced by the first
    bench player (in order) who did play and keeps a valid formation. The goalkeeper only swaps with the reserve keeper."""
    xi = [p["element"] for p in picks if p["position"] <= 11]
    bench = [p["element"] for p in sorted(picks, key=lambda p: p["position"]) if p["position"] > 11]
    subs = []
    for out in list(xi):
        if played.get(out) or not finished_team.get(team_of.get(out)):
            continue
        for b in list(bench):
            if not played.get(b):
                continue
            if (pos_of[out] == 1) != (pos_of[b] == 1):
                continue
            trial = [b if e == out else e for e in xi]
            if pos_of[out] == 1 or valid_xi(trial, pos_of):
                xi, subs = trial, subs + [dict(out=out, **{"in": b})]
                bench.remove(b)
                break
    return xi, subs


def extras(folder):
    """A live run publishes the whole site folder again, so the small files a data run makes from data.json have to be made
    again too: mcp.json (the Claude and ChatGPT connector), status.json (the timer) and, once notifications are on, news.json
    (push/). Takes a second or two."""
    import fpl_engine as eng
    folder = Path(folder)
    data = json.loads((folder / "data.json").read_text(encoding="utf-8"))
    for name, make in (("mcp.json", "mcp_export"), ("status.json", "status_export"), ("news.json", "news_export")):
        fn = getattr(eng, make, None)
        if fn is None:
            print(f"{name}: this version of the engine doesn't make it"); continue
        try:
            made = fn(data)
            if made is None:
                continue                              # news.json while notifications are off
            text = json.dumps(eng.json_safe(made), separators=(",", ":"), default=str, allow_nan=False)
            (folder / name).write_text(text)
            print(f"{name}: rebuilt from data.json ({len(text) // 1024} KB)")
        except Exception as e:
            print(f"::warning::{name} not rebuilt: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--extras", metavar="FOLDER", help="only rebuild the small files (mcp.json, status.json, news.json) from FOLDER/data.json")
    ap.add_argument("--team-id", default=os.environ.get("FPL_TEAM_ID"))
    ap.add_argument("--private", action="store_true", help="also write your own live score (never on the public site)")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "site" / "live.json"))
    a = ap.parse_args()
    if a.extras:
        return extras(a.extras)
    s = fpl_session()
    boot = s.get(f"{API}/bootstrap-static/", timeout=20).json()
    cur = next((e for e in boot["events"] if e.get("is_current")), None)
    if not cur:
        print("No gameweek in progress"); return
    gw = cur["id"]
    pos_of = {e["id"]: e["element_type"] for e in boot["elements"]}
    team_of = {e["id"]: e["team"] for e in boot["elements"]}
    live = s.get(f"{API}/event/{gw}/live/", timeout=20).json()
    fixtures = s.get(f"{API}/fixtures/?event={gw}", timeout=20).json()
    stats = {e["id"]: e["stats"] for e in live.get("elements", [])}
    bonus = bonus_to_add(fixtures, live.get("elements", []))
    told = {e["id"]: breakdown(e.get("explain")) for e in live.get("elements", [])}
    finished_team = {t["id"]: True for t in boot.get("teams", [])}      # a club without a match has nothing left to play
    for f in fixtures:
        done = f.get("finished") or f.get("finished_provisional")
        for t in (f["team_h"], f["team_a"]):
            finished_team[t] = finished_team.get(t, True) and bool(done)
    out = dict(gw=gw, updated=datetime.now(timezone.utc).isoformat(timespec="seconds"),
               done=all(f.get("finished") or f.get("finished_provisional") for f in fixtures),   # every match over
               final=all(f.get("finished") for f in fixtures),                                    # bonus confirmed too
               players={e: dict(pts=st["total_points"] + bonus.get(e, 0), mins=st["minutes"], **({"b": bonus.get(e, 0) + (st.get("bonus") or 0)} if bonus.get(e) or st.get("bonus") else {}), **({"x": told[e]} if told.get(e) else {}))
                        for e, st in stats.items() if st["minutes"] or st["total_points"]},
               # v6.49: which teams' matches are over, so each device can apply auto-subs to its own team
               tdone={t: bool(v) for t, v in finished_team.items()})
    # The site is public, so a manager's own score is never written here; the app works it out on the device
    # (liveMine in site/index.html, the same rules as auto_subs below). --team-id is kept for local testing only.
    if a.team_id and a.private:
        pk = s.get(f"{API}/entry/{a.team_id}/event/{gw}/picks/", timeout=20).json()
        picks = pk.get("picks", [])
        played = {e: stats.get(e, {}).get("minutes", 0) > 0 for e in pos_of}
        chip = pk.get("active_chip")
        xi, subs = (auto_subs(picks, played, finished_team, pos_of, team_of) if chip != "bboost" else ([p["element"] for p in picks], []))
        mult = {p["element"]: p["multiplier"] for p in picks}
        cap = next((p["element"] for p in picks if p.get("is_captain")), None)
        vice = next((p["element"] for p in picks if p.get("is_vice_captain")), None)
        if cap and not played.get(cap) and finished_team.get(team_of.get(cap)) and vice:
            mult[vice], mult[cap], cap = mult.get(cap, 2), 0, vice          # vice-captain takes over
        pts = lambda e: stats.get(e, {}).get("total_points", 0) + bonus.get(e, 0)
        players = [dict(id=e, pts=pts(e), mult=(mult.get(e, 1) or 1) if e in xi else 0, played=played.get(e, False)) for e in [p["element"] for p in picks]]
        hits = pk.get("entry_history", {}).get("event_transfers_cost", 0)
        total = sum(x["pts"] * x["mult"] for x in players) - hits
        out["my"] = dict(total=total, hits=hits, captain=cap, captain_pts=pts(cap) if cap else 0, mult=mult.get(cap, 2) if cap else 2,
                         bonus=sum(bonus.get(e, 0) for e in xi), subs=subs, players=players, chip=chip)
    Path(a.out).write_text(json.dumps(out, separators=(",", ":")))
    print(f"Wrote {a.out}: GW{gw}" + (f", {out['my']['total']} points" if "my" in out else ""))


if __name__ == "__main__":
    main()
