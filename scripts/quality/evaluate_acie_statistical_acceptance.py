"""Prospective statistical acceptance supplement to v2; never certifies independence.

Independent bounded family scores, equal family weights (200 families per form).
KL-Chernoff inversion applies to independent [0,1] observations, not necessarily
identically distributed. It is conditional on reviewer-justified sampling.
"""
import argparse,hashlib,hmac,json,math,os
from pathlib import Path
import evaluate_acie_strategic_v2 as v

PROTOCOL="ACIE-strategic-v2-statistical-v1"
TARGET_ROUTES=("complete","android")
FLOORS={"80":60,"90":70}
METHOD="bounded-family-kl-chernoff-bonferroni-4"
ALPHA=.05

def kl(q,p):
    if not 0<=q<=1 or not 0<=p<=1:raise ValueError("Invalid proportion")
    if q==p:return 0.
    if p in (0.,1.):return math.inf
    return (q*math.log(q/p) if q else 0.)+((1-q)*math.log((1-q)/(1-p)) if q<1 else 0.)

def lower(q,n,alpha):
    if not 0<=q<=1 or type(n) is not int or n<1 or not 0<alpha<1:raise ValueError("Invalid interval")
    if q==0:return 0.
    threshold=math.log(1/alpha)/n
    lo,hi=0.,q
    for _ in range(64):
        mid=(lo+hi)/2
        if kl(q,mid)>threshold:lo=mid
        else:hi=mid
    # Conservative side of the root, never round upward.
    return lo

def interval(q,n,alpha=.05):
    return [lower(q,n,alpha/2),1-lower(1-q,n,alpha/2)]

def policy_for(manifest):
    v.index_manifest(manifest)
    return dict(protocol=PROTOCOL,freeze_sha256=v.manifest_digest(manifest),
                method=METHOD,alpha=ALPHA,domain_floors_percent=dict(FLOORS),
                acceptance_routes=list(TARGET_ROUTES),forms=list(v.FORMS))

def digest(policy):
    return hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def evaluate(record,manifest,expected,policy,expected_policy):
    # Both commitments must be retained externally before inference; the code
    # cannot establish timestamp, independent sampling or truthful attestations.
    v.require(v.matches(v.HEX,expected_policy) and hmac.compare_digest(digest(policy),expected_policy),"statistical freeze mismatch")
    v.require(policy==policy_for(manifest),"unexpected statistical policy")
    old=v.evaluate(record,manifest,expected)
    v.require(old["status"]=="REVIEWED_ATTESTATIONS","incomplete reviewed record")
    runs={};credits={};routes={}
    for run in record["runs"]:
        f,r=run["form"],run["route"]
        rows=run["cases"];n=len(rows)
        q=sum(c["credits"] for c in rows)/(2*n)
        domains={d:sum(c["credits"] for c in rows if c["dimension"]==d)/(2*v.COUNTS[d]) for d in v.WEIGHTS}
        ci=[100*x for x in interval(q,n)]
        simultaneous=100*lower(q,n,ALPHA/4)
        runs[f+":"+r]=dict(n=n,score=old["runs"][f+":"+r]["score"],ci95=ci,
            joint_acceptance_lower95=simultaneous if r in TARGET_ROUTES else None,
            domain_percent={d:100*x for d,x in domains.items()},
            failed=sum(c["outcome"]=="failed" for c in rows))
        credits[f,r]={c["family_id"]:c["credits"]/2 for c in rows}
    for r in v.ROUTES:
        rr=[runs[f+":"+r] for f in v.FORMS]
        bounds=[100*lower(x["score"]/100,x["n"],ALPHA/4) for x in rr]
        numeric={}
        for t in ("80","90"):
            floor=FLOORS[t]
            failures=[f+":"+d for f,x in zip(v.FORMS,rr,strict=True) for d,p in x["domain_percent"].items() if p<floor]
            numeric[t]=dict(eligible_route=r in TARGET_ROUTES,domain_floor_percent=floor,
                domain_failures=failures,lower_bound_met=min(bounds)>=int(t) if r in TARGET_ROUTES else None,
                conditional_statistical_gate_met=r in TARGET_ROUTES and min(bounds)>=int(t) and not failures)
        routes[r]=dict(form_scores=[x["score"] for x in rr],conservative_score=min(x["score"] for x in rr),
            joint_acceptance_lower95=min(bounds) if r in TARGET_ROUTES else None,thresholds=numeric)
    paired={}
    for before,after in zip(v.ROUTES,v.ROUTES[1:]):
        differences=[]
        for f in v.FORMS:
            a,b=credits[f,before],credits[f,after]
            differences.extend(b[k]-a[k] for k in sorted(a))
        n=len(differences);q=(sum(differences)/n+1)/2
        paired[before+"__"+after]=dict(families=n,mean_change_pp=100*(2*q-1),
            ci95_pp=[100*(2*x-1) for x in interval(q,n)],
            gains=sum(x>0 for x in differences),losses=sum(x<0 for x in differences),
            unchanged=sum(x==0 for x in differences))
    return dict(status="CONDITIONAL_STATISTICAL_DIAGNOSTIC",policy_sha256=expected_policy,
        freeze_sha256=expected,runs=runs,routes=routes,paired=paired,
        both_complete_routes_numeric={t:all(routes[r]["thresholds"][t]["conditional_statistical_gate_met"] for r in TARGET_ROUTES) for t in ("80","90")},
        independent_rating_certified=False,release_ready=False,
        limitations="95% intervals conditional on independent representative family sampling, bounded frozen credits and valid reviews. Bonferroni one-sided lower bounds jointly cover four E/F form means at least 95%; per-form and paired intervals are marginal. Domain floors are observed proportions, not confidence bounds. No custody, independence, retention, hardware or release certification.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--record",type=Path);p.add_argument("--policy",type=Path)
    p.add_argument("--expected-freeze-sha256");p.add_argument("--expected-policy-sha256")
    a=p.parse_args()
    try:
        m=v.read_json(a.manifest)
        if a.record is None:
            v.require(a.policy is None and a.expected_policy_sha256 is None and a.expected_freeze_sha256 is None,"unexpected freeze options")
            result=policy_for(m)
        else:
            v.require(a.policy is not None and a.expected_freeze_sha256 is not None and a.expected_policy_sha256 is not None,"missing external commitments")
            result=evaluate(v.read_json(a.record),m,a.expected_freeze_sha256,v.read_json(a.policy),a.expected_policy_sha256)
        fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(result,f,indent=2,allow_nan=False)
    except (ValueError,TypeError,KeyError,OSError,OverflowError,RecursionError):
        print("Statistical validation failed; inspect local committed inputs.")
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
