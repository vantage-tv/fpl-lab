from desc import *; rng=np.random.default_rng(1); W=np.where(own>=1,3.,1.)[:,None]*np.ones((1,6)); ok=~np.isnan(did); H=np.arange(6)
ii=G["i unknown"]; idt=G["i date"]; gw=T.gw.to_numpy(); run=T.run.to_numpy(); fitp=(st=="a")
BIN=[(-999,-8),(-7,-1),(0,3),(4,7),(8,14),(15,999)]; RUN=[(1,2),(3,6),(7,99)]
L=lambda q:np.log(np.clip(q,.01,.99)/(1-np.clip(q,.01,.99)))
def ratio(pp,m,prior=1.,k=5.): m=m&ok; return ((W*np.nan_to_num(did))[m].sum()+k*prior)/((W*pp)[m].sum()+k)
def build(v,pp,ee,fs):
    """new availability (n,6) from seasons fs"""
    f=np.isin(s,fs)[:,None]; a=ee.copy(); tab={}; col=lambda h:(H==h)[None,:]
    fd=[1.]+[ratio(pp,fitp[:,None]&f&col(h)) for h in range(1,6)]; fd=np.array(fd)/1. if v in "DE" else np.ones(6)
    def put(m,nm,h=None): r=ratio(pp,m&f,.5); tab[nm]=r; a[m]=r
    for h in range(1,6):
        if v=="F":
            for x,(lo,hi) in enumerate(RUN): put((ii&(run>=lo)&(run<=hi))[:,None]&col(h),("unk",x,h))
        else: put(ii[:,None]&col(h),("unk",h))
        if v in "CDF":
            for g in("d75","d50","d25"): put(G[g][:,None]&col(h),(g,h))
        if v in "DE": 
            for m in([ii]+([G[g] for g in("d75","d50","d25")] if v=="D" else [])): a[m,h]=np.minimum(1,a[m,h]/fd[h])
    if v in "BCDF":
        for lo,hi in BIN:
            m=idt[:,None]&(D>=lo)&(D<=hi)&(H>0)[None,:]; r=ratio(pp/1. if v!="D" else pp*fd,m&f,.5); a[m]=min(1,r) if v=="D" else r; tab["date",lo]=r
    return np.minimum(a,1.05),tab
def ls(q,i): t=np.nan_to_num(did); return 1000*(q-t)**2 if i==0 else -1000*np.log(np.clip(np.where(t==1,q,1-q),1e-3,1))
def weekly(q1,q0,m,i,ss):
    x=ls(q1,i)-ls(q0,i); mm=m[:,None]&ok&(H>0)[None,:]; o={}
    for z in ss:
        r=[]
        for g in range(2,39):
            k=mm[(s==z)&(gw==g)]; 
            if k.any(): r.append(x[(s==z)&(gw==g)][k].mean())
        o[z]=np.array(r)
    return o
def boot(o,n=4000):
    v=np.concatenate(list(o.values())); tot=np.zeros(n); N=0
    for r in o.values():
        l=len(r); nb=int(np.ceil(l/6)); st_=rng.integers(0,l,(n,nb)); ix=((st_[:,:,None]+np.arange(6))%l).reshape(n,-1)[:,:l]; tot+=r[ix].sum(1); N+=l
    return v.mean(),(tot/N).std(),(v<-1e-9).sum(),len(v)
def rep(Q,lab,masks):
    for nm,m in masks.items():
        t=[]
        for i,k in enumerate(("Brier","logloss")):
            o={z:weekly(Q[z],p0[z],m,i,[z])[z] for z in NEW}; b=boot(o); t.append(f"{k} {b[0]:+.2f} ({b[1]:.2f}) {b[2]}/{b[3]} "+" ".join(f"{r.mean():+.2f}({boot({0:r})[1]:.2f})" for r in o.values()))
        print(f"{lab:7s} {nm:16s} "+" | ".join(t),flush=True)
allv=[(v,f) for v in "ABCDEF" for f in("8s","2s")]; SE=list(np.unique(s)); p0={z:np.clip(P[z]*EN[z],0,1) for z in NEW}
live=st!="u"; masks={"owned":live&(own>=1),"everyone":live,"owned flagged":np.isin(st,list("id"))&(own>=1)}
if __name__=="__main__":
    m=masks["owned"]; print("base Brier owned",{z:round(ls(p0[z],0)[(m&(s==z))[:,None]&ok&(H>0)].mean(),1) for z in NEW},"flagged",{z:round(ls(p0[z],0)[(masks["owned flagged"]&(s==z))[:,None]&ok&(H>0)].mean(),1) for z in NEW})
    Q={}
    for v,f in allv:
        Q[v,f]={}
        for z in NEW:
            fs=[q for q in(SE if f=="8s" else NEW) if q!=z]; a,t=build(v,P[z],EN[z],fs); Q[v,f][z]=np.clip(P[z]*a,0,1)
            if f=="8s" and z=="2026-27" and v in "CDF": print(v,{str(k):round(float(x),2) for k,x in t.items()})
        rep(Q[v,f],v+f,masks if v in "ACD" else {k:masks[k] for k in("owned","owned flagged")})
    # choice without the scored season: refit with both z and a left out, score on a
    pick={}
    for z in NEW:
        sc={}
        for v,f in allv:
            r=[]
            for a in NEW:
                if a==z: continue
                fs=[q for q in(SE if f=="8s" else NEW) if q not in(z,a)]; av,_=build(v,P[a],EN[a],fs); r.append(weekly(np.clip(P[a]*av,0,1),p0[a],m,0,[a])[a])
            sc[v,f]=np.concatenate(r).mean()
        pick[z]=min(sc,key=sc.get); print("chosen for",z,pick[z],{a+b:round(x,2) for (a,b),x in sc.items()})
    rep({z:Q[pick[z]][z] for z in NEW},"CHOSEN",masks)
    import json; pickle.dump((Q,pick),open("q.pkl","wb"))
    # by week ahead and group, for variant D and C
    for v in "CD":
        for g in("i unknown","i date","d75","d50","d25"):
            print(v,g,"said before/after/did wk2..6:"," ".join("%.2f/%.2f/%.2f"%tuple(np.concatenate([(x[z] if x is not None else did)[(G[g]&(own>=1)&(s==z)&ok[:,h]),h] for z in NEW]).mean() for x in(p0,Q[v,"8s"],None)) for h in range(1,6)))
    # information: fit players
    from scipy.optimize import minimize
    for f in("8s","2s"):
        q1,q2={}, {}
        for z in NEW:
            fs=np.isin(s,[q for q in(SE if f=="8s" else NEW) if q!=z]); a1=p0[z].copy(); a2=p0[z].copy(); tt=[]
            for h in range(1,6):
                k=fitp&fs&ok[:,h]; r=ratio(P[z],(fitp&fs)[:,None]&(H==h)[None,:]); a1[fitp,h]=P[z][fitp,h]*r; x=np.c_[L(P[z][:,h]),np.ones(len(s))]; b=np.array([1.,0]); w=W[k,0]; yy=did[k,h]
                for _ in range(12): e=1/(1+np.exp(-x[k]@b)); b+=np.linalg.solve((x[k]*(w*e*(1-e))[:,None]).T@x[k],x[k].T@(w*(yy-e)))
                a2[fitp,h]=1/(1+np.exp(-x[fitp]@b)); tt.append((round(r,3),b.round(2).tolist()))
            q1[z],q2[z]=a1,a2
        print(f,tt); rep(q1,"G1"+f,{"owned fit":fitp&(own>=1)}); rep(q2,"G2"+f,{"owned fit":fitp&(own>=1)})
