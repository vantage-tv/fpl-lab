from base import *; from concurrent.futures import ProcessPoolExecutor as PE
if not os.path.exists("P0.pkl"): pickle.dump(loso(X),open("P0.pkl","wb"))
V={"w.1":(.1,None),"w.25":(.25,None),"w.5":(.5,None),"w1":(1.,None),"w.25 shift":(.25,"s"),"w.5 shift":(.5,"s"),"w1 shift":(1.,"s"),"22-24 only w.5 shift":(.5,"s",OLD[4:]),"22-24 only w1 shift":(1.,"s",OLD[4:])}
def go(k): v=V[k]; return k,loso(X,v[0],shift=v[1],years=v[2] if len(v)>2 else OLD)
if __name__=="__main__":
    P0=pickle.load(open("P0.pkl","rb")); J=json.load(open("../jp/model/lab/fit.json"))["rest"]["coef"]; print("rows",len(A),"usable old",(tr&old).sum(),"new",(tr&new).sum(),"| reproduces shipped settings, max diff",max(np.abs(P0[2][s]-np.array(J[s[:5]+"20"+s[5:]])).max() for s in NEW))
    a=loss(P0[0]); m=tr&own1&new; print("baseline owned Brier60",pd.Series(a[0][m]).groupby(sea[m]).mean().round(2).to_dict()); O={}
    with PE(4) as ex:
        for k,r in ex.map(go,V): O[k]=r; score(r[0],P0[0],k)
    pickle.dump(O,open("b1.pkl","wb"))
