"""Six-week projections as of each deadline, both seasons, plus actual points per gameweek (for the planner season simulation)."""
import os, sys, pickle, json, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../engine"))
import pandas as pd, numpy as np
import fpl_engine as E
ds, prev = pickle.load(open(os.environ.get("DS_PKL", "ds.pkl"), "rb"))
E.build_priors(ds, prev)
out = {}
for season, d in (("this", ds), ("last", prev)):
    last = int(d.fixtures.loc[d.fixtures.finished, "event"].max()); end = int(d.fixtures.event.max())
    weeks, actual = {}, {}
    for k in range(4, last + 1):
        cut = E.at_cutoff(d, k - 1)
        if cut.players.empty: continue
        gws = list(range(k, min(k + 6, end + 1)))
        tm, prof, league, rates, rot, proj = E.fit_and_project(cut, gws, detail=True)
        pl = cut.players.set_index("id")
        rows = []
        for it in proj:
            pid = int(it["p"]["id"]); r = it["r"]
            price = float(pl.loc[pid, "now_cost"]) if pid in pl.index else None      # already in £m; until 24 Dec 2026 this was divided by 10 again
            if price is None or np.isnan(price): continue
            rows.append(dict(id=pid, pos=int(r["pos"]), t=int(it["p"]["team"]), price=round(price, 1), st=str(pl.loc[pid, "status"]),
                             n=str(it["p"].get("web_name", pid)), ep=[round(float(x), 3) for x in it["ep"]]))
        weeks[k] = dict(gws=gws, players=rows)
        a, played = E.actual_points(d, k)
        actual[k] = {int(i): [float(x.pts), float(x.mins)] for i, x in a.iterrows()}
        print(season, k, len(rows), flush=True)
    out[season] = dict(weeks=weeks, actual=actual)
json.dump(out, open("proj6.json", "w"))
print("done")
