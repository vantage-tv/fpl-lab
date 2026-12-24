import json,glob,collections,random,statistics as S
def load():
    d=collections.defaultdict(dict)
    for f in glob.glob('o_*.json'):
        n,s=f.split('/')[-1][2:].split('_')[:2]
        for o in json.load(open(f))['out']: d[(n,s)][o['s']]=o['log']
    return d
d=load(); names=list(dict.fromkeys(k[0] for k in d))
for s in('this','last'):
    B=d.get(('ship',s),{})
    for n in names:
        X=d.get((n,s),{}); c=[q for q in X if q in B]
        if not c: continue
        L=[len(X[q]) for q in c][0]
        rel=[[w[1]-w[2] for w in X[q]] for q in c]; six=[sum(r[i:i+6]) for r in rel for i in range(0,len(r)-5,1)]
        diff=[[a[1]-b[1] for a,b in zip(X[q],B[q])] for q in c]; tot=[sum(x) for x in diff]
        random.seed(1); bs=[]
        for _ in range(400):
            wk=[]; 
            while len(wk)<L: a=random.randrange(L); wk+=[(a+j)%L for j in range(4)]
            sq=[random.choice(diff) for _ in diff]; bs.append(sum(sum(x[w] for w in wk[:L]) for x in sq)/len(sq))
        print(f"{s} {n:5} teams {len(c):2} weeks {L} pts/wk {S.mean(w[1] for q in c for w in X[q]):.2f} v ship season {S.mean(tot):+.1f} (se {S.pstdev(bs):.1f}) | v average team/wk {S.mean(x for r in rel for x in r):+.2f} sd wk {S.pstdev([x for r in rel for x in r]):.1f} sd 6wk {S.pstdev(six):.1f} | moves/wk {S.mean(w[3] for q in c for w in X[q]):.2f} hits {sum(w[4] for q in c for w in X[q])/len(c):.1f} own% {S.mean(w[5] for q in c for w in X[q]):.0f} proj/wk {S.mean(w[6] for q in c for w in X[q]):.2f}")
