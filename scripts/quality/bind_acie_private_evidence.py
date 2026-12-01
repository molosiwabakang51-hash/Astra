"""Bind reviewer credits to exact native execution records (model-only routes).

This does not grade answers or certify external custody. All private material
remains local. Reviewers retain a transcript digest independently before grading.
"""
import argparse
import hashlib
import json
from pathlib import Path
from evaluate_acie_strategic_v2 import (index_manifest,manifest_digest,read_json,require,matches,HEX,ATTEST)
from run_acie_private_model_only import (
    COMPLETION_TOKEN_MARGIN, EXECUTION_ROUTES, MAX_TURNS, file_sha, private_plan,
)

MAX_TRANSCRIPT=64*1024*1024
MAX_LINE=1024*1024
CASE_KEYS={"variant_id","family_id","dimension","rubric_sha256"}
OUTPUT_KEYS={"text","tokens","stop","truncated","elapsed_ms"}
EXEC_KEYS=CASE_KEYS|{"outputs","outcome","failure","elapsed_ms","native_generated","assisted","expected_turns","completed_turns"}

def digest_bytes(raw):return hashlib.sha256(raw).hexdigest()

def strict_line(raw):
    def unique(pairs):
        out={}
        for k,v in pairs:
            require(k not in out,"duplicate transcript key");out[k]=v
        return out
    def bad(_):raise ValueError("nonfinite transcript JSON")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=bad)

def read_transcripts(path,expected):
    require(matches(HEX,expected),"missing externally retained transcript digest")
    require(not path.is_symlink() and path.is_file(),"invalid transcript path")
    with path.open("rb") as f:raw=f.read(MAX_TRANSCRIPT+1)
    require(0<len(raw)<=MAX_TRANSCRIPT and digest_bytes(raw)==expected,"transcript hash mismatch")
    require(raw.endswith(b"\n"),"incomplete final transcript line")
    lines=raw[:-1].split(b"\n")
    require(len(lines)==200 and all(0<len(x)<=MAX_LINE for x in lines),"incomplete or oversized transcript")
    return [(strict_line(line),digest_bytes(line+b"\n")) for line in lines]

def validate_attempt(row,planned,turns,*,allow_assisted=False,max_tokens=1024+COMPLETION_TOKEN_MARGIN):
    require(isinstance(row,dict) and set(row)==EXEC_KEYS,"invalid execution schema")
    require(all(row[k]==planned[k] for k in CASE_KEYS),"transcript commitment mismatch")
    require(type(row["expected_turns"]) is int and row["expected_turns"]==len(turns) and 1<=len(turns)<=MAX_TURNS,"wrong conversation length")
    require(type(row["elapsed_ms"]) is int and row["elapsed_ms"]>=0,"invalid duration")
    outputs=row["outputs"]
    require(isinstance(outputs,list) and len(outputs)<=len(turns),"invalid output count")
    completed=0
    for i,o in enumerate(outputs):
        require(isinstance(o,dict) and set(o)==OUTPUT_KEYS and isinstance(o["text"],str) and len(o["text"])<=1000000,"invalid output")
        require(type(o["tokens"]) is int and 0<=o["tokens"]<=max_tokens and type(o["elapsed_ms"]) is int and o["elapsed_ms"]>=0,"invalid token/duration count")
        require(o["stop"] in ("eos","word","limit") and type(o["truncated"]) is bool,"invalid completion boundary")
        ok=o["stop"]=="eos" and not o["truncated"] and bool(o["text"].strip())
        if ok:completed+=1
        else:require(i==len(outputs)-1,"generation continued after failure")
    require(type(row["completed_turns"]) is int and row["completed_turns"]==completed,"completion count mismatch")
    require(row["native_generated"] is bool(outputs) and type(row["assisted"]) is bool and (allow_assisted or row["assisted"] is False),"model-only execution mismatch")
    require(sum(o["elapsed_ms"] for o in outputs)<=row["elapsed_ms"]+len(outputs),"inconsistent elapsed time")
    if row["outcome"]=="complete":
        require(completed==len(turns) and row["failure"] is None,"incomplete successful attempt")
    else:
        require(row["outcome"]=="failed" and completed<len(turns) and row["failure"] in ("incomplete_generation","native_or_context_failure"),"invalid failed attempt")
        if row["failure"]=="incomplete_generation":require(bool(outputs) and completed==len(outputs)-1,"missing failed generation")
        else:require(completed==len(outputs),"inconsistent native failure")
    return row

