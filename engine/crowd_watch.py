"""Crowd check (research only, never shown in the app).

CrowdFPL (crowdfpl.com/experts) turns about 160 FPL content creators' videos and posts into calls: captain,
Triple Captain, transfer in, transfer out, hold and avoid. This script keeps a slim snapshot of those calls
before each deadline, next to our own numbers at the same moment, and scores both once the points are in.

The question it answers: does creator opinion carry information our model misses?
- Captains: their most-backed captain against the Lab captain, points scored (x2).
- Transfers: for the players they push in (or out), actual points minus our projection. If their buys keep
  beating our projections, we are missing something; if not, there's nothing to add.

Only player ids and counts are stored (no reasons, links or creator names), in research/crowd/, which is not
part of the published site. Run after the engine: python engine/crowd_watch.py
"""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://crowdfpl.com/experts/"
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("CROWD_OUT") or ROOT / "research" / "crowd")
DATA = Path(os.environ.get("CROWD_DATA") or ROOT / "site" / "data.json")
UA = {"User-Agent": "fpl-lab research (once per run, a few files)"}


def get_json(session, path):
    r = session.get(BASE + path, headers=UA, timeout=40)
    r.raise_for_status()
    return r.json()


CALLS = ("buy", "sell", "avoid", "hold", "cap")      # the groups scored in report()
SCORE = ("net_score", "net", "score", "support", "supporters")   # their name for a call's strength, most precise first


def top(rows, key, n, *extra):
    """The n strongest calls. key is one field name, or several to try in order (they have renamed fields before)."""
    if not isinstance(key, str):
        key = next((k for k in key if any(isinstance(r.get(k), (int, float)) for r in rows)), key[0])
    rows = [r for r in rows if (r.get(key) or 0) > 0 and r.get("player_id")]
    rows.sort(key=lambda r: -(r.get(key) or 0))
    return [[r["player_id"], round(float(r.get(key) or 0), 2), *[r.get(x) for x in extra]] for r in rows[:n]]


def snapshot():
    import requests
    D = json.loads(DATA.read_text())
    next_gw = (D["meta"].get("gws") or [None])[0]
    if not next_gw:
        print("Crowd check: no coming gameweek in data.json")
        return
    s = requests.Session()
    cur = get_json(s, "data/current.json")
    gw = cur.get("target_gameweek")
    if gw != next_gw:
        print(f"Crowd check: their calls are for GW{gw}, ours for GW{next_gw}; nothing saved")
        return
    path = OUT / f"gw{gw}.json"
    old = json.loads(path.read_text()) if path.exists() else None
    whole = lambda x: bool(x and x["crowd"].get("cap") and x["crowd"].get("buy"))
    if old and old.get("run_id") == cur.get("run_id") and whole(old):
        print(f"Crowd check: GW{gw} calls unchanged since {old['fetched']}")
        return
    # They sometimes publish a run with one of the files left out (18 Dec 2026: no captain file). Save the rest.
    def part(name):
        path = ((cur.get("files") or {}).get(name) or {}).get("path")
        if not path:
            print(f"Crowd check: this run of theirs has no {name} file")
        return get_json(s, path) if path else {}
    cap, exp = part("captain"), part("explorer")
    rk = exp.get("rankings") or {}
    crows = (cap.get("captain") or {}).get("rows", [])
    crowd = dict(
        authors=rk.get("used_unique_authors"),
        cap_authors=((cap.get("captain") or {}).get("summary") or {}).get("authors_with_position"),
        cap=top(crows, "pickers", 10, "firm_pickers"),
        cap_avoid=top(crows, "avoiders", 5),
        tc=top((cap.get("triple_captain") or {}).get("rows", []), "pickers", 5),
        buy=top(rk.get("transfers_in") or [], SCORE, 20, "firm_supporters"),
        sell=top(rk.get("transfers_out") or [], SCORE, 15, "firm_supporters"),
        avoid=top(rk.get("avoid") or [], SCORE, 10),
        hold=top(rk.get("hold") or [], SCORE, 10),
    )
    # Anything missing this time keeps what we saved earlier for the same gameweek, so a thin run can't lose a week.
    kept = [k for k in crowd if not crowd[k] and old and old["crowd"].get(k)]
    for k in kept:
        crowd[k] = old["crowd"][k]
    if kept:
        print(f"Crowd check: kept the earlier {', '.join(kept)} for GW{gw}; not in this run of theirs")
    if not crowd["buy"]:
        rows = rk.get("transfers_in") or []
        print(f"Crowd check: no transfer calls read for GW{gw}. Lists there: {sorted(k for k, v in rk.items() if isinstance(v, list))}; "
              f"fields of the first call: {sorted(rows[0]) if rows else 'none'}")
    P = {p["id"]: p for p in D["players"]}
    ids = {r[0] for k in ("cap", "cap_avoid", "tc", "buy", "sell", "avoid", "hold") for r in crowd[k]}
    ours_cap = sorted((p for p in D["players"] if p.get("cap") is not None), key=lambda p: -p["cap"])[:10]
    ours_top = sorted((p for p in D["players"] if p.get("pos", 0) > 1), key=lambda p: -(p.get("ep") or [0])[0])[:20]
    ids |= {p["id"] for p in ours_cap} | {p["id"] for p in ours_top}
    ours = dict(
        cap=[[p["id"], round(p["cap"], 2)] for p in ours_cap],
        ep={str(i): [round((P[i].get("ep") or [0])[0], 2), round(P[i].get("ep6") or 0, 2), P[i].get("pos")]
            for i in sorted(ids) if i in P},
        base={str(p["id"]): round((p.get("ep") or [0])[0], 2) for p in D["players"] if (p.get("ep") or [0])[0] >= 2},
        mean_ep={str(pos): round(sum((p.get("ep") or [0])[0] for p in D["players"] if p.get("pos") == pos and (p.get("ep") or [0])[0] >= 2)
                                 / max(1, sum(1 for p in D["players"] if p.get("pos") == pos and (p.get("ep") or [0])[0] >= 2)), 2)
                 for pos in (1, 2, 3, 4)},
    )
    OUT.mkdir(parents=True, exist_ok=True)
    snap = dict(gw=gw, run_id=cur.get("run_id"), published=cur.get("published_at"),
                fetched=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                deadline=cur.get("deadline"), crowd=crowd, ours=ours, **({"kept": kept} if kept else {}))
    path.write_text(json.dumps(snap, separators=(",", ":")))
    c1, o1 = crowd["cap"][:1], ours["cap"][:1]
    name = lambda i: P[i]["n"] if i in P else str(i)
    print(f"Crowd check: saved GW{gw} ({crowd['authors']} creators). Their captain: "
          f"{name(c1[0][0]) if c1 else '-'} ({c1[0][1] if c1 else 0:.0f} backers); ours: {name(o1[0][0]) if o1 else '-'}")


