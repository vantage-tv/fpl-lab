"""Older seasons through the engine's own minutes_design. One row per player and deadline -> rows_<season>.pkl. Arg: season [nostarts]"""
import sys; sys.dont_write_bytecode=True; sys.path.insert(0,"/home/user/fpl-lab/engine"); import fpl_engine as E,pandas as pd,numpy as np,math; from types import SimpleNamespace as NS
s=sys.argv[1]; blank="nostarts" in sys.argv; y=int(s[:4]); pv=f"{y-1}-{str(y)[2:]}"; rd=lambda p:pd.read_csv(p,encoding_errors="replace",low_memory=False,on_bad_lines="skip")
fixgw=lambda ss,g:np.where((ss=="2019-20")&(g>29),g-9,g)
d=rd(f"../vold/{s}.csv").drop_duplicates(["element","fixture"],keep="last"); d["event"]=fixgw(s,d.GW).astype(int); has="starts" in d and not blank
if not has: d["starts"]=(d.minutes>=60)*1
elif s=="2022-23": d["starts"]=np.where(d.event<16,(d.minutes>=60)*1,d.starts)      # not recorded before GW16
fx=rd(f"../vold/{s}_fx.csv"); fx["event"]=fixgw(s,pd.to_numeric(fx.event)); fx=fx[fx.event.notna()&fx.finished.astype(bool)].assign(event=lambda z:z.event.astype(int)); fx["kickoff"]=pd.to_datetime(fx.kickoff_time,utc=True); fx["finished"]=True
M=pd.read_pickle("match.pkl"); M=M[M.season==s].copy(); ko1=fx.groupby("event").kickoff.min(); M.loc[M.t<ko1.loc[1],"g"]=0; nx=M.g.map(lambda g:ko1[ko1.index>g].min()); M=M[(M.t<nx-pd.Timedelta(90,unit="min"))&(M.err<20000)|(M.g==0)].sort_values("t").drop_duplicates("g",keep="last"); stale={}
sn=[]
for r in M.itertuples():
    f=rd(f"snap/{s}_{r.h}.csv"); f["gw"]=r.g; stale[r.g]=(nx[r.Index]-r.t).total_seconds()/3600; sn.append(f[["id","code","web_name","team","element_type","status","news","chance_of_playing_next_round","now_cost","selected_by_percent","penalties_order" if "penalties_order" in f else "id","gw"]].set_axis("id code web_name team element_type status news chance_of_playing_next_round now_cost selected_by_percent po gw".split(),axis=1))
sn=pd.concat(sn,ignore_index=True); sn["now_cost"]=sn.now_cost/10
managers=d.drop_duplicates(["element","event"]).groupby("event").selected.sum()/15
# last season: league minutes by player code
pc=rd(f"../vold/{pv}_raw.csv").set_index("id").code; p=rd(f"../vold/{pv}.csv").drop_duplicates(["element","fixture"],keep="last"); pm=p.groupby(p.element.map(pc)).minutes.sum().to_dict()
sel=d.drop_duplicates(["element","event"]).set_index(["element","event"]).selected.to_dict(); tgt=d.groupby(["element","event"]).minutes.sum().to_dict()
E.USE_MINUTES_EXTRAS=False; assert E.USE_MINUTES_REST; out=[]
for k in sorted(set(d.event)):
    if k<2: continue
    z=sn[sn.gw==k-1]
    if not len(z) or (k-1) not in managers.index and not len(d[d.event<k]): print(s,"no file before GW",k); continue
    P=z.drop(columns="gw").reset_index(drop=True); code=dict(zip(P.id,P.code)); prior={i:{} for i,c in code.items() if pm.get(c,0)>=900}
    cut=NS(players=P,fixtures=fx.assign(finished=fx.event<k),hist=d[d.event<k][["element","event","minutes","starts","fixture"]],snaps=sn,player_prior=prior)
    X=E.minutes_design(cut,k-1); pk=fx[fx.event==k]; nf=pd.concat([pk.team_h,pk.team_a]).value_counts().to_dict(); own0=pd.to_numeric(P.selected_by_percent,errors="coerce").fillna(0)
    pe=max([e for e in managers.index if e<k]); ex=[100*sel[(i,k)]/managers[k] if (i,k) in sel else o for i,o in zip(P.id,own0)]; typ=P.now_cost[(own0>=1)&(P.status!="u")].groupby(P.element_type).median()
    for pid,c,nm,pos,o,o0,pr,st,ch,t in zip(P.id.astype(int),P.code,P.web_name,P.element_type,ex,own0,P.now_cost,P.status.fillna("a"),P.chance_of_playing_next_round,P.team):
        if pid not in X or pos>4: continue
        m=tgt.get((pid,k)); was=100*sel[(pid,pe)]/managers[pe] if (pid,pe) in sel else o
        out.append(dict(season=s,gw=k,id=pid,code=c,name=nm,pos=pos,team=t,own=o,own_snap=o0,st=st,ch=ch,n_fx=nf.get(t,0),listed=m is not None,mins=float(m or 0),x=X[pid],buy=min(.7,max(-.7,math.log(max(o,.05)/max(was,.05)))),lown=math.log(max(o,.1)),price=min(6.,max(-2.,pr-typ.get(pos,pr))),cost=pr,lm=pm.get(c),stale=stale[k-1]))
R=pd.DataFrame(out); R.to_pickle(f"rows_{s}{'_ns' if blank else ''}.pkl"); q=R[(R.st=="a")&(R.n_fx==1)&R.listed]; o=q[q.own>=1]
print(s,len(R),"weeks",R.gw.nunique(),"usable",len(q),"owned",len(o),"60+",round((o.mins>=60).mean(),3),"none",round((o.mins==0).mean(),3),R.x.iloc[0].shape,flush=True)