def build_run(manifest,expected,form,route,private,execution,transcript_sha,review,policy_path=None,calculator_bridge=None):
    require(matches(HEX,expected) and manifest_digest(manifest)==expected,"external freeze mismatch")
    configs,planned=index_manifest(manifest)
    require(form in ("A","B") and route in EXECUTION_ROUTES,"unsupported route")
    c=configs[route]
    invoke=None
    policy=None
    max_tokens=1024+COMPLETION_TOKEN_MARGIN
    if route=="adaptive":
        from acie_private_adaptive import adaptive_policy_ok,validate_trace as validate_adaptive_trace
        require(policy_path is not None and file_sha(policy_path)==c["policy_sha256"],"adaptive policy identity mismatch")
        policy=read_json(policy_path)
        require(adaptive_policy_ok(policy,c["context_tokens"]),"invalid adaptive policy")
    elif route=="symbolic":
        from acie_private_symbolic import policy_ok as symbolic_policy_ok,validate_trace as validate_symbolic_trace,local_bridge
        require(policy_path is not None and file_sha(policy_path)==c["policy_sha256"],"symbolic policy identity mismatch")
        policy=read_json(policy_path)
        require(symbolic_policy_ok(policy,c["context_tokens"]),"invalid symbolic policy")
        invoke=local_bridge(calculator_bridge,policy["bridge_sha256"])
    else:
        if policy_path is not None:
            from run_acie_private_model_only import policy_ok
            require(file_sha(policy_path)==c["policy_sha256"],"model-only policy identity mismatch")
            policy=read_json(policy_path)
            require(policy_ok(policy,c["context_tokens"]),"invalid model-only policy")
            max_tokens=policy["max_new_tokens"]+COMPLETION_TOKEN_MARGIN
    if route!="symbolic":require(calculator_bridge is None,"unexpected calculator bridge")
    meta=read_json(execution/"execution.json")
    require(isinstance(meta,dict) and meta.get("status")=="UNREVIEWED_NATIVE_OUTPUTS" and meta.get("route")==route and meta.get("form")==form and meta.get("configuration")==c and meta.get("freeze_sha256")==expected and type(meta.get("attempts")) is int and meta["attempts"]==200 and meta.get("transcript_sha256")==transcript_sha and meta.get("independent_rating") is None,"execution metadata mismatch")
    spec=policy.get("native_profile") if policy is not None else None
    if spec is not None:
        from acie_native_runtime_profile import validate_record
        validate_record(meta.get("native_profile"),spec,c["runtime_sha256"])
    else:require("native_profile" not in meta,"runtime profile requires frozen policy")
    plan=private_plan(private,planned[form,route])
    raw=read_transcripts(execution/"private-transcripts.jsonl",transcript_sha)
    require(isinstance(review,dict) and set(review)=={"form","route","freeze_sha256","transcript_sha256","attestations","cases"} and review["form"]==form and review["route"]==route and review["freeze_sha256"]==expected and review["transcript_sha256"]==transcript_sha,"review identity mismatch")
    att=review["attestations"]
    require(isinstance(att,dict) and set(att)==set(ATTEST) and all(att[k] is True for k in ATTEST),"missing independent attestations")
    require(isinstance(review["cases"],list) and len(review["cases"])==200,"missing reviews")
    by_id={}
    for row in review["cases"]:
        require(isinstance(row,dict) and set(row)=={"variant_id","line_sha256","credits","peak_ram_bytes"},"invalid review schema")
        v=row["variant_id"]
        require(isinstance(v,str) and v in planned[form,route] and v not in by_id,"review identity mismatch")
        require(matches(HEX,row["line_sha256"]) and type(row["credits"]) is int and row["credits"] in (0,1,2) and type(row["peak_ram_bytes"]) is int and row["peak_ram_bytes"]>0,"invalid review values")
        by_id[v]=row
    cases=[]
    for (case,turns),(row,line_sha) in zip(plan,raw,strict=True):
        if route=="adaptive":row=validate_adaptive_trace(row,policy,c["context_tokens"])
        elif route=="symbolic":row=validate_symbolic_trace(row,turns,policy,c["context_tokens"],invoke)
        validate_attempt(row,case,turns,allow_assisted=route=="symbolic",max_tokens=max_tokens)
        item=by_id[case["variant_id"]]
        require(item["line_sha256"]==line_sha,"reviewed transcript line differs")
        require(row["outcome"]!="failed" or item["credits"]==0,"credit on failed attempt")
        cases.append(dict(case,evidence_id="native-"+line_sha,credits=item["credits"],reviewed=True,
            outcome=row["outcome"],route=route,native_generated=row["native_generated"],assisted=row["assisted"],
            elapsed_ms=row["elapsed_ms"],peak_ram_bytes=item["peak_ram_bytes"]))
    return dict(form=form,route=route,configuration=c,cases=cases,**att)

def main():
    import os
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("manifest","private","execution","review","output"):p.add_argument(name,type=Path)
    p.add_argument("--expected-freeze-sha256",required=True)
    p.add_argument("--expected-transcript-sha256",required=True)
    p.add_argument("--form",choices=("A","B"),required=True)
    p.add_argument("--route",choices=EXECUTION_ROUTES,required=True)
    p.add_argument("--adaptive-policy","--route-policy",dest="adaptive_policy",type=Path)
    p.add_argument("--calculator-bridge",type=Path)
    a=p.parse_args()
    run=build_run(read_json(a.manifest),a.expected_freeze_sha256,a.form,a.route,a.private,a.execution,a.expected_transcript_sha256,read_json(a.review),a.adaptive_policy,a.calculator_bridge)
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(run,f,indent=2,allow_nan=False)
if __name__=="__main__":main()
