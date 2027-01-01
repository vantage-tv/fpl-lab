"""Forecast rows by (season, deadline gw, id) with p60 from the shipped model (settings never from season scored), flag, news, return date; and outcomes h=0..5. -> tab.pkl"""
import sys; sys.dont_write_bytecode=True; sys.path[:0]=["..","/home/user/fpl-lab/engine"]; from base import *; import fpl_engine as E,datetime as dt,os
fixgw=lambda ss,g:np.where((ss=="2019-20")&(g>29),g-9,g)
B="/tmp/claude-0/s/711160020163/scratchpad/"
# p60 for each target season s, every row: P[s]
t3={}
def two(ex):
    k=tuple(sorted(ex))
    if k not in t3: t=tr&new&~np.isin(sea,ex); t3[k]=fit(X[t],y[t],sw[t])
    return t3[k]
buy[:]=np.where(np.isin(A.st,["a","d"]),buy,0); ix=np.arange(len(A)); P={}; rs=X[:,22]>0
def fade(p,C,h):
    off=(1-.6**h); a=p[:,0]; b=p[:,1]*np.exp(-C[0][22]*off); c=p[:,2]*np.exp(-C[1][22]*off); return c/(a+b+c)
for s in NEW:
    o=[z for z in NEW if z!=s]; q=np.zeros(len(y)); raw=np.zeros((len(y),3)); Cs={}
    for a in o: v=sea==a; C=two([a,s]); raw[v]=pr(X[v],C); Cs[a]=C
    c=crowd_fit(raw[:,2],tr&np.isin(sea,o)); C=two([s]); v=old|(sea==s); raw[v]=pr(X[v],C); F=crowd(raw,c,ix>=0); G=np.tile(F[:,2][:,None],6)
    for h in range(1,6):
        g=fade(F,C,h)
        for a in o: v=sea==a; g[v]=fade(F[v],Cs[a],h)
        G[rs,h]=g[rs]
    P[s]=G
P0=pickle.load(open("../P0.pkl","rb"))[0]; f=tr&new; print("max diff from P0, fit rows",max(np.abs(P[s][f&(sea==s),0]-P0[f&(sea==s),2]).max() for s in NEW))
# news + dates
T=A[["season","gw","id","pos","team","own","st","n_fx","listed","mins"]].copy(); N=[]; FX={}
M=pd.read_pickle("../match.pkl")
for s in OLD:
    fx=pd.read_csv(f"../../vold/{s}_fx.csv"); fx["event"]=fixgw(s,pd.to_numeric(fx.event)); fx=fx[fx.event.notna()&fx.finished.astype(bool)]; fx["k"]=pd.to_datetime(fx.kickoff_time,utc=True); FX[s]=fx[["event","team_h","team_a","k"]]
    ko1=fx.groupby("event").k.min(); m=M[M.season==s].copy(); m.loc[m.t<ko1.loc[1],"g"]=0; nx=m.g.map(lambda g:ko1[ko1.index>g].min()); m=m[(m.t<nx-pd.Timedelta(90,unit="min"))&(m.err<20000)|(m.g==0)].sort_values("t").drop_duplicates("g",keep="last")
    for r in m.itertuples():
        z=pd.read_csv(f"../snap/{s}_{r.h}.csv",encoding_errors="replace",low_memory=False); z["gw"]=r.g+1; z["season"]=s; z["saved"]=r.t
        if "news_added" not in z: z["news_added"]=None
        N.append(z[["season","gw","id","news","chance_of_playing_next_round","news_added","saved","status"]])
run=pickle.load(open(B+"jp/model/bench/cache/data.pkl","rb"))
for s,l,fn in(("2024-25","2024-2025","snap_2024-2025"),("2025-26","2025-2026","snap_2025-2026"),("2026-27","2026-2027","snap_best_2026-2027")):
    z=pd.read_pickle(B+f"jp/model/bench/{fn}.pkl"); z["gw"]+=1; z["season"]=s
    for c in("saved","news_added"): z[c]=z.get(c)
    N.append(z[["season","gw","id","news","chance_of_playing_next_round","news_added","saved","status"]])
    f=run[l].fixtures; f=f[f.finished]; FX[s]=pd.DataFrame(dict(event=f.event,team_h=f.team_h,team_a=f.team_a,k=pd.to_datetime(f.kickoff,utc=True)))
