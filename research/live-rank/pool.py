"""Turns the pages and random histories into one pool of managers, each with a weight (how many managers it stands for) that is
right whatever we later do with it, because it depends only on how the pool was drawn (by the table AFTER GW16):
  - rank 5m or better after GW16: from the pages; a page read 1 in k stands for k pages.
  - the rest: random entry IDs, each standing for (all managers) / (valid random IDs).
Weighting (or thinning) by 1/that chance removes the bias of picking people by the final table (Horvitz-Thompson).

A live sample is drawn by the rank BEFORE the gameweek. thin() draws exactly that from the pool: it keeps a manager with chance
p(rank before) x his pool weight, so his overall chance of being picked is p(rank before), as it would be in real life."""
import json, numpy as np
N_ALL = 11391203
DEEP = 99999 * 50
def load(gw=16):
    pages = [json.loads(l) for l in open("data/pages.jsonl")]
    H = [json.loads(l) for l in open("data/hist.jsonl")]
    rand = [h for h in H if h["src"] == "rand" and h.get("cur") and h["cur"][-1][0] >= gw and h["cur"][0][0] <= gw]
    R = []
    for p in pages:
        for e, rk, last, tot, ev in p["rows"]:
            R.append((e, rk, last or 0, tot, ev, p["n"], 0))
    wr = N_ALL / len(rand)
    for h in rand:
        c = {x[0]: x for x in h["cur"]}
        if gw not in c or c[gw][3] is None or c[gw][3] <= DEEP: continue
        prev = c.get(gw - 1)
        R.append((h["id"], c[gw][3], prev[3] if prev and prev[3] else 0, c[gw][2], c[gw][1], wr, 1))
    a = np.array(R, dtype=float)
    d = dict(id=a[:, 0].astype(int), rank=a[:, 1], last=a[:, 2], tot=a[:, 3], ev=a[:, 4], w=a[:, 5], deep=a[:, 6] == 1)
    d["rand"] = rand; d["gw"] = gw
    return d
class Curve:
    """Points total -> rank, for managers on that total (the middle of the tie). Managers on the same total don't share a rank: FPL
    puts the ones with fewer transfers first, so a tie is a band of ranks (about 32,000 wide at 1.8m)."""
    def __init__(s, tot, rank, n_all=N_ALL):
        ok = rank > 0; tot, rank = np.asarray(tot)[ok], np.asarray(rank)[ok]
        k, inv = np.unique(tot.astype(int), return_inverse=True)
        y = np.bincount(inv, weights=np.log10(rank)) / np.bincount(inv)
        y = np.minimum.accumulate(y)                                         # more points never means a worse rank
        s.lo, s.hi = 0, int(k[-1]) + 2
        s.g = np.arange(s.lo, s.hi + 1)
        s.y = np.interp(s.g, np.concatenate([[0], k, [s.hi]]), np.concatenate([[max(np.log10(n_all), y[0])], y, [0]]))
        s.known = len(k)
        e = 10 ** np.interp(np.arange(s.lo - 0.5, s.hi + 1.5), s.g, s.y)       # rank at the edges between totals
        s.cnt = np.clip(e[:-1] - e[1:], 0, None)                              # managers on exactly this total
        s.logr = s.y
    def __call__(s, x): return 10 ** np.interp(np.asarray(x, dtype=float), s.g, s.y)
def before(d):
    """Adds the rank and total before the gameweek and the net points of the gameweek (hits taken off). FPL's event_total doesn't take hits off,
    so total - event_total is the old total minus the hits; the old rank tells which."""
    pg = (~d["deep"]) & (d["last"] > 0)
    o = np.argsort(d["last"]); o = o[(d["last"][o] > 0)]
    s0 = (d["tot"] - d["ev"])[o]; n = len(o); med = np.empty(n)
    for i in range(n): med[i] = np.median(s0[max(0, i - 7):i + 8])
    k = np.maximum(np.round((med - s0) / 4), 0) * 4; k[(med - s0) < 2.5] = 0
    hit = np.zeros(len(d["id"])); hit[o] = k
    cost = {h["id"]: {x[0]: x[5] for x in h["cur"]} for h in d["rand"]}          # known exactly for the random IDs
    for i in np.where(d["deep"])[0]: hit[i] = cost[d["id"][i]][d["gw"]]
    d["hit"] = hit; d["s0"] = d["tot"] - d["ev"] + hit; d["g"] = d["ev"] - hit
    return d

# The live sample, chosen by the rank before the gameweek: share of the sample by band (thick at the top, even in log steps after that)
BANDS = [(1, 1e3, .15), (1e3, 1e4, .22), (1e4, 1e5, .25), (1e5, 1e6, .20), (1e6, 5e6, .12), (5e6, 2e7, .06)]
def chance(r0, n):
    """Chance that a manager ranked r0 before the gameweek is in a sample of n."""
    r0 = np.asarray(r0, dtype=float); p = np.zeros(len(r0))
    left, free = n, 0
    for a, b, sh in BANDS:                                                       # within a band, even over log rank
        size = min(b, N_ALL) - a; m = (r0 >= a) & (r0 < b)
        dens = 1 / np.maximum(r0[m], a); total = np.log(min(b, N_ALL) / a)
        p[m] = np.minimum(1, sh * n * dens / total)
    p[r0 <= 0] = BANDS[-1][2] * n / (N_ALL - 5e6)                                # teams with no rank yet: treated as the bottom band
    return p
def thin(d, n, rnd):
    """A live sample of about n drawn from the pool by rank BEFORE the gameweek; returns indexes and weights."""
    p = chance(d["last"], n); keep = np.minimum(1, p * d["w"])
    i = np.where(rnd.random(len(p)) < keep)[0]
    return i, d["w"][i] / keep[i]
