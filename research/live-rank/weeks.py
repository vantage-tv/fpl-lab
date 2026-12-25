"""Other gameweeks, from the histories only (official points): half of the managers are the sample, the other half are the test."""
import json, sys
from pool import *; from est import *
S = json.load(open("data/sample.json")); HS = [json.loads(l) for l in open("data/hist2.jsonl")]; HR = [json.loads(l) for l in open("data/hist.jsonl")]
nr = sum(bool(h.get("cur")) for h in HR); w15 = {i: w for i, w in zip(S["ids"], S["w"])}
rows = {}
for h in HS + HR:
    if not h.get("cur"): continue
    c = {x[0]: x for x in h["cur"]}
    if 16 not in c: continue
    last = c[15][3] if 15 in c and c[15][3] else 0
    p = (float(chance([last], 2000)[0]) + nr / N_ALL)                 # chance of being in either list
    rows[h["id"]] = (c, 1 / p, h["chips"])
ids = list(rows); print("managers", len(ids), "weights add to", round(sum(rows[i][1] for i in ids)))
rnd = np.random.default_rng(2); rep = int(sys.argv[1]) if len(sys.argv) > 1 else 30
edges = [(1, 3e3, "under 3k"), (3e3, 3e4, "3k-30k"), (3e4, 3e5, "30k-300k"), (3e5, 2e6, "300k-2m"), (2e6, 6e6, "2m-6m"), (6e6, 2e7, "over 6m")]
print("typical / 90% error; 'average' = take the average score off; 'near' = the average of those within 3x of your old rank")
tot = {}
for gw in range(5, 17):
    I = [i for i in ids if gw in rows[i][0] and gw - 1 in rows[i][0] and rows[i][0][gw - 1][3] and rows[i][0][gw][3]]
    a = np.array([(rows[i][0][gw - 1][2], rows[i][0][gw - 1][3], rows[i][0][gw][2], rows[i][0][gw][3], rows[i][1]) for i in I], float)
    s0, r0, t1, r1, w = a.T; g = t1 - s0; pre = Curve(s0, r0); T = np.arange(int(t1.min()), int(t1.max()) + 1)
    avg = (g * w).sum() / w.sum(); E = {}
    top = (g * w)[r0 < 1e5].sum() / w[r0 < 1e5].sum()
    for _ in range(rep):
        m = rnd.random(len(a)) < .5
        c = spread(pre, r0[m], g[m], T, h=.25, w=w[m]); c2 = spread(pre, r0[m], g[m], T, h=.25); mine = np.where(~m)[0]
        est = {"spread w": c[(t1[mine] - T[0]).astype(int)], "spread": c2[(t1[mine] - T[0]).astype(int)], "average": pre(t1[mine] - avg)}
        est["near"] = np.array([float(pre(t1[x] - near_mean(r0[m], g[m], w[m], r0[x]))) for x in mine]) if _ < 3 else None
        for k, v in est.items():
            if v is None: continue
            for lo, hi, nm in edges:
                q = (r1[mine] >= lo) & (r1[mine] < hi); E.setdefault((k, nm), []).extend(100 * (v[q] / r1[mine][q] - 1)); tot.setdefault((k, nm), []).extend(100 * (v[q] / r1[mine][q] - 1)) if gw >= 9 else None
    print(f"GW{gw} average {avg:.0f}, top 100k {top:.0f}, sample about {len(a)//2}")
    if gw >= 13:
        for k in ("spread w", "spread", "near", "average"): print("   ", f"{k:9s}", "  ".join(f"{nm} {np.median(np.abs(E[(k, nm)])):.1f}/{np.quantile(np.abs(E[(k, nm)]), .9):.1f}" for _, _, nm in edges))
print("GW9-16 together")
for k in ("spread w", "spread", "near", "average"): print("   ", f"{k:9s}", "  ".join(f"{nm} {np.median(np.abs(tot[(k, nm)])):.1f}/{np.quantile(np.abs(tot[(k, nm)]), .9):.1f}" for _, _, nm in edges))
