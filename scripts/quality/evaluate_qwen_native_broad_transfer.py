"""Matched native Q4_K_M cross-domain and retention transfer, no deployment.

Uses the exact verified rationale adapter and previous FP32 prompt identities.
Different engines and dtypes mean cross-engine comparisons are descriptive.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import time
import urllib.request
from evaluate_qwen_rationale_gguf import (verified_export,set_adapter,check_adapters,
    completion_payload,score_reply,MODEL,REVISION,BASE_HASHES,SEED,EXPORT_GGUF_SHA)
from train_qwen_neural_pilot import file_digest
from qwen_weighted_budget import pinned_json
import qwen_cross_domain_transfer as cross
import qwen_full_answer_retention as know
from qwen_rationale_retention import score as retention_score
import run_qwen_profile_comparison as native

CROSS_SHA="dffd7bbae991421347d6d2cd99c79c329f78c8a9bec8b5317cef33497f50b4dc"
KNOW_SHA="d5c06cf0f84152d792084ad25aece5b471fc8c937f5fcdbfd58bb31e0c813cb5"

def prompt_hash(prefix):
    return hashlib.sha256(json.dumps(prefix,separators=(",",":")).encode()).hexdigest()

def retention_reply(reply,case):
    if not isinstance(reply,dict) or not isinstance(reply.get("content"),str):
        raise ValueError("Invalid retention completion")
    settings=reply.get("generation_settings",{})
    for k,v in (("temperature",0.),("top_k",1),("top_p",1.),("min_p",0.),("n_predict",96)):
        if type(settings.get(k)) not in (int,float) or not math.isclose(settings[k],v,rel_tol=1e-6,abs_tol=1e-8):
            raise ValueError("Invalid retention sampling")
    stop,cut,n=reply.get("stop_type"),reply.get("truncated"),reply.get("tokens_predicted")
    if stop not in ("eos","word","limit") or type(cut) is not bool or type(n) is not int or not 0<=n<=104:
        raise ValueError("Invalid completion boundary")
    complete=stop=="eos" and not cut
    raw=reply["content"]
    strict,content=retention_score(raw,case,complete)
    return dict(complete=complete,correct=strict,content_correct=content,tokens=n,
        stop_type=stop,truncated=cut,visible_output=raw[:4000],
        output_sha256=hashlib.sha256(raw.encode()).hexdigest())

def verify_identities(rows,expected):
    if len(rows)!=len(expected) or not rows:
        raise ValueError("Wrong evaluation cardinality")
    keys=lambda r:(r["ident"],r.get("form"),r["domain"],r["expected"],r["prompt_sha256"])
    if [keys(r) for r in rows]!=[keys(r) for r in expected]:
        raise ValueError("Evaluation identities changed")
    if len({(r["ident"],r.get("form")) for r in rows})!=len(rows):
        raise ValueError("Duplicate evaluation identity")

def retention_summary(rows):
    if len(rows)!=32 or len({r["ident"] for r in rows})!=32:
        raise ValueError("Incomplete retention suite")
    if any(any(type(r[k]) is not bool for k in ("complete","correct","content_correct")) or
            r["correct"] and not r["content_correct"] or r["content_correct"] and not r["complete"] for r in rows):
        raise ValueError("Inconsistent retention scoring")
    def agg(rs):
        return dict(attempted=len(rs),complete=sum(r["complete"] for r in rs),
            strict=sum(r["correct"] for r in rs),content=sum(r["content_correct"] for r in rs),
            tokens=sum(r["tokens"] for r in rs))
    return {"all":agg(rows),**{d:agg([r for r in rows if r["domain"]==d]) for d in sorted({r["domain"] for r in rows})}}

def retention_pairs(a,b):
    verify_identities(a,b)
    retention_summary(a);retention_summary(b)
    def count(field):
        return dict(gained=sum(not x[field] and y[field] for x,y in zip(a,b)),
            lost=sum(x[field] and not y[field] for x,y in zip(a,b)),
            preserved=sum(x[field] and y[field] for x,y in zip(a,b)))
    return {"strict":count("correct"),"content":count("content_correct")}

def stable(rows):
    return [{k:v for k,v in r.items() if k!="elapsed_ms"} for r in rows]

def run(out,export,binary,cross_archive,knowledge_archive):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    out.mkdir(parents=True,exist_ok=False)
    if not native.check_model(native.MODEL_PATH):raise RuntimeError("Wrong quantized base")
    gguf,evidence=verified_export(export)
    old_cross=pinned_json(cross_archive/"report.json",CROSS_SHA)
    old_knowledge=pinned_json(knowledge_archive/"report.json",KNOW_SHA)
    for old in (old_cross,old_knowledge):
        if (old["model"],old["revision"],old["base_weight_sha256"])!=(MODEL,REVISION,BASE_HASHES) or not old["frozen_baseline_reproduced"]:
            raise RuntimeError("Wrong FP32 archive identity")
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model"]))
    if local.name!=REVISION:raise RuntimeError("Wrong tokenizer revision")
    tok=AutoTokenizer.from_pretrained(local,trust_remote_code=False,local_files_only=True)
    if tok.eos_token_id!=151645:raise RuntimeError("Wrong EOS")
    probes=cross.suite();cases=know.cases()
    if cross.digest(probes)!=old_cross["suite_sha256"] or know.suite_digest(cases)!=old_knowledge["suite_sha256"]:
        raise RuntimeError("Original suite changed")
    cp=[cross.prompt(tok,p) for p in probes];kp=[know.prefix(tok,c) for c in cases]
    cross_ids=[dict(ident=p.ident,form=p.form,domain=p.domain,expected=p.answer,prompt_sha256=prompt_hash(x)) for p,x in zip(probes,cp)]
    knowledge_ids=[dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),prompt_sha256=prompt_hash(x)) for c,x in zip(cases,kp)]
    for r in (old_cross["baseline"]["long"],old_cross["adapters"]["rationale"]["long"]):verify_identities(cross_ids,r)
    for r in (old_knowledge["baseline"],old_knowledge["adapters"]["rationale"]["rows"]):verify_identities(knowledge_ids,r)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path,payload=None,timeout=180):
        if path not in ("/health","/lora-adapters","/completion"):raise ValueError("Unsupported endpoint")
        data=None if payload is None else json.dumps(payload).encode()
        req=urllib.request.Request(f"http://127.0.0.1:{native.PORT}"+path,data=data,headers={"Content-Type":"application/json"})
        with opener.open(req,timeout=timeout) as response:raw=response.read(1_000_001)
        if len(raw)>1_000_000:raise RuntimeError("Oversized response")
        return json.loads(raw)
    command=[str(binary.resolve()),"-m",str(native.MODEL_PATH.resolve()),"--host","127.0.0.1",
        "--port",str(native.PORT),"--ctx-size","4096","--parallel","1","--threads","4",
        "--batch-size","256","--ubatch-size","256","--n-gpu-layers","0","--no-context-shift",
        "--lora-scaled",str(gguf.resolve())+":0","--lora-init-without-apply"]
    with (out/"native.log").open("w+") as log:
        proc=subprocess.Popen(command,stdout=log,stderr=log)
        try:
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                if proc.poll() is not None:raise RuntimeError("Native server exited")
                try:
                    if request("/health",timeout=3).get("status")=="ok":break
                except (OSError,ValueError):pass
                time.sleep(1)
            else:raise RuntimeError("Native startup timeout")
            def evaluate(scale):
                set_adapter(request,gguf,scale)
                rr=[];kk=[]
                for i,(p,pr,identity) in enumerate(zip(probes,cp,cross_ids)):
                    start=time.monotonic()
                    reply=request("/completion",completion_payload(pr,SEED+i,scale))
                    rr.append(dict(identity,elapsed_ms=round((time.monotonic()-start)*1000),**score_reply(reply,p.answer)))
                    print(f"scale={scale} cross={len(rr)}/32",flush=True)
                for i,(case,pr,identity) in enumerate(zip(cases,kp,knowledge_ids)):
                    payload=completion_payload(pr,SEED+32+i,scale)
                    payload["n_predict"]=96
                    start=time.monotonic()
                    reply=request("/completion",payload)
                    kk.append(dict(identity,elapsed_ms=round((time.monotonic()-start)*1000),**retention_reply(reply,case)))
                    print(f"scale={scale} knowledge={len(kk)}/32",flush=True)
                check_adapters(request("/lora-adapters"),gguf,scale)
                return dict(cross=rr,knowledge=kk,cross_summary=cross.summarize(rr,probes),knowledge_summary=retention_summary(kk))
            baseline=evaluate(0.)
            candidate=evaluate(1.)
            repeat=evaluate(0.)
            for kind in ("cross","knowledge"):
                if stable(baseline[kind])!=stable(repeat[kind]):raise RuntimeError("Frozen native baseline changed: "+kind)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    if not native.check_model(native.MODEL_PATH) or file_digest(gguf)!=EXPORT_GGUF_SHA:
        raise RuntimeError("Model or adapter changed")
    report=dict(status="COMPLETE_NATIVE_BROAD_NEURAL_TRANSFER",export=evidence,caps={"cross":256,"knowledge":96},
        baseline=baseline,candidate=candidate,paired_cross=cross.paired(baseline["cross"],candidate["cross"]),
        paired_knowledge=retention_pairs(baseline["knowledge"],candidate["knowledge"]),
        fp32_descriptive_cross=cross.paired(old_cross["adapters"]["rationale"]["long"],candidate["cross"]),
        fp32_descriptive_knowledge=retention_pairs(old_knowledge["adapters"]["rationale"]["rows"],candidate["knowledge"]),
        frozen_native_baseline_reproduced=True,official_ai_rating=None,production_approved=False,
        scope="64 reused public prompts: 16 underlying cross-domain questions with two forms each and 32 retention questions. Actual Q4_K_M CPU native 0/1/0 comparison; FP32 reference comparisons differ in runtime and representation; native content omits some special tokens. No reference NLL, Android validation or independent rating.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("output","export","binary","cross_archive","knowledge_archive"):p.add_argument(name,type=Path)
    a=p.parse_args()
    run(a.output,a.export,a.binary,a.cross_archive,a.knowledge_archive)
