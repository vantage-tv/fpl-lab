"""Rank error by sample size and method: GW16 played again with samples drawn by the rank before it."""
import sys, json
from pool import *; from est import *
d = before(load()); pre = Curve(d["s0"], d["last"]); T = np.arange(300, 1190)
REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 200
rnd = np.random.default_rng(5)
targets = [1000, 10000, 50000, 100000, 500000, 1000000, 3000000, 6000000, 9000000]
band = {r: np.where((d["rank"] > r / 1.12) & (d["rank"] < r * 1.12) & (d["last"] > 0))[0] for r in targets}
FPL_AVG = (d["g"] * d["w"]).sum() / d["w"].sum()
res = {}
def add(n, meth, r, e): res.setdefault((n, meth, r), []).append(e)
for n in (250, 500, 1000, 2000, 5000, 10000):
    for rep in range(REPS if n <= 2000 else REPS // 4):
        i, w = thin(d, n, rnd); r0, g = d["last"][i], d["g"][i]; ok = r0 > 0
        L = np.log(np.maximum(r0, 1))
        curves = dict(spread=spread(pre, r0[ok], g[ok], T), count=count_above(d["tot"][i], w, T), average=shift(pre, FPL_AVG, T))
        if n in (1000,): 
            for h in (.15, .25, .4): curves[f"spread h{h}"] = spread(pre, r0[ok], g[ok], T, h=h)
            curves["spread w"] = spread(pre, r0[ok], g[ok], T, h=.15, w=w[ok])
        S = set(i.tolist())
        for r in targets:
            tg = [x for x in rnd.choice(band[r], 12) if x not in S]
            for x in tg:
                for k, c in curves.items(): add(n, k, r, c[int(d["tot"][x]) - 300] / d["rank"][x] - 1)
                mu = near_mean(np.maximum(r0, 1), g, w, d["last"][x]); add(n, "near mean", r, float(pre(d["tot"][x] - mu)) / d["rank"][x] - 1)
print("average GW16 points, all managers", round(FPL_AVG, 1), "targets per rank", {r: len(b) for r, b in band.items()})
out = {}
for n in (250, 500, 1000, 2000, 5000, 10000):
    for k in sorted({q[1] for q in res if q[0] == n}):
        line = []
        for r in targets:
            e = np.array(res[(n, k, r)]) * 100; line.append(f"{np.median(np.abs(e)):6.1f}/{np.quantile(np.abs(e), .9):5.1f} ({np.mean(e):+.1f})")
            out[f"{n}|{k}|{r}"] = [float(np.median(np.abs(e))), float(np.quantile(np.abs(e), .9)), float(np.mean(e))]
        print(f"{n:6d} {k:12s}", " ".join(line))
json.dump(out, open("data/sim16.json", "w"))
