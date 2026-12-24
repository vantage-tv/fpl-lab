import json,math,sys,pickle; sys.path.insert(0,'../../engine')
ds,prev=pickle.load(open('mdl/ds.pkl','rb')); PR={}
for s_,d_ in(('this',ds),('last',prev)):
    q=d_.snaps[['id','gw','now_cost']]; PR[s_]={(int(a),int(b)):float(c) for a,b,c in zip(q.id,q.gw,q.now_cost) if c==c}
own=json.load(open('risk/own.json')); V={1:(1.9,1.9),2:(1.4,2.65),3:(.35,2.82),4:(-.3,3.7)}; out={}
for s in('this','last'):
    d=json.load(open(f'mdl/pj_pen_{s}.json')); chk=[]
    for k,w in d['weeks'].items():
        o=own[s].get(k,{})
        for p in w['players']: p['price']=round(PR[s].get((p['id'],int(k)-1),p['price']*10),1); p['own']=o.get(str(p['id']),0)
        H=len(w['gws']); P=w['players']
        for p in P: p['eo']=[]; p['cs']=[]; p['var']=[]
        for t in range(H):
            st=[p['own']/100/(1+math.exp(-2*(p['ep'][t]-2.6))) for p in P]; cp=[p['own']*math.exp(1.5*p['ep'][t]) if p['pos']>1 else 0 for p in P]; cs=sum(cp)
            if t==0: chk.append((sum(st),max(cp)/cs))
            for p,a,c in zip(P,st,cp): p['eo'].append(round(a+c/cs,3)); p['var'].append(round(max(0.5,V[p['pos']][0]+V[p['pos']][1]*p['ep'][t]),2))
    a=d['actual']
    fld=[sum(p['eo'][0]*a[k].get(str(p['id']),[0,0])[0] for p in w['players']) for k,w in d['weeks'].items()]
    print(s,'starters in the average team %.1f'%(sum(c[0] for c in chk)/len(chk)),'top captain share %.2f'%(sum(c[1] for c in chk)/len(chk)),'average team points a week %.1f'%(sum(fld)/len(fld)))
    out[s]=d
json.dump(out,open('risk/rp/pj.json','w'))

for s in out:
    v=[p['price'] for w in out[s]['weeks'].values() for p in w['players']]; print(s,'prices',min(v),max(v))
