"""Descriptive paired family sensitivity for public developmental diagnostics.

Two paraphrases are a single resampling unit. These intervals describe
resampling of the observed question families, not an independent population
or universal intelligence estimate. The sign-flip statistic is a sensitivity
calculation, not a randomized-trial significance claim.
"""
import argparse
from collections import defaultdict
import hashlib
from itertools import product
import json
from pathlib import Path
import random

SEED=11029
DRAWS=10000

def metrics(values,per_family):
    n=len(values)
    if not 2<=n<=20 or per_family not in (1,2) or any(type(x) is not int or abs(x)>per_family for x in values):
        raise ValueError("Unsupported family differences")
    total=sum(values);den=n*per_family
    nz=[x for x in values if x]
    extreme=sum(abs(sum(s*v for s,v in zip(sign,nz)))>=abs(total)
        for sign in product((-1,1),repeat=len(nz)))
    rng=random.Random(SEED)
    samples=sorted(100*sum(rng.choice(values) for _ in values)/den for _ in range(DRAWS))
    loo=[100*(total-v)/(den-per_family) for v in values]
    return dict(delta_pp=100*total/den,positive=sum(v>0 for v in values),
        negative=sum(v<0 for v in values),zero=sum(v==0 for v in values),
        bootstrap_95_pp=[samples[249],samples[9749]],leave_one_out_pp=[min(loo),max(loo)],
        sign_flip_fraction=extreme/(2**len(nz)))

def compare(a,b):
    if not isinstance(a,list) or not isinstance(b,list) or len(a)!=len(b) or not a:
        raise ValueError("Missing paired records")
    groups=defaultdict(list)
    for x,y in zip(a,b,strict=True):
        keys=lambda r:(r["ident"],r["form"],r["expected"])
        if keys(x)!=keys(y) or x.get("domain")!=y.get("domain"):
            raise ValueError("Unmatched case")
        if not isinstance(x["ident"],str) or not x["ident"] or type(x["form"]) is not int or x["form"] not in (0,1):
            raise ValueError("Invalid case")
        if type(x["correct"]) is not bool or type(y["correct"]) is not bool:
            raise ValueError("Invalid correctness")
        groups[x["ident"]].append((x["form"],x["correct"],y["correct"],x["expected"],x.get("domain")))
    ds=[];rs=[]
    for group in groups.values():
        if len(group)!=2 or {g[0] for g in group}!={0,1} or group[0][3:]!=group[1][3:]:
            raise ValueError("Not two equivalent forms")
        ds.append(sum(int(y)-int(x) for _,x,y,_,_ in group))
        rs.append(int(all(y for _,x,y,_,_ in group))-int(all(x for _,x,y,_,_ in group)))
    return dict(families=len(groups),prompts=len(a),prompt=metrics(ds,2),robust=metrics(rs,1))

def run(path,profile,arm=None):
    raw=path.read_bytes()
    if not 0<len(raw)<=16*1024*1024:raise ValueError("Report size")
    r=json.loads(raw)
    if profile=="continued":
        if r.get("source_reproduced") is not True or arm not in r["adapters"]:raise ValueError("Wrong source or arm")
        a,b=r["source"],r["adapters"][arm]["rows"]
    elif profile=="revision":
        if arm is not None or r.get("archived_direct_exact") is not True:raise ValueError("Wrong source")
        a,b=r["direct"]["cross"],r["adaptive"]["cross"]
    elif profile=="symbolic":
        if arm is not None or r.get("adapted_direct_reproduced") is not True:raise ValueError("Wrong source")
        a,b=r["routes"]["adapted_direct"],r["routes"]["adapted_symbolic"]
    else:raise ValueError("Unknown profile")
    return dict(report_sha256=hashlib.sha256(raw).hexdigest(),profile=profile,arm=arm,
        seed=SEED,draws=DRAWS,**compare(a,b),official_ai_rating=None,
        scope="Descriptive paired family bootstrap and exact sign flips, reused public development prompts; no independent rating or population inference.")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("report",type=Path)
    p.add_argument("--profile",choices=("continued","revision","symbolic"),required=True);p.add_argument("--arm")
    a=p.parse_args();print(json.dumps(run(a.report,a.profile,a.arm),indent=2,allow_nan=False))
