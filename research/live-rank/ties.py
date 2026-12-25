"""Is a tie on points broken by fewer transfers? Same total, different rank, in the histories."""
import json,itertools,collections
H=[json.loads(l) for f in ("data/hist.jsonl","data/hist2.jsonl") for l in open(f)]
def tr(h,free): 
    skip={g for n,g in h["chips"] if n in ("wildcard","freehit")}; return sum(x[4] for x in h["cur"] if x[0] not in skip)
g=collections.defaultdict(dict)
for h in H:
    if h.get("cur") and h["cur"][-1][0]==16: g[h["cur"][-1][2]][h["id"]]=(h["cur"][-1][3],sum(x[4] for x in h["cur"]),tr(h,1))
for k,nm in ((1,"all transfers counted"),(2,"wildcard and free hit weeks left out")):
    ok=bad=tie=0
    for t,m in g.items():
        for a,b in itertools.combinations(m.values(),2):
            if a[k]==b[k]: tie+=abs(a[0]-b[0])<=60; continue
            if abs(a[0]-b[0])<=5: bad+=1; continue
            if (a[0]<b[0])==(a[k]<b[k]): ok+=1
            else: bad+=1
    print(nm,"agrees",ok,"disagrees",bad)
