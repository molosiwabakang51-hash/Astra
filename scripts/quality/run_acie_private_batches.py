"""Reviewer-local deterministic batching for frozen ACIE v2 model-only routes.

Each batch restarts the same pinned runtime; never rerun completed batches,
discard failed attempts, or treat an interrupted batch as a completed run.
No private prompts, grading or transcript upload.
"""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import evaluate_acie_strategic_v2 as v
import run_acie_private_model_only as runner
from bind_acie_private_evidence import validate_attempt,strict_line,MAX_LINE,MAX_TRANSCRIPT

PROTOCOL="ACIE-strategic-v2-model-only-batches-v1"
SIZE=20
COUNT=10
def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def committed(obj,expected):
    v.require(v.matches(v.HEX,expected) and hmac.compare_digest(digest(obj),expected),"external batch commitment mismatch")

def make_plan(manifest,expected,form,route):
    v.require(v.matches(v.HEX,expected) and v.manifest_digest(manifest)==expected,"external freeze mismatch")
    configs,planned=v.index_manifest(manifest)
    v.require(form in v.FORMS and route in runner.ROUTES,"unsupported model-only route")
    v.require(len(planned[form,route])==SIZE*COUNT,"wrong batch size")
    # Manifest digest commits ordered variants. No private text in this plan.
    return dict(protocol=PROTOCOL,freeze_sha256=expected,form=form,route=route,
        configuration=configs[route],batch_size=SIZE,batches=COUNT,
        runtime_restart_per_batch=True,sample_rss=False)

def checked_plan(manifest,expected,plan,plan_sha):
    committed(plan,plan_sha)
    v.require(plan==make_plan(manifest,expected,plan["form"],plan["route"]),"batch plan differs")
    configs,planned=v.index_manifest(manifest)
    return planned[plan["form"],plan["route"]]

def batch_name(i):
    v.require(type(i) is int and 0<=i<COUNT,"invalid batch index")
    return f"batch-{i:02d}"

def subset(planned,i):
    batch_name(i)
    return dict(list(planned.items())[i*SIZE:(i+1)*SIZE])

def directory(path):
    v.require(path.is_dir() and not path.is_symlink(),"invalid batch directory")
    return path.resolve()

def read_regular(path,limit):
    v.require(path.is_file() and not path.is_symlink(),"invalid evidence path")
    with path.open("rb") as f:raw=f.read(limit+1)
    v.require(0<len(raw)<=limit,"empty or oversized evidence")
    return raw

def write_new(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())

def write_json(path,obj):
    write_new(path,(json.dumps(obj,indent=2,allow_nan=False)+"\n").encode())

def run_batch(manifest,expected,plan,plan_sha,i,private,policy,model,binary,adapter,root):
    planned=checked_plan(manifest,expected,plan,plan_sha)
    root=directory(root);dest=root/batch_name(i)
    v.require(not dest.exists() and not dest.is_symlink(),"batch already exists; preserve and audit it")
    c=plan["configuration"];route=plan["route"]
    for path,key in ((model,"base_sha256"),(binary,"runtime_sha256"),(policy,"policy_sha256")):
        v.require(runner.file_sha(path)==c[key],"frozen file identity mismatch")
    if route=="optimized":v.require(adapter is not None and runner.file_sha(adapter)==c["adapter_sha256"],"adapter mismatch")
    else:v.require(adapter is None,"unexpected adapter")
    p=v.read_json(policy)
    v.require(runner.policy_ok(p,c["context_tokens"]),"invalid frozen policy")
    cases=runner.private_plan(private,subset(planned,i))
    runner._execute_committed(cases,p,c,expected,plan["form"],route,policy,model,binary,adapter,dest,sample_rss=False)
    # The operator must seal and externally retain the resulting hashes.

def inspect_batch(manifest,expected,plan,plan_sha,i,private,root):
    planned=checked_plan(manifest,expected,plan,plan_sha)
    folder=directory(directory(root)/batch_name(i))
    v.require({p.name for p in folder.iterdir()}=={"execution.json","private-transcripts.jsonl"},"incomplete or unexpected batch contents")
    meta_bytes=read_regular(folder/"execution.json",v.MAX_BYTES)
    meta=strict_line(meta_bytes)
    raw=read_regular(folder/"private-transcripts.jsonl",MAX_TRANSCRIPT)
    sha=hashlib.sha256(raw).hexdigest()
    v.require(isinstance(meta,dict) and meta.get("status")=="UNREVIEWED_NATIVE_OUTPUTS"
        and meta.get("configuration")==plan["configuration"] and meta.get("form")==plan["form"]
        and meta.get("route")==plan["route"] and meta.get("freeze_sha256")==expected
        and type(meta.get("attempts")) is int and meta["attempts"]==SIZE
        and meta.get("transcript_sha256")==sha and meta.get("independent_rating") is None
        and "sampled_rss_sha256" not in meta,"batch metadata mismatch")
    v.require(raw.endswith(b"\n"),"interrupted final line")
    lines=raw[:-1].split(b"\n")
    v.require(len(lines)==SIZE and all(0<len(x)<=MAX_LINE for x in lines),"incomplete batch transcript")
    cases=runner.private_plan(private,subset(planned,i))
    failures=0
    for (case,turns),line in zip(cases,lines,strict=True):
        row=validate_attempt(strict_line(line),case,turns)
        failures+=row["outcome"]=="failed"
    seal=dict(index=i,attempts=SIZE,failed=failures,execution_sha256=hashlib.sha256(meta_bytes).hexdigest(),
                transcript_sha256=sha,plan_sha256=plan_sha)
    if "native_profile" in meta:
        from acie_native_runtime_profile import digest as profile_digest,validate_record
        profile=meta["native_profile"]
        v.require(isinstance(profile,dict),"invalid batch runtime profile")
        spec=dict(repack=profile.get("repack"),sha256=profile_digest(profile))
        validate_record(profile,spec,plan["configuration"]["runtime_sha256"])
        seal["native_profile"]=profile
    return seal,raw

