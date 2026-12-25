"""Step 1: overall-league pages (chosen by the table as it stands now) and random entry IDs' histories. No names are stored.
  python3 collect.py pages | ids
Files: data/pages.jsonl  {page, n: how many pages this one stands for, rows: [[entry, rank, last_rank, total, event_total], ...]}
       data/hist.jsonl   {id, src, cur: [[gw, points, total, overall_rank, transfers, hit cost, on bench], ...], chips: [[name, gw]]} or {id, src, err}"""
import json, random, sys, os
from relay import Relay
OV = "leagues-classic/314/standings/?page_standings={}"
#            first page, last page, every nth page
STRATA = [(1, 200, 1), (201, 2000, 8), (2001, 20000, 60), (20001, 99999, 320)]
def plan_pages(seed=1):
    rnd = random.Random(seed); out = []
    for a, b, k in STRATA:
        out += [(p, k) for p in range(a + rnd.randrange(k), b + 1, k)]
    return out
def hist_row(i, v, src):
    if not v or "error" in v: return dict(id=i, src=src, err=(v or {}).get("error", "none"))
    return dict(id=i, src=src, cur=[[c["event"], c["points"], c["total_points"], c["overall_rank"], c["event_transfers"], c["event_transfers_cost"], c["points_on_bench"]] for c in v["current"]],
                chips=[[c["name"], c["event"]] for c in v["chips"]])
def done(path, key):
    return {json.loads(l)[key] for l in open(path)} if os.path.exists(path) else set()
def get_hist(ids, src, r, path="data/hist.jsonl"):
    ids = [i for i in ids if i not in done(path, "id")]
    with open(path, "a") as f:
        for a in range(0, len(ids), 16):
            part = ids[a:a + 16]; d = r.batch([f"entry/{i}/history/" for i in part])
            for i in part:
                k = f"entry/{i}/history/"
                if k in d and (d[k].get("error") in (None, 404)): f.write(json.dumps(hist_row(i, d[k], src)) + "\n")
            f.flush()
def get_pages(pl, r, path="data/pages.jsonl"):
    pl = [x for x in pl if x[0] not in done(path, "page")]
    with open(path, "a") as f:
        for a in range(0, len(pl), 16):
            part = pl[a:a + 16]; d = r.batch([OV.format(p) for p, _ in part])
            for p, k in part:
                v = d.get(OV.format(p))
                if not v or "error" in v: continue
                assert v["standings"]["page"] == p
                f.write(json.dumps(dict(page=p, n=k, rows=[[x["entry"], x["rank"], x["last_rank"], x["total"], x["event_total"]] for x in v["standings"]["results"]])) + "\n")
            f.flush()
if __name__ == "__main__":
    r = Relay(gap=2.0)
    if sys.argv[1] == "pages":
        pl = plan_pages(); print(len(pl), "pages"); get_pages(pl, r)
    if sys.argv[1] == "ids":
        top = int(sys.argv[2]); rnd = random.Random(7); get_hist(rnd.sample(range(1, top + 1), int(sys.argv[3])), "rand", r)
    lat = sorted(x for x, _ in r.log); print("batches", r.reqs, "items", r.items, "median s", lat[len(lat) // 2], "p90", lat[int(len(lat) * .9)], "item errors", sum(e for _, e in r.log))
