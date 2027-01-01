"""Which gameweek does each saved player file reflect? Compare its season minutes with the sum of the match rows."""
import pandas as pd,numpy as np,os
L=[l.split() for l in open("commits.txt")]; out=[]
for s in sorted({l[0] for l in L}):
    d=pd.read_csv(f"../vold/{s}.csv",encoding_errors="replace",low_memory=False,on_bad_lines="skip",usecols=["element","GW","minutes","kickoff_time"])
    d["GW"]=np.where((s=="2019-20")&(d.GW>29),d.GW-9,d.GW); d["ko"]=pd.to_datetime(d.kickoff_time,utc=True)
    c=d.pivot_table(index="element",columns="GW",values="minutes",aggfunc="sum").fillna(0).cumsum(axis=1); c[0]=0; first=d.groupby("GW").ko.min(); end=d.groupby("GW").ko.max()
    for _,h,t in sorted([l for l in L if l[0]==s],key=lambda l:pd.Timestamp(l[2])):
        try: r=pd.read_csv(f"snap/{s}_{h[:10]}.csv",encoding_errors="replace",low_memory=False)
        except Exception as e: print(s,h[:10],e); continue
        m=r.set_index("id").minutes; i=m.index.intersection(c.index); e={g:np.abs(c.loc[i,g]-m[i]).sum() for g in c}; g=min(e,key=e.get)
        out.append(dict(season=s,h=h[:10],t=pd.Timestamp(t).tz_convert("UTC"),g=g,err=e[g],tot=m.sum(),nxt=first[first.index>g].min() if (first.index>g).any() else None,flagged=(r.status!="a").sum(),n=len(r)))
o=pd.DataFrame(out); o["hrs_to_next"]=(pd.to_datetime(o.nxt)-o.t).dt.total_seconds()/3600; o.to_pickle("match.pkl")
for s,z in o.groupby("season"):
    print(s,"files",len(z),"missing deadlines",sorted(set(range(1,38))-set(z.g)),"inexact",[(int(a),int(b)) for a,b in zip(z.g,z.err) if b>0][:12],"saved after next kick-off",int((z.hrs_to_next<0).sum()),"median hours before",round(z.hrs_to_next.median(),0))
