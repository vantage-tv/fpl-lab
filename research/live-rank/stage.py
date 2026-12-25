"""The gameweek hour by hour, with our own scoring of the picks: rank error at each stage, how far the live rank is from the final one,
what auto-subs change, effective ownership near a rank, and what moved one manager's rank."""
import json, sys, time
from pool import *; from est import *; from score import *
GW = 16
D = json.load(open(NOW + "data.json")); tm = {t["short"]: t["id"] for t in D["teams"]}; name = {p["id"]: p["n"] for p in D["players"]}
opp = {t["id"]: [r[1] for r in t["results"] if r[0] == GW][0] for t in D["teams"]}
# kick-offs (UTC) by home side
KO = {"BRE": "Sat 12:30", "LEE": "Sat 15:00", "MCI": "Sat 15:00", "BOU": "Sat 15:00", "LIV": "Sat 17:30", "NFO": "Sun 14:00", "BHA": "Sun 14:00", "SUN": "Sun 14:00", "ARS": "Sun 16:30", "CHE": "Mon 20:00"}
ko = {}
for h, t in KO.items(): ko[tm[h]] = t; ko[tm[opp[tm[h]]]] = t
assert len(ko) == 20, len(ko)
pts, mins, pos, team = players(GW); proj = {int(k): (v[GW - 1] or 0) for k, v in D["season_hist"]["proj"].items()}
S = json.load(open("data/sample.json")); W = dict(zip(S["ids"], S["w"])); L = dict(zip(S["ids"], S["last"]))
R = [r for r in map(json.loads, open(f"data/picks{GW}.jsonl")) if "p" in r and L[r["id"]] > 0]
P = [deadline_picks(r) for r in R]; n = len(R)
w = np.array([W[r["id"]] for r in R]); r0 = np.array([L[r["id"]] for r in R]); s0 = np.array([r["tot"] - r["pts"] + r["cost"] for r in R], float); r1 = np.array([r["rank"] for r in R], float)
cost = np.array([r["cost"] for r in R], float)
pool = before(load()); pre = Curve(pool["s0"], pool["last"]); post = Curve(pool["tot"], pool["rank"])
T = np.arange(250, 1200); at = lambda c, x: np.interp(x, T, c)
def g_at(done, subs=True, extra=None):
    over = lambda e: subs and ko.get(team.get(e)) in done
    pt = {e: (v if ko.get(team.get(e)) in done else 0) for e, v in pts.items()}
    mn = {e: (mins.get(e, 0) if ko.get(team.get(e)) in done else 1 if extra else 0) for e in pos}
    if extra: pt = {e: (pt.get(e, 0) if ko.get(team.get(e)) in done else proj.get(e, 0)) for e in pos}
    o = (lambda e: ko.get(team.get(e)) in done) if subs else (lambda e: False)
    return np.array([score(p, c, v, r["chip"], pt, mn, pos, over=o) for (p, c, v), r in zip(P, R)], float) - cost
stages = ["Sat 12:30", "Sat 15:00", "Sat 17:30", "Sun 14:00", "Sun 16:30", "Mon 20:00"]
bands = [(1, 3e3, "under 3k"), (3e3, 3e4, "3k-30k"), (3e4, 3e5, "30k-300k"), (3e5, 2e6, "300k-2m"), (2e6, 2e7, "over 2m")]
rnd = np.random.default_rng(4); final = g_at(set(stages)); print("managers", n, "final score matches FPL:", int((final + cost == [r["pts"] for r in R]).sum()))
t = time.time(); g_at(set(stages)); t1 = time.time() - t; t = time.time(); spread(pre, r0, final, T); print(f"scoring all {t1:.2f}s, rank curve {time.time()-t:.2f}s")
F = lambda e: f"{np.median(np.abs(e))*100:5.1f}/{np.quantile(np.abs(e), .9)*100:5.1f}"
print("typical / 90% differences, by rank after the gameweek")
done = set()
for st in [None] + stages:
    if st: done.add(st)
    g, gx, gn = g_at(done), g_at(done, extra=True), g_at(done, subs=False)
    full = spread(pre, r0, g, T); fx = spread(pre, r0, gx, T); fn = spread(pre, r0, gn, T)
    # sampling error of the live rank: half samples against each other (difference / root 2 x root(half/1000) scales to n = 1000)
    se = {b[2]: [] for b in bands}
    for _ in range(25):
        m = rnd.random(n) < .5; a, b_ = spread(pre, r0[m], g[m], T), spread(pre, r0[~m], g[~m], T)
        for lo, hi, nm in bands:
            q = (r1 >= lo) & (r1 < hi); se[nm] += list(np.log(at(a, (s0 + g)[q]) / at(b_, (s0 + g)[q])) / np.sqrt(2) * np.sqrt(n / 2 / 1000))
    live, exp_ = at(full, s0 + g), at(fx, s0 + gx); nosub = at(fn, s0 + gn)
    print(f"after {st or 'nothing yet'}")
    for k, v in (("live rank's sampling error, 1,000 managers", None), ("live rank v final rank", live), ("projected final rank v final rank", exp_), ("live rank without auto-subs v with them", nosub)):
        out = []
        for lo, hi, nm in bands:
            q = (r1 >= lo) & (r1 < hi); out.append(f"{nm} " + F(np.array(se[nm]) if v is None else (v / live - 1)[q] if "without" in k else (v / r1 - 1)[q]))
        print(f"   {k:45s}", "  ".join(out))
