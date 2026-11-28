"""Validate ACIE strategic v2 independent assessment metadata, never grade answers.

The protocol is separate from v1; do not reinterpret historical results.
External reviewer custody, independent rubric authorship and hardware evidence
are required outside this validator.
"""
import argparse
import hashlib
import hmac
import json
from pathlib import Path
from evaluate_acie_assessment import (MODEL,HEX,COMMIT,OPAQUE,manifest_digest,resource_summary)

PROTOCOL="ACIE-strategic-v2"
WEIGHTS={"general_abstract":20,"multistep":15,"language":10,"mathematical":10,
         "context":10,"cross_domain":10,"factual":10,"memory_knowledge":5,
         "verification":5,"planning":5}
COUNTS={k:2*v for k,v in WEIGHTS.items()}
ROUTES=("unmodified","optimized","adaptive","symbolic","complete","android")
FORMS=("A","B")
CONFIG={"commit","base_sha256","adapter_sha256","policy_sha256","runtime_sha256",
        "device_label","environment","apk_sha256","context_tokens"}
ATTEST=("independent_review","private_fresh_variants","rubrics_frozen_before_run",
        "no_training_on_variants","no_external_ai","offline","restarted_before_run")
MAX_BYTES=16*1024*1024

def require(flag,message):
    if not flag:raise ValueError(message)

def matches(pattern,value):
    return isinstance(value,str) and pattern.fullmatch(value) is not None

def config_ok(c,route):
    if not isinstance(c,dict) or set(c)!=CONFIG:return False
    if c["base_sha256"]!=MODEL or not matches(COMMIT,c["commit"]):return False
    if not all(matches(HEX,c[k]) for k in ("policy_sha256","runtime_sha256")):return False
    if not matches(OPAQUE,c["device_label"]) or type(c["context_tokens"]) is not int or not 1<=c["context_tokens"]<=32768:return False
    if route=="unmodified":
        if c["adapter_sha256"] is not None:return False
    elif not matches(HEX,c["adapter_sha256"]):return False
    if route=="android":
        return c["environment"]=="physical_android" and matches(HEX,c["apk_sha256"])
    return c["environment"]=="host_cpu" and c["apk_sha256"] is None

def read_json(path):
    def unique(pairs):
        d={}
        for k,v in pairs:
            require(k not in d,"duplicate JSON key");d[k]=v
        return d
    def bad(_):raise ValueError("nonfinite JSON")
    import math
    def finite(x):
        v=float(x);require(math.isfinite(v),"nonfinite JSON");return v
    with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
    require(len(raw)<=MAX_BYTES,"metadata size limit")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=bad,parse_float=finite)

def index_manifest(m):
    require(isinstance(m,dict) and set(m)=={"protocol","configurations","runs"} and m["protocol"]==PROTOCOL+"-freeze","manifest protocol")
    configs=m["configurations"]
    require(isinstance(configs,dict) and set(configs)==set(ROUTES),"six configurations required")
    for route,c in configs.items():require(config_ok(c,route),"invalid configuration: "+route)
    # Comparable host routes use the same frozen base, context, runtime and
    # hardware; adapted routes share identical optimized neural weights.
    host=[configs[r] for r in ROUTES[:-1]]
    for k in ("base_sha256","runtime_sha256","context_tokens","device_label"):
        require(all(c[k]==host[0][k] for c in host),"host comparison mismatch: "+k)
    require(configs["unmodified"]["policy_sha256"]==configs["optimized"]["policy_sha256"],"model-only policy mismatch")
    require(len({configs[r]["adapter_sha256"] for r in ROUTES[1:]})==1,"different adapted weights")
    require(configs["android"]["context_tokens"]==configs["complete"]["context_tokens"],"android context mismatch")
    require(isinstance(m["runs"],list) and len(m["runs"])==12,"twelve planned runs required")
    expected={(f,r) for f in FORMS for r in ROUTES}
    runs={};variants=set();rubrics=set();families={}
    for run in m["runs"]:
        require(isinstance(run,dict) and set(run)=={"form","route","cases"},"invalid planned run")
        f,r=run["form"],run["route"]
        require(isinstance(f,str) and isinstance(r,str) and (f,r) in expected and (f,r) not in runs,"invalid planned route")
        cases=run["cases"]
        require(isinstance(cases,list) and len(cases)==200,"200 planned cases required")
        counts=dict.fromkeys(WEIGHTS,0);by_id={};by_family={}
        for c in cases:
            require(isinstance(c,dict) and set(c)=={"variant_id","family_id","dimension","rubric_sha256"},"invalid planned case")
            v,g,d,h=(c[k] for k in ("variant_id","family_id","dimension","rubric_sha256"))
            require(matches(OPAQUE,v) and v not in variants and matches(OPAQUE,g) and g not in by_family and isinstance(d,str) and d in WEIGHTS and matches(HEX,h) and h not in rubrics,"duplicate or invalid variant/family/rubric")
            variants.add(v);rubrics.add(h);by_id[v]=c;by_family[g]=d;counts[d]+=1
        require(counts==COUNTS,"domain allocation mismatch")
        if f in families:require(families[f]==by_family,"matched family mismatch")
        else:families[f]=by_family
        runs[f,r]=by_id
    require(not (set(families["A"])&set(families["B"])),"forms overlap")
    return configs,runs

