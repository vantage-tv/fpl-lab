import json, sys, os, statistics as st, math
names = [l.split()[0] for l in open("variants.txt")]
base = json.load(open("sim_current.json"))
print(f"{'setting':9} | {'this season (11 GWs)':^34} | {'last season (35 GWs)':^34} | moves/season  GK moves  hits  (last season, per squad)")
for v in names:
    if not os.path.exists(f"sim_{v}.json"): continue
    r = json.load(open(f"sim_{v}.json")); row = f"{v:9} |"
    for s in ("this", "last"):
        d = [a["total"] - b["total"] for a, b in zip(r[s], base[s])]
        m = st.mean(d); se = st.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else 0
        better = sum(1 for x in d if x > 0); worse = sum(1 for x in d if x < 0)
        row += f" {m:+6.1f} ± {se:4.1f}  (better {better:2}, worse {worse:2}) |"
    L = r["last"]
    row += f" {st.mean(x['moves'] for x in L):6.1f}  {st.mean(x['gkMoves'] for x in L):6.1f}  {st.mean(x['hits'] for x in L):5.1f}"
    print(row)
b = base["last"]; print("current, last season: mean points", round(st.mean(x["total"] for x in b)), "per squad; this season", round(st.mean(x["total"] for x in base["this"])))