def assemble(manifest,expected,plan,plan_sha,ledger,ledger_sha,private,root,out):
    checked_plan(manifest,expected,plan,plan_sha)
    committed(ledger,ledger_sha)
    v.require(isinstance(ledger,dict) and set(ledger)=={"protocol","plan_sha256","sealed_batches"}
        and ledger["protocol"]==PROTOCOL and ledger["plan_sha256"]==plan_sha
        and isinstance(ledger["sealed_batches"],list) and len(ledger["sealed_batches"])==COUNT,"incomplete external batch ledger")
    root=directory(root)
    v.require({p.name for p in root.iterdir()}=={batch_name(i) for i in range(COUNT)},"missing or unexpected batch directory")
    pieces=[];total=0;profile=None
    for i,seal in enumerate(ledger["sealed_batches"]):
        observed,raw=inspect_batch(manifest,expected,plan,plan_sha,i,private,root)
        v.require(seal==observed,"sealed batch changed or reordered")
        if i==0:profile=observed.get("native_profile")
        else:v.require(observed.get("native_profile")==profile,"native profile differs between batches")
        total+=len(raw);v.require(total<=MAX_TRANSCRIPT,"combined transcript too large")
        pieces.append(raw)
    combined=b"".join(pieces)
    meta=dict(status="UNREVIEWED_NATIVE_OUTPUTS",route=plan["route"],form=plan["form"],
        configuration=plan["configuration"],freeze_sha256=expected,attempts=COUNT*SIZE,
        transcript_sha256=hashlib.sha256(combined).hexdigest(),independent_rating=None,peak_ram_bytes=None,
        resource_note="Ten restarted batches; reviewer independently retains batch seals, verifies isolation and supplies per-case peak RAM. No automatic credits.")
    if profile is not None:meta["native_profile"]=profile
    # Validate every batch before writing. Output metadata written last as the
    # completion marker. Incomplete assembly is never usable by the binder.
    out.mkdir(parents=True,exist_ok=False,mode=0o700)
    write_new(out/"private-transcripts.jsonl",combined)
    write_json(out/"batch-lineage.json",dict(plan=plan,plan_sha256=plan_sha,ledger=ledger,ledger_sha256=ledger_sha))
    write_json(out/"execution.json",meta)
    return dict(status="UNREVIEWED_ASSEMBLED_NATIVE_OUTPUTS",attempts=COUNT*SIZE,
                failed=sum(s["failed"] for s in ledger["sealed_batches"]),
                transcript_sha256=meta["transcript_sha256"],independent_rating_certified=False)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest",type=Path);p.add_argument("--expected-freeze-sha256",required=True)
    sub=p.add_subparsers(dest="action",required=True)
    new=sub.add_parser("plan");new.add_argument("--form",choices=v.FORMS,required=True);new.add_argument("--route",choices=runner.ROUTES,required=True);new.add_argument("output",type=Path)
    for name in ("run","seal","assemble"):
        s=sub.add_parser(name);s.add_argument("plan",type=Path);s.add_argument("--expected-plan-sha256",required=True)
        s.add_argument("private",type=Path);s.add_argument("root",type=Path)
        if name!="assemble":s.add_argument("--index",type=int,required=True)
        if name=="run":
            for key in ("policy","model","binary"):s.add_argument("--"+key,type=Path,required=True)
            s.add_argument("--adapter",type=Path)
        if name=="seal":s.add_argument("output",type=Path)
        if name=="assemble":
            s.add_argument("ledger",type=Path);s.add_argument("--expected-ledger-sha256",required=True);s.add_argument("output",type=Path)
    a=p.parse_args()
    try:
        m=v.read_json(a.manifest);e=a.expected_freeze_sha256
        if a.action=="plan":
            plan=make_plan(m,e,a.form,a.route);write_json(a.output,plan);print(digest(plan));return 0
        plan=v.read_json(a.plan);h=a.expected_plan_sha256
        if a.action=="run":run_batch(m,e,plan,h,a.index,a.private,a.policy,a.model,a.binary,a.adapter,a.root)
        elif a.action=="seal":
            seal,_=inspect_batch(m,e,plan,h,a.index,a.private,a.root);write_json(a.output,seal)
        else:print(json.dumps(assemble(m,e,plan,h,v.read_json(a.ledger),a.expected_ledger_sha256,a.private,a.root,a.output)))
    except (ValueError,TypeError,KeyError,OSError,RuntimeError,RecursionError):
        print("Private batch operation failed; preserve existing evidence and inspect locally.");return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