def evaluate(record,manifest,expected_digest):
    try:
        require(matches(HEX,expected_digest) and hmac.compare_digest(manifest_digest(manifest),expected_digest),"external commitment mismatch")
        configs,planned=index_manifest(manifest)
        require(isinstance(record,dict) and set(record)=={"protocol","runs"} and record["protocol"]==PROTOCOL,"record protocol")
        require(isinstance(record["runs"],list) and len(record["runs"])==12,"twelve result runs required")
        results={};evidence=set();family_credits={}
        for run in record["runs"]:
            require(isinstance(run,dict),"invalid run")
            f,r=run.get("form"),run.get("route")
            require(isinstance(f,str) and isinstance(r,str) and (f,r) in planned and (f,r) not in results,"invalid result route")
            require(run.get("configuration")==configs[r],"result configuration differs")
            require(all(run.get(k) is True for k in ATTEST),"missing independent attestation")
            if r=="android":require(run.get("airplane_mode") is True and run.get("wifi_disabled") is True and run.get("physical_device") is True,"missing handset attestation")
            rows=run.get("cases")
            require(isinstance(rows,list) and len(rows)==200,"200 attempts required")
            credits=dict.fromkeys(WEIGHTS,0);seen=set();fc={}
            for c in rows:
                require(isinstance(c,dict),"invalid result case")
                v=c.get("variant_id")
                require(matches(OPAQUE,v) and v in planned[f,r] and v not in seen,"variant mismatch")
                seen.add(v);p=planned[f,r][v]
                require(all(c.get(k)==p[k] for k in ("family_id","dimension","rubric_sha256")),"case commitment differs")
                ident=c.get("evidence_id")
                require(matches(OPAQUE,ident) and ident not in evidence,"duplicate evidence")
                evidence.add(ident)
                value=c.get("credits");outcome=c.get("outcome")
                require(type(value) is int and value in (0,1,2) and c.get("reviewed") is True,"invalid review")
                require(outcome in ("complete","failed") and (outcome!="failed" or value==0),"invalid outcome")
                require(type(c.get("native_generated")) is bool and (outcome!="complete" or c["native_generated"]),"non-neural completion")
                require(c.get("route")==r and type(c.get("assisted")) is bool,"missing assistance declaration")
                if r in ("unmodified","optimized","adaptive"):require(c["assisted"] is False,"model-only contamination")
                for k in ("elapsed_ms","peak_ram_bytes"):
                    n=c.get(k);require(type(n) is int and n>=(1 if k=="peak_ram_bytes" else 0),"missing resource evidence")
                credits[p["dimension"]]+=value;fc[p["family_id"]]=value
            dimensions={k:v/4 for k,v in credits.items()}
            score=sum(dimensions.values())
            results[f,r]=dict(score=score,dimensions=dimensions,resources=resource_summary(rows),
                by_dimension_resources={d:resource_summary([c for c in rows if c["dimension"]==d]) for d in WEIGHTS})
            family_credits[f,r]=fc
        routes={}
        for r in ROUTES:
            scores=[results[f,r]["score"] for f in FORMS]
            routes[r]=dict(form_a=scores[0],form_b=scores[1],conservative_score=min(scores),spread=abs(scores[0]-scores[1]),
                numeric_80_met=min(scores)>=80,numeric_90_met=min(scores)>=90,
                gap_to_80=max(0,80-min(scores)),gap_to_90=max(0,90-min(scores)))
        paired={}
        for before,after in zip(ROUTES,ROUTES[1:]):
            pairs=[]
            for f in FORMS:
                a,b=family_credits[f,before],family_credits[f,after]
                pairs.extend((a[k],b[k]) for k in a)
            paired[before+"__"+after]=dict(families=len(pairs),gained=sum(b>a for a,b in pairs),
                lost=sum(b<a for a,b in pairs),unchanged=sum(a==b for a,b in pairs),
                mean_credit_change=sum(b-a for a,b in pairs)/len(pairs),
                note="Matched reviewer-designed variants, not identical prompts or causal isolation.")
        return dict(status="REVIEWED_ATTESTATIONS",routes=routes,runs={f+":"+r:v for (f,r),v in results.items()},
                    paired=paired,commitment_matched=True,independent_rating_certified=False,release_ready=False,
                    note="Metadata consistency only; no proof of independence, pre-run custody, grading accuracy, route enforcement or physical device behavior.")
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError):
        return dict(status="INCOMPLETE",routes=None,commitment_matched=False,independent_rating_certified=False,release_ready=False)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("record",type=Path)
    p.add_argument("--freeze-manifest",type=Path,required=True)
    p.add_argument("--expected-freeze-sha256",required=True)
    a=p.parse_args()
    try:res=evaluate(read_json(a.record),read_json(a.freeze_manifest),a.expected_freeze_sha256)
    except (OSError,ValueError,RecursionError):res=dict(status="INCOMPLETE",routes=None,independent_rating_certified=False,release_ready=False)
    print(json.dumps(res,indent=2,allow_nan=False))
    return 0 if res["status"]=="REVIEWED_ATTESTATIONS" else 1

if __name__=="__main__":raise SystemExit(main())