# end to end: our own scoring, tested on pool managers who are not in the sample
inS = set(S["ids"]); c = spread(pre, r0, final, T); print(f"end to end, {n} managers, against managers not in the sample")
for r in (1000, 10000, 50000, 100000, 500000, 1000000, 3000000, 6000000, 9000000):
    q = [i for i in np.where((pool["rank"] > r / 1.12) & (pool["rank"] < r * 1.12))[0] if pool["id"][i] not in inS]
    e = at(c, pool["tot"][q]) / pool["rank"][q] - 1; print(f"   about {r}: {len(q)} managers, average {100*e.mean():+.1f}%, typical/90% {F(e)}")
# effective ownership
def mult(i):
    p, cp, v = P[i]; ch = R[i]["chip"]; m = {e: 1 for e in (p if ch == "bboost" else p[:11])}; m[cp] = 3 if ch == "3xc" else 2; return m
M = [mult(i) for i in range(n)]
def eo(me, h=.2):
    k = np.exp(-.5 * ((np.log10(r0) - np.log10(me)) / h) ** 2); out = {}
    for i in np.where(k > 1e-3)[0]:
        for e, m in M[i].items(): out[e] = out.get(e, 0) + k[i] * m
    return {e: v / k.sum() for e, v in out.items()}, k.sum() ** 2 / (k ** 2).sum()
E = {r: eo(r) for r in (1000, 10000, 100000, 1000000, 6000000)}
top = sorted(E[10000][0], key=lambda e: -E[10000][0][e])[:12]
print("effective ownership % by rank before the gameweek (managers it rests on):", {r: round(v[1]) for r, v in E.items()})
for e in top: print(f"   {name.get(e, e):18s}", "  ".join(f"{r}: {100*E[r][0].get(e, 0):.0f}" for r in E))
k = [];
for _ in range(20):
    b = rnd.choice(n, n); pass
# what moved one manager's rank: take the player's points away from everyone and rank again
i = int(np.argmin(np.abs(np.log(r0 / 60000)) + (np.array([r["chip"] is not None for r in R])) * 9)); full = spread(pre, r0, final, T); me = at(full, s0[i] + final[i])
rows = []
for e in set(E[100000][0]) | set(M[i]):
    x = pts.get(e, 0)
    if not x or max(E[100000][0].get(e, 0), M[i].get(e, 0)) < .05: continue
    d = np.array([m.get(e, 0) for m in M]) * x; c2 = spread(pre, r0, final - d, T); rows.append((at(c2, s0[i] + final[i] - M[i].get(e, 0) * x) - me, e, x))
rows.sort(); print(f"example: one manager, {r0[i]:.0f} before, our live rank {me:.0f}, official {r1[i]:.0f}")
for d, e, x in rows[-6:][::-1] + rows[:6]: print(f"   {name.get(e, e):18s} {x} points, you x{M[i].get(e, 0)}, near you {100*eo(r0[i])[0].get(e, 0):.0f}%: {'up' if d > 0 else 'down'} {abs(d):.0f} places")
