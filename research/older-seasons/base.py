"""Shared table for the older-seasons test. from base import *   (run from this folder)
A: one row per player and deadline, nine seasons. X: the engine's 23 inputs (MINUTES_FEATURES, RETURN, PRICE, HABIT, REST). y: 0 no minutes, 1 = 1-59, 2 = 60+.
tr: usable rows (not flagged, one match, listed). own1: owned by 1%+. NEW: the three recent seasons (scored); OLD: six older ones (only ever used for fitting).
score(q, q0, label): change in Brier score for 60+ (x1000, minus = better), mean over gameweeks (weeks resampled for the error)."""
import sys,os,warnings; sys.dont_write_bytecode=True; warnings.filterwarnings("ignore"); import numpy as np,pandas as pd,pickle,json; from scipy.optimize import minimize
H_=os.path.dirname(os.path.abspath(__file__)); NEW=["2024-25","2025-26","2026-27"]; OLD=["2018-19","2019-20","2020-21","2021-22","2022-23","2023-24"]
def make():
    import subprocess
    L=os.path.join(H_,"../jp/model/lab"); c=os.getcwd(); os.chdir(L); sys.path.insert(0,L); import explore as Z; os.chdir(c)
    R=Z.R.copy(); R["x"]=list(Z.V["rest"]); R["season"]=R.season.str[:5]+R.season.str[7:]; R=R[["season","gw","id","pos","team","own","st","n_fx","listed","mins","x","buy","lown","price","lm"]]; R["stale"]=np.nan
    A=pd.concat([pd.read_pickle(f"{H_}/rows_{s}.pkl") for s in OLD]+[R],ignore_index=True); A.to_pickle(f"{H_}/all.pkl")
if not os.path.exists(f"{H_}/all.pkl"): make()
A=pd.read_pickle(f"{H_}/all.pkl"); X=np.vstack(A.x); y=np.where(A.mins==0,0,np.where(A.mins<60,1,2)); tr=((A.st=="a")&(A.n_fx==1)&A.listed.astype(bool)).to_numpy(); own1=(A.own>=1).to_numpy(); sea=A.season.to_numpy(); gw=A.gw.to_numpy(); old=np.isin(sea,OLD); new=~old
sw=np.where(own1,3.,1.); rng=np.random.default_rng(1)
def fit(X,y,w,l2=1.,pen=None,b0=None):
    n,p=X.shape; Y=np.zeros((n,3)); Y[np.arange(n),y]=1; pen=np.full(2*p,l2) if pen is None else pen; c=np.zeros(2*p) if b0 is None else b0.ravel()
    def f(b):
        C=b.reshape(2,p); Z=np.c_[np.zeros(n),X@C[0],X@C[1]]; Z-=Z.max(1,keepdims=True); P=np.exp(Z); P/=P.sum(1,keepdims=True); return -(w*np.log(P[np.arange(n),y]+1e-12)).sum()+(pen*(b-c)**2).sum(),-((w[:,None]*(Y-P))[:,1:].T@X).ravel()+2*pen*(b-c)
    return minimize(f,c,jac=True,method="L-BFGS-B",options=dict(maxiter=1500)).x.reshape(2,p)
def pr(X,C): Z=np.c_[np.zeros(len(X)),X@C[0],X@C[1]]; Z-=Z.max(1,keepdims=True); P=np.exp(Z); return P/P.sum(1,keepdims=True)
L=lambda p:np.log(np.clip(p,.01,.99)/(1-np.clip(p,.01,.99))); buy=A.buy.to_numpy(float); lown=A.lown.to_numpy(float)
def crowd_fit(q,m,a=30.):       # the engine's crowd_minutes layer: 60+ log odds, buying, ownership
    Z0=np.c_[L(q),buy,lown]; B=Z0[m]; mu,sd=B.mean(0),B.std(0)+1e-9; mu[0],sd[0]=0,1; Z=np.c_[(B-mu)/sd,np.ones(len(B))]; b=np.zeros(4); b[0]=1; p0=b.copy(); R_=np.r_[np.full(3,a),1e-6]; yy=(y[m]==2)*1.
    for _ in range(14): p=1/(1+np.exp(-Z@b)); W=p*(1-p)+1e-6; b=b-np.linalg.solve((Z*W[:,None]).T@Z+np.diag(R_),Z.T@(p-yy)+R_*(b-p0))
    r=b[:-1]/sd; return np.r_[r,b[-1]-(r*mu).sum()]
def crowd(P,c,u):               # P: (n,3) for rows u
    z=c[0]*L(P[:,2])+c[1]*buy[u]+c[2]*lown[u]+c[3]; n=np.minimum(.97,1/(1+np.exp(-z))); o=P.copy(); o[:,2]=n; o[:,1]=np.minimum(1-n,P[:,1]*np.minimum(3,(1-n)/np.maximum(1e-6,1-P[:,2]))); o[:,0]=1-o[:,1]-o[:,2]; return o
def loss(P): r=np.arange(len(y)); return 1000*(P[:,2]-(y==2))**2,-1000*np.log(np.clip(P[r,y],1e-6,1)),1000*(P[:,0]-(y==0))**2
def score(P,P0,lab,mask=None,show=True):
    o=[]; a,b=loss(P),loss(P0); res={}
    for nm,m in(("owned",tr&own1&new),("everyone",tr&new)):
        if mask is not None: m=m&mask
        for i,k in enumerate(("Brier60","logloss","Brier0")):
            if nm=="everyone" and k=="Brier0": continue
            d=pd.Series((a[i]-b[i])[m]).groupby([sea[m],gw[m]]).mean(); v=d.to_numpy(); se=v[rng.integers(0,len(v),(3000,len(v)))].mean(1).std(); res[nm,k]=(v.mean(),se,(v<0).sum(),len(v),d.groupby(level=0).mean().round(2).tolist()); o.append(f"{nm} {k} {v.mean():+.2f} ({se:.2f}) {(v<0).sum()}/{len(v)} {res[nm,k][4]}")
    if show: print(f"{lab:34s} "+" | ".join(o),flush=True)
    return res
def loso(X,w_old=0.,l2=1.,extra=None,shift=None,ww=None,years=OLD):
    """Settings for each recent season come from the other two, plus the older seasons at weight w_old. shift: offsets used in fitting only ('season' or None). Crowd layer refitted on the recent ones only, out of sample."""
    ww=sw if ww is None else ww; yr=np.isin(sea,years); N=X.shape[1]; w=ww*np.where(old,w_old,1.)
    Q=np.c_[X,np.column_stack([(sea==s)*1. for s in years])] if shift and w_old else X; pen=np.full(2*Q.shape[1],l2)
    if Q.shape[1]>N: pen=pen.reshape(2,-1); pen[:,N:]=.1; pen=pen.ravel()
    def F(ex): t=tr&~np.isin(sea,ex)&(new|(yr&(w_old>0))); return fit(Q[t],y[t],w[t],pen=pen)[:,:N]
    C={s:F([s]) for s in NEW}; two={frozenset(e):F(e) for e in((NEW[0],NEW[1]),(NEW[0],NEW[2]),(NEW[1],NEW[2]))}; P=np.zeros((len(y),3)); raw=P.copy(); cr={}
    for s in NEW:
        u=sea==s; raw[u]=pr(X[u],C[s]); q=np.zeros(len(y)); o=[z for z in NEW if z!=s]
        for a in o: v=sea==a; q[v]=pr(X[v],two[frozenset((a,s))])[:,2]
        cr[s]=crowd_fit(q,tr&np.isin(sea,o)); P[u]=crowd(raw[u],cr[s],u)
    return P,raw,C,cr
