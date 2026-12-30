# Sums up decisions.js: python3 decisions_sum.py [folder with the o_dec_*.json files]. Seasons: a 2024/25, b 2025/26, c 2026/27. The ± groups by gameweek only.
import json,glob,os,sys,numpy as np
rows=[]
for f in glob.glob(os.path.join(sys.argv[1] if len(sys.argv)>1 else '.','o_dec_*.json')):
    s=os.path.basename(f).split('_')[2]
    for t in json.load(open(f))['out']:
        for l in t['log']:
            if l[9]: rows.append((s,l[0],t['s'],l[9]))
print(len(rows),'decisions')
def cmp(name,A,B,cond,net=True):
    P=[];R=[];P1=[];R1=[];C=[];S=[]
    for s,w,t,d in rows:
        a,b=d.get(A),d.get(B)
        if not a or not b or not cond(d,a,b): continue
        h=4*(a['hit']-b['hit']) if net else 0
        P.append(sum(a['p'])-sum(b['p'])-h);R.append(sum(a['r'])-sum(b['r'])-h)
        P1.append(a['p'][0]-b['p'][0]-h);R1.append(a['r'][0]-b['r'][0]-h);C.append((s,w));S.append(s)
    if len(P)<5: print(name,'n',len(P));return
    R=np.array(R,float);S=np.array(S)
    def se(x):
        x=np.array(x,float);g={}
        for c,v in zip(C,x-x.mean()): g[c]=g.get(c,0)+v
        return (sum(v*v for v in g.values()))**.5/len(x)
    print(f"{name:42s} n{len(P):4d} 6wk proj {np.mean(P):5.1f} real {R.mean():5.1f} ±{se(R):.1f} | 1wk proj {np.mean(P1):4.1f} real {np.mean(R1):4.1f} ±{se(R1):.1f} | won {np.mean(R>0)*100:.0f}% |",{q:round(float(R[S==q].mean()),1) for q in 'abc' if (S==q).any()})
nn=lambda x:len(x['i'])
print('against no transfer, squads then left alone, hits taken off')
cmp('ship any',"ship","none",lambda d,a,b:nn(a)>0)
for k in (1,2,3): cmp(f'ship {k}',"ship","none",lambda d,a,b,k=k:nn(a)==k or (k==3 and nn(a)>3))
cmp('best single',"l1","none",lambda d,a,b:nn(a)==1)
print('extra moves')
cmp('free (2+) v best single','free','l1',lambda d,a,b:nn(a)>=2 and nn(b)==1)
cmp(' ..no extra hit','free','l1',lambda d,a,b:nn(a)>=2 and a['hit']==0)
cmp(' ..with a hit','free','l1',lambda d,a,b:nn(a)>=2 and a['hit']>0)
cmp('free (3) v best two','free','l2',lambda d,a,b:nn(a)>=3 and nn(b)==2)
cmp('best two v best single','l2','l1',lambda d,a,b:nn(a)==2 and nn(b)==1)
print('by objective gap, free v l1 when they differ')
for lo,hi in ((0,.5),(.5,1),(1,2),(2,4),(4,99)):
    cmp(f' gap {lo}-{hi}','free','l1',lambda d,a,b:nn(a)!=nn(b) and lo<=a['obj']-b['obj']<hi)
print('ship v none by gap')
for lo,hi in ((0,1),(1,2),(2,4),(4,99)):
    cmp(f' gap {lo}-{hi}','ship','none',lambda d,a,b:nn(a)>0 and lo<=a['obj']-b['obj']<hi)
print('skipped by the bars: free v ship'); cmp('free v ship','free','ship',lambda d,a,b:a['i']!=b['i'])