def report():
    """Score every saved gameweek that has points. Writes research/crowd/report.md and prints a summary."""
    D = json.loads(DATA.read_text())
    pts = (D.get("season_hist") or {}).get("pts") or {}
    names = {str(p["id"]): p["n"] for p in D["players"]}
    def actual(pid, gw):
        a = pts.get(str(pid))
        return a[gw - 1] if a and len(a) >= gw and a[gw - 1] is not None else None
    lines, cap_rows, groups, weeks, gaps = [], [], {k: [] for k in ("base", *CALLS)}, [], []
    last = D["meta"].get("last_gw") or 0
    for f in sorted(OUT.glob("gw*.json"), key=lambda p: int(p.stem[2:])):
        s = json.loads(f.read_text())
        gw = s["gw"]
        if gw > last:
            continue
        weeks.append(gw)
        if s["crowd"].get("cap") and s["ours"].get("cap"):
            their, ours = s["crowd"]["cap"][0][0], s["ours"]["cap"][0][0]
            cap_rows.append((gw, their, actual(their, gw) or 0, ours, actual(ours, gw) or 0))
        if not s["crowd"].get("buy"):
            gaps.append(gw)
        for k in CALLS:
            for r in (s["crowd"].get(k) or [])[:10]:
                pid, a, e = r[0], actual(r[0], gw), s["ours"]["ep"].get(str(r[0]))
                if a is not None and e:
                    groups[k].append((gw, pid, a, e[0]))
        for pid, e in (s["ours"].get("base") or {}).items():
            a = actual(pid, gw)
            if a is not None:
                groups["base"].append((gw, pid, a, e))
    if not weeks:
        print("Crowd check: no finished gameweeks to score yet")
        return
    agree = sum(1 for r in cap_rows if r[1] == r[3])
    t_tot, o_tot = sum(2 * r[2] for r in cap_rows), sum(2 * r[4] for r in cap_rows)
    lines.append(f"# Crowd check: creators' calls against FPL Lab\n\nUpdated {datetime.now(timezone.utc):%d %b %Y}. "
                 f"{len(weeks)} gameweek{'s' if len(weeks) != 1 else ''} scored. Small samples: treat as a watch, not a verdict.\n")
    lines.append(f"## Captain\n\nSame captain in {agree} of {len(cap_rows)} weeks. Captain points (x2): creators {t_tot}, FPL Lab {o_tot}.\n")
    lines.append("| GW | Creators’ pick | Pts | Our pick | Pts |\n|---|---|---|---|---|")
    for gw, th, ta, ou, oa in cap_rows:
        lines.append(f"| {gw} | {names.get(str(th), th)} | {ta} | {names.get(str(ou), ou)} | {oa} |")
    lines.append("\n## Do their calls beat our projections?\n\nFor each group, the top 10 by creator support each week: "
                 "actual points minus our projection for that week. Near zero means their opinion adds nothing we don’t already have. "
                 "Compare each group with the baseline row: buys well above it (or sells and avoids well below it) mean they spotted something we missed.\n")
    if gaps:
        lines.append(f"Their transfer, hold and avoid calls weren’t saved for GW{', GW'.join(map(str, gaps))}, so those rows leave {'it' if len(gaps) == 1 else 'them'} out.\n")
    lines.append("| Group | Players | Our projection | Actual | Actual − ours |\n|---|---|---|---|---|")
    label = dict(base="Everyone we projected 2+ (baseline)", cap="Captain backed", buy="Transfer in", sell="Transfer out", avoid="Avoid", hold="Hold")
    summary = []
    for k in ("base", "cap", "buy", "hold", "sell", "avoid"):
        g = groups[k]
        if not g:
            continue
        e, a = sum(x[3] for x in g) / len(g), sum(x[2] for x in g) / len(g)
        lines.append(f"| {label[k]} | {len(g)} | {e:.2f} | {a:.2f} | {a - e:+.2f} |")
        summary.append(f"{label[k].lower()} {a - e:+.2f}")
    (OUT / "report.md").write_text("\n".join(lines) + "\n")
    print(f"Crowd check report: {len(weeks)} GWs; same captain {agree}/{len(cap_rows)}; captain points creators {t_tot} v ours {o_tot}; "
          f"actual minus our projection: {', '.join(summary)}")


if __name__ == "__main__":
    for step in (snapshot, report):
        try:
            step()
        except Exception as e:  # noqa: BLE001 - research only: never fail the data run
            print(f"Crowd check {step.__name__} failed: {e}", file=sys.stderr)
