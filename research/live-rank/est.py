"""Live rank from a weighted sample. Four methods, all from the same inputs:
  pre     rank curve before the gameweek (points total -> rank), read from about 200 league pages
  sample  rank before (r0), points before (s0), net gameweek points so far (g), weight (w)"""
import numpy as np
def count_above(tot, w, T):
    """Plain weighted count of the sample above T (T sorted grid)."""
    o = np.argsort(tot); t = tot[o]; c = np.concatenate([np.cumsum(w[o][::-1])[::-1], [0]])
    return 1 + 0.5 * (c[np.searchsorted(t, T, side="right")] + c[np.searchsorted(t, T, side="left")])
def width(x):
    """How far to look either side of a rank, in powers of ten: wide near the top, where scores hardly change with rank and managers
    in the sample are few; narrow near the bottom, where the average score falls quickly."""
    return np.interp(x, [5.0, 6.0, 6.7, 7.1], [.35, .22, .10, .07])
def spread(pre, r0, g, T, h=None, w=None):
    """The method to use. Everyone's total before the gameweek is known from the curve; the sample only has to say how gameweek
    points are spread among managers of about each rank. rank(T) = 1 + sum over old totals s of (managers on s) x P(points > T - s | rank near s)."""
    keep = pre.cnt > 0; s, cnt, mid = pre.g[keep], pre.cnt[keep], pre.logr[keep]
    x = np.log10(np.maximum(r0, 1))
    gi = np.clip(np.round(g).astype(int) + 60, 0, 299)                              # points from -60 to 239
    # smooth over rank on a grid of log ranks, then look the rows up
    grid = np.arange(0, 7.2, 0.05); hh = (width(grid) if h is None else np.full(len(grid), h))[:, None]; K = np.exp(-0.5 * ((grid[:, None] - x[None, :]) / hh) ** 2) + 1e-12
    if w is not None: K = K * w_local(x, w)[None, :]
    M = np.zeros((len(grid), 300)); 
    for j in range(len(grid)): M[j] = np.bincount(gi, weights=K[j], minlength=300)
    M /= M.sum(1, keepdims=True); above = np.concatenate([M[:, ::-1].cumsum(1)[:, ::-1], np.zeros((len(grid), 1))], 1)  # P(points >= k)
    pos = np.clip(mid / 0.05, 0, len(grid) - 1.001); a = pos.astype(int); f = pos - a
    out = np.empty(len(T))
    for i, t in enumerate(T):
        k = np.clip(np.round(t - s).astype(int) + 60, 0, 299)                          # exactly level with t; ties count half
        q = 0.5 * (above[:, 1:] + above[:, :-1])
        p = q[a, k] * (1 - f) + q[a + 1, k] * f
        out[i] = 1 + (cnt * p).sum()
    return out
def w_local(x, w):
    """Weights only matter inside a kernel window; within a stratum they are equal, so use them as they are."""
    return w / w.mean()
def shift(pre, mean, T):
    """Simplest: take the average score off your total and look yourself up in the old table."""
    return pre(np.asarray(T, dtype=float) - mean)
def near_mean(r0, g, w, me, f=3.0, nmin=25):
    d = np.abs(np.log(r0 / me)); m = d <= np.log(f)
    if m.sum() < nmin: m = d <= np.sort(d)[min(nmin, len(d) - 1)]
    return (g[m] * w[m]).sum() / w[m].sum()
