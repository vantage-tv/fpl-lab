"""Step 2: draw the live sample by rank before GW16 and read those managers' picks (and histories, for GW15 and earlier).
data/sample.json {ids, w}; data/picksN.jsonl {id, chip, subs: [[out, in]], pts, cost, tot, rank, p: [[element, multiplier, captain c / vice v / ""], ...] in order 1-15}"""
import json, os, sys
from collect import get_hist, done
from relay import Relay
from pool import *
def get_picks(ids, gw, r):
    path = f"data/picks{gw}.jsonl"; ids = [i for i in ids if i not in done(path, "id")]
    with open(path, "a") as f:
        for a in range(0, len(ids), 16):
            part = ids[a:a + 16]; key = lambda i: f"entry/{i}/event/{gw}/picks/"; d = r.batch([key(i) for i in part])
            for i in part:
                v = d.get(key(i))
                if not v: continue
                if "error" in v:
                    if v["error"] == 404: f.write(json.dumps(dict(id=i, err=404)) + "\n")
                    continue
                h = v["entry_history"]; pk = sorted(v["picks"], key=lambda x: x["position"])
                f.write(json.dumps(dict(id=i, chip=v["active_chip"], subs=[[s["element_out"], s["element_in"]] for s in v["automatic_subs"]], pts=h["points"], cost=h["event_transfers_cost"],
                        tot=h["total_points"], rank=h["overall_rank"], p=[[x["element"], x["multiplier"], "c" if x["is_captain"] else "v" if x["is_vice_captain"] else ""] for x in pk])) + "\n")
            f.flush()
if __name__ == "__main__":
    if not os.path.exists("data/sample.json"):
        d = before(load()); i, w = thin(d, 2000, np.random.default_rng(16))
        json.dump(dict(ids=[int(x) for x in d["id"][i]], w=[float(x) for x in w], last=[float(x) for x in d["last"][i]]), open("data/sample.json", "w"))
    S = json.load(open("data/sample.json")); print(len(S["ids"]), "managers", flush=True)
    r = Relay(gap=2.0); import time; t = time.time()
    get_picks(S["ids"], 16, r); print("GW16 picks", round(time.time() - t), "s", r.reqs, "batches", flush=True)
    get_hist(S["ids"], "sample", r, "data/hist2.jsonl"); print("histories", round(time.time() - t), "s", flush=True)
    get_picks(S["ids"], 15, r); print("GW15 picks", round(time.time() - t), "s", "errors", sum(e for _, e in r.log))
