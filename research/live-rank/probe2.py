"""Match day: once a minute, do FPL's public pages move? Five managers' pages and three overall-league pages (8 reads a minute), asked for
with a changing, unused page number so our relay's 5-minute copy doesn't hide the answer. Also saves each new site/live.json. ids and numbers only.
  python3 probe2.py <minutes> [gw]   -> data/probe2.jsonl, data/live/*.json"""
import json, sys, time, os, urllib.request
from relay import Relay
IDS = [int(x) for x in json.load(open("data/sample.json"))["ids"][::370]][:5]; PAGES = [20, 2000, 40000]
N = int(sys.argv[1]); GW = int(sys.argv[2]) if len(sys.argv) > 2 else 17
r = Relay(gap=1); os.makedirs("data/live", exist_ok=True); prev = None; end = time.time() + N * 60 - 30
while True:
    t0 = time.time(); m = int(t0 // 60) % 90000 + 2
    d = r.batch([f"entry/{i}/history/?page={m}" for i in IDS] + [f"leagues-classic/314/standings/?page_standings={p}&page_new_entries={m}" for p in PAGES])
    o = dict(at=time.strftime("%H:%M:%S", time.gmtime()), e={}, p={})
    for key, v in d.items():
        if "error" in v: o.setdefault("err", []).append([key.split("?")[0], v["error"]])
        elif "standings" in v: x = v["standings"]["results"][0]; o["p"][v["standings"]["page"]] = [x["entry"], x["rank"], x["total"], x["event_total"]]; o["stamp"] = v.get("last_updated_data")
        elif "current" in v: c = v["current"][-1]; o["e"][key.split("/")[1]] = [c["event"], c["points"], c["total_points"], c["overall_rank"]]
    try:
        L = json.loads(urllib.request.urlopen(urllib.request.Request("https://fpllab.co.uk/live.json", headers={"User-Agent": "fpl-lab-research"}), timeout=20).read()); o["live"] = [L.get("gw"), L.get("updated")]
        f = f"data/live/{str(L.get('updated'))[:19].replace(':','')}.json"
        if not os.path.exists(f): json.dump(L, open(f, "w"))
    except Exception as e: o["live"] = str(e)[:60]
    open("data/probe2.jsonl", "a").write(json.dumps(o) + "\n")
    now = json.dumps([o["e"], o["p"], o.get("err")])
    if now != prev: print(json.dumps(o), flush=True)
    prev = now
    if time.time() >= end: break
    time.sleep(max(1, 60 - (time.time() - t0)))
