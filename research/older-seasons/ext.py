from desc import *
import numpy as np
W=np.where(own>=1,3.,1.); gw=T.gw.to_numpy(); ids=T.id.to_numpy()
import os
d0=pickle.load(open("tab.pkl","rb")); MI={}
run=pickle.load(open("../../jp/model/bench/cache/data.pkl","rb")); fixgw=lambda ss,g:np.where((ss=="2019-20")&(g>29),g-9,g)
for z in ("2018-19","2019-20","2020-21","2021-22","2022-23","2023-24"):
    d=pd.read_csv(f"../../vold/{z}.csv",encoding_errors="replace",low_memory=False,on_bad_lines="skip").drop_duplicates(["element","fixture"],keep="last"); g=fixgw(z,d.GW).astype(int)
    for (a,b),v in d.groupby([d.element,g]).minutes.sum().items(): MI[z,int(a),int(b)]=v
for z,l in(("2024-25","2024-2025"),("2025-26","2025-2026"),("2026-27","2026-2027")):
    for (a,b),v in run[l].hist.groupby(["element","event"]).minutes.sum().items(): MI[z,int(a),int(b)]=v
p=np.where(s=="2026-27",0,0).astype(float)
PP=np.nanmean([P[z][:,0] for z in NEW],axis=0); last={z:max(k[2] for k in MI if k[0]==z) for z in set(s)}
def share(mask,h):
    i=np.where(mask&(gw+h<=np.array([last[z] for z in s])))[0]; i=[j for j in i if (s[j],ids[j],gw[j]+h) in MI]
    w=W[i]; do=np.array([MI[s[j],ids[j],gw[j]+h]>=60 for j in i])*1.; return (w*do).sum()/max(1e-9,(w*PP[i]).sum()),len(i)
unk=G["i unknown"]; fit_=(st=="a")
rec=np.isin(s,NEW); big=(own>=1)|(PP>=.4)
print("weeks ahead (2=next but one): unknown/fit ratio, n; recent only")
for h in range(1,13):
    a,n=share(unk&big,h); f,_=share(fit_&big,h); b,m=share(unk&big&rec,h); c,_=share(fit_&big&rec,h); print(h+1,round(a/f,3),n,"|",round(b/c,3),m)
# dates: by bin, separately overdue at the deadline
B0=D[:,0]; 
fade=[1]+[share(fit_&big,h)[0]/share(fit_&big,0)[0] for h in range(1,6)]
idt=G["i date"]; ok=~np.isnan(did)
for nm,m0 in(("date already passed at the deadline",B0>=0),("date still to come",B0<0)):
    for lo,hi in((-999,-15),(-14,-8),(-7,-1),(0,3),(4,7),(8,14),(15,999)):
        o=[]
        for z in(np.ones(len(s),bool),rec):
            m=(idt&m0&big&z)[:,None]&(D>=lo)&(D<=hi)&ok&(np.arange(6)>0)[None,:]; w=W[:,None]*np.ones((1,6)); o.append((round((w*np.nan_to_num(did))[m].sum()/max(1e-9,(w*(PP[:,None]*np.array(fade)))[m].sum()),2),int(m.sum())))
        print(nm,lo,hi,"all",o[0],"recent",o[1])