N=pd.concat(N,ignore_index=True).rename(columns=dict(chance_of_playing_next_round="ch")); N=N.drop_duplicates(["season","gw","id"],keep="last"); T=T.merge(N,on=["season","gw","id"],how="left"); assert len(T)==len(A); print("status match",(T.st==T.status).mean(),"news missing",T[T.st.isin(list("ids"))].news.isna().mean())
day={}; first={}
for s,f in FX.items():
    first[s]=f.groupby("event").k.min().to_dict()
    for r in f.itertuples():
        for t in(r.team_h,r.team_a): day.setdefault((s,int(r.event),int(t)),[]).append(r.k.date())
near=[first[s].get(g) for s,g in zip(T.season,T.gw)]
nn=T.news.fillna("").astype(str)
def dts(w): return [E.news_date(a,w,n.to_pydatetime().replace(tzinfo=None)) if a and n is not None and w.split("]")[-1] in a else None for a,n in zip(nn,near)]
T["back"]=dts("[Ee]xpected back"); T["until"]=dts("[Uu]ntil"); T["unk"]=nn.str.contains("nknown return"); 
T["dead"]=near; T["wks_flag"]=(pd.to_datetime(T.dead,utc=True)-pd.to_datetime(T.news_added,utc=True,errors="coerce")).dt.total_seconds()/86400
# how many deadlines in a row he had been flagged (this one included), and outcomes ahead
key={(s,g,i):(m,l,n,st) for s,g,i,m,l,n,st in zip(T.season,T.gw,T.id,T.mins,T.listed,T.n_fx,T.st)}
run_=[]; 
for s,g,i,st in zip(T.season,T.gw,T.id,T.st):
    k=0
    while k<40 and (s,g-k,i) in key and key[(s,g-k,i)][3] in "ids": k+=1
    run_.append(k)
T["run"]=run_
lastg={s:max(first[s]) for s in first}; rowm={s:dict() for s in first}
# mins from the vold/hist tables directly, so weeks without a saved file still count as outcomes
MI={}; 
for s in OLD:
    d=pd.read_csv(f"../../vold/{s}.csv",encoding_errors="replace",low_memory=False,on_bad_lines="skip").drop_duplicates(["element","fixture"],keep="last"); g=fixgw(s,d.GW).astype(int)
    for k,v in d.groupby([d.element,g]).minutes.sum().items(): MI[(s,int(k[1]),int(k[0]))]=v
for s,l in(("2024-25","2024-2025"),("2025-26","2025-2026"),("2026-27","2026-2027")):
    for k,v in run[l].hist.groupby(["element","event"]).minutes.sum().items(): MI[(s,int(k[1]),int(k[0]))]=v
O=np.full((len(T),6),np.nan); D0=np.full((len(T),6),np.nan); EN=np.full((len(T),6),np.nan); STT=np.full((len(T),6),"",dtype=object); rows=T.to_dict("records")
fl=json.load(open(B+"gap/mins19/lab/fit3.json"))["flag"]["both"]; FL={s:{int(a):b for a,b in fl[s[:5]+"20"+s[5:]].items()} for s in NEW}; print(FL); EN={s:np.full((len(T),6),np.nan) for s in NEW}
for j,r in enumerate(rows):
    s,g=r["season"],r["gw"]; gws=[g+h for h in range(6)]; gd={q:first[s][q].to_pydatetime().replace(tzinfo=None) for q in gws if q in first[s]}; cd={q:day[(s,q,r["team"])] for q in gws if (s,q,r["team"]) in day}
    pl=dict(status=r["st"],chance_of_playing_next_round=r["ch"],news="" if pd.isna(r["news"]) else r["news"])
    for z in NEW: EN[z][j]=E.availability(pl,gd,gws,cd,FL[z]) if r["st"]!="a" else 1.
    for h,q in enumerate(gws):
        d=cd.get(q)
        if q>lastg[s] or d is None or len(d)!=1 or (s=="2019-20" and g<=29<q): continue
        m=MI.get((s,q,r["id"])); STT[j,h]=key.get((s,q,r["id"]),("","","",""))[3]
        if m is None: m=np.nan if not r["listed"] and h==0 else 0
        O[j,h]=m; b=r["back"] if r["st"] in "idn" else r["until"]
        if b is not None and not pd.isna(b): D0[j,h]=(d[0]-b).days
pickle.dump(dict(T=T,P=P,O=O,D=D0,EN=EN,ST=STT),open("tab.pkl","wb")); print(len(T),T.groupby("st")[["unk"]].mean(),T.groupby("st").back.apply(lambda x:x.notna().mean()))
