"""Audit the canonical ACIE ledger and bulk batch register without changing checkboxes.

Legacy engineering checks include investigations and partial integration;
never infer complete implementation or integration from them. Explicit stage
claims are structurally checked, not independently authenticated. Formal
R-register is separate.
"""
import argparse,json,re
from pathlib import Path
ROW=re.compile(r"^- \[([ x])\] (ACIE-\d{3}) (.+)$",re.M)
CATEGORY=re.compile(r"^## (\d+)\. (.+?) \((\d+)/(\d+)\)$",re.M)
STAGES=("implemented","integrated","testing_passed","verified")
DEFECT_KEYS={"id","component","requirements","severity","reproduction","root_cause","dependencies","consequence","correction","status","evidence"}
CRITICAL={"security","data_loss","invalid_evidence","blocking_inference","blocking_build","architecture"}
def require(flag,message):
    if not flag:raise ValueError(message)
def parse_ledger(text):
    rows={};categories=[];matches=list(CATEGORY.finditer(text))
    require(len(matches)==10,"canonical category count")
    for i,m in enumerate(matches):
        n,name,checked,total=m.groups();part=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]
        group=list(ROW.finditer(part))
        require(int(n)==i+1 and len(group)==int(total) and sum(x[1]=="x" for x in group)==int(checked),"category count")
        ids=[]
        for row in group:
            mark,ident,title=row.groups()
            require(ident==f"ACIE-{len(rows)+1:03d}" and ident not in rows,"canonical sequence")
            rows[ident]=dict(title=title,category=name,legacy_engineering_checked=mark=="x")
            ids.append(ident)
        categories.append(dict(name=name,ids=ids))
    require(len(rows)==119,"canonical denominator")
    return rows,categories

def audit(ledger,register):
    rows,categories=parse_ledger(ledger)
    require(isinstance(register,dict) and set(register)=={"version","batches","defects","requirement_stage_evidence"} and register["version"]==1,"register schema")
    require(isinstance(register["batches"],list) and isinstance(register["defects"],list) and isinstance(register["requirement_stage_evidence"],dict),"register collections")
    def refs(values):
        require(isinstance(values,list) and values and len(set(values))==len(values) and all(v in rows for v in values),"canonical requirement scope")
    def evidence(values):
        require(isinstance(values,list) and values and all(isinstance(v,str) and v.strip() for v in values),"evidence references required")
    advanced=set();seen=set()
    for b in register["batches"]:
        require(set(b)=={"id","requirements","status","evidence","limitations"} and b["id"] not in seen,"batch identity")
        seen.add(b["id"]);refs(b["requirements"]);evidence(b["evidence"])
        require(b["status"] in {"committed","testing","tested","integrated","blocked","rejected"} and isinstance(b["limitations"],str) and b["limitations"].strip(),"batch status")
        advanced.update(b["requirements"])
    seen=set();counts={}
    for d in register["defects"]:
        require(set(d)==DEFECT_KEYS and d["id"] not in seen,"defect identity")
        seen.add(d["id"]);refs(d["requirements"]);evidence(d["evidence"])
        require(d["severity"] in CRITICAL|{"high","medium","low"} and d["status"] in {"open","deferred","correction_pending","resolved"},"defect status")
        require(not(d["severity"] in CRITICAL and d["status"]=="deferred"),"critical defect cannot be deferred")
        for k in ("component","reproduction","root_cause","dependencies","consequence","correction"):
            require(isinstance(d[k],str) and d[k].strip(),"defect field")
        counts[d["status"]]=counts.get(d["status"],0)+1
    claims={s:set() for s in STAGES}
    # The original checkmarks include completed research investigations.
    # Stage metrics require separate, full-requirement evidence; no promotion
    # from legacy checks, scoped batches, or successful CI alone.
    for ident,stages in register["requirement_stage_evidence"].items():
        require(ident in rows and isinstance(stages,dict) and set(stages)<=set(STAGES),"stage identity")
        for stage,claim in stages.items():
            require(isinstance(claim,dict) and set(claim)=={"evidence","scope"} and isinstance(claim["scope"],str) and claim["scope"].strip(),"stage evidence schema")
            evidence(claim["evidence"]);claims[stage].add(ident)
    # No stage inferred from batch-level CI, or acceptance inferred from ACIE.
    require(claims["integrated"]<=claims["implemented"],"integrated without implementation")
    require(claims["testing_passed"]<=claims["implemented"],"tested without implementation")
    require(claims["verified"]<=claims["testing_passed"] & claims["integrated"],"verified without testing/integration")
    result={"denominator":119,"scope_advanced":len(advanced),"legacy_engineering_checked":sum(r["legacy_engineering_checked"] for r in rows.values()),
        "explicit_stage_claims":{s:len(v) for s,v in claims.items()},
        "unknown_or_not_documented":{s:119-len(v) for s,v in claims.items()},
        "stage_note":"Explicit full-requirement stage claims with references, not independently authenticated evidence; missing claims are unknown, not proof of absence.",
        "formal_acceptance":"separate R-register; not inferred",
        "defect_counts":counts,
        "categories":[dict(name=c["name"],denominator=len(c["ids"]),scope_advanced=len(advanced.intersection(c["ids"])),
            legacy_engineering_checked=sum(rows[i]["legacy_engineering_checked"] for i in c["ids"]),
            explicit_stage_claims={s:len(v.intersection(c["ids"])) for s,v in claims.items()}) for c in categories]}
    return result
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path);p.add_argument("register",type=Path)
    a=p.parse_args();print(json.dumps(audit(a.ledger.read_text(),json.loads(a.register.read_text())),indent=2))
if __name__=="__main__":main()
