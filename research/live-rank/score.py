"""Scores a manager's gameweek from his picks and players' points, the way FPL does (captain, vice, chips, auto-subs, hits)."""
import json, collections
NOW = "/tmp/claude-0/s/711160020163/scratchpad/now/"
LIM = {1: (1, 1), 2: (3, 5), 3: (2, 5), 4: (1, 3)}
def players(gw):
    d = json.load(open(NOW + "data.json")); m = json.load(open(NOW + "matches.json"))["p"]
    pts = {int(k): (v[gw - 1] or 0) if len(v) >= gw else 0 for k, v in d["season_hist"]["pts"].items()}
    mins = {int(k): sum(r[5] for r in v if r[0] == gw) for k, v in m.items()}
    pos = {p["id"]: p["pos"] for p in d["players"]}; team = {p["id"]: p["t"] for p in d["players"]}
    return pts, mins, pos, team
def deadline_picks(rec):
    """The line-up as it was at the deadline: FPL rewrites the picks after the gameweek (auto-subs swapped, armband moved), so undo that."""
    p = [x[0] for x in rec["p"]]
    for out, in_ in reversed(rec["subs"]):
        a, b = p.index(out), p.index(in_); p[a], p[b] = p[b], p[a]
    return p, next(x[0] for x in rec["p"] if x[2] == "c"), next((x[0] for x in rec["p"] if x[2] == "v"), None)
def score(p, cap, vice, chip, pts, mins, pos, over=lambda e: True, subs=None):
    """p: 15 player ids in order. over(e): his team's matches for the gameweek are finished (then a blank can be replaced)."""
    played = lambda e: mins.get(e, 0) > 0
    xi, bench = list(p[:11]), list(p[11:])
    if chip == "bboost": xi = list(p)
    else:
        for out in list(xi):
            if played(out) or not over(out): continue
            for b in bench:
                if not played(b) :
                    continue
                if (pos.get(out) == 1) != (pos.get(b) == 1): continue
                t = [b if e == out else e for e in xi]; c = collections.Counter(pos.get(e) for e in t)
                if all(lo <= c[k] <= hi for k, (lo, hi) in LIM.items()):
                    xi = t; bench.remove(b)
                    if subs is not None: subs.append([out, b])
                    break
    mult = 3 if chip == "3xc" else 2
    arm = cap if played(cap) or not over(cap) else vice
    return sum(pts.get(e, 0) * (mult if e == arm else 1) for e in xi)
if __name__ == "__main__":
    import sys
    for gw in [int(x) for x in sys.argv[1:]] or [16]:
        pts, mins, pos, team = players(gw); R = [json.loads(l) for l in open(f"data/picks{gw}.jsonl")]; R = [r for r in R if "p" in r]
        diff = collections.Counter(); why = []; subok = 0; ch = collections.Counter(r["chip"] for r in R); miss = collections.Counter()
        for r in R:
            p, c, v = deadline_picks(r); s = []; x = score(p, c, v, r["chip"], pts, mins, pos, subs=s); diff[x - r["pts"]] += 1
            subok += sorted(map(tuple, s)) == sorted(map(tuple, r["subs"]))
            miss.update(e for e in p if e not in pos)
            if x != r["pts"]: why.append((r["id"], x, r["pts"], r["chip"], s, r["subs"]))
        n = len(R); print(f"GW{gw}: {n} managers, exact {diff[0]} ({100*diff[0]/n:.2f}%), same auto-subs {subok}, with subs {sum(bool(r['subs']) for r in R)}, chips {dict(ch)}, hits {sum(r['cost']>0 for r in R)}")
        print("differences", sorted(diff.items())); print(why[:12]); print("players not in our list", miss.most_common(8))
