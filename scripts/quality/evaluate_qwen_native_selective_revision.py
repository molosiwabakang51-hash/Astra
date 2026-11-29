"""Actual Q4_K_M direct vs bounded intrinsic revision; public development only."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
import urllib.request
from evaluate_qwen_rationale_gguf import (verified_export,set_adapter,check_adapters,
    MODEL,REVISION,SEED,EXPORT_GGUF_SHA,visible)
from evaluate_qwen_native_broad_transfer import (prompt_hash,verify_identities,
    retention_summary,retention_pairs)
from train_qwen_neural_pilot import file_digest
from qwen_weighted_budget import pinned_json
from qwen_rationale_curriculum import grade
from qwen_rationale_retention import score as retention_score
import qwen_cross_domain_transfer as cross
import qwen_full_answer_retention as know
import qwen_selective_revision as policy
import run_qwen_profile_comparison as native

ARCHIVE_SHA="6b2aeb146a1c094432dae7dd64652eefa8fa33c5ec49bbb15e1f05c6f3ec2916"

def grade_cross(row,expected):
    text=visible(row["text"])
    done=policy.complete(row)
    ok,terminal=grade(text,expected)
    return dict(complete=done,correct=done and ok,terminal_format=done and terminal,
        tokens=row["tokens"],stop_type=row["stop"],truncated=row["truncated"],visible_output=text[:4000],
        output_sha256=hashlib.sha256(text.encode()).hexdigest())

def grade_knowledge(row,case):
    text=row["text"];done=policy.complete(row)
    strict,content=retention_score(text,case,done)
    return dict(complete=done,correct=strict,content_correct=content,tokens=row["tokens"],
        stop_type=row["stop"],truncated=row["truncated"],visible_output=text[:4000],
        output_sha256=hashlib.sha256(text.encode()).hexdigest())

def archive_matches(a,b):
    verify_identities(a,b)
    fields=("complete","correct","tokens","stop_type","truncated","output_sha256")
    return all(all(x[k]==y[k] for k in fields) and x.get("content_correct")==y.get("content_correct") for x,y in zip(a,b))

def costs(rows):
    return dict(generated_tokens=sum(r["total_generated_tokens"] for r in rows),
        elapsed_ms=sum(r["total_elapsed_ms"] for r in rows),generation_calls=sum(r["generation_calls"] for r in rows))

def run(out,export,binary,archive):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    out.mkdir(parents=True,exist_ok=False)
    if not native.check_model(native.MODEL_PATH):raise RuntimeError("Wrong base model")
    gguf,evidence=verified_export(export)
    old=pinned_json(archive/"report.json",ARCHIVE_SHA)
    if not old["frozen_native_baseline_reproduced"] or old["caps"]!={"cross":256,"knowledge":96} or old["export"]!=evidence:
        raise RuntimeError("Wrong source archive")
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model"]))
    if local.name!=REVISION:raise RuntimeError("Wrong tokenizer revision")
    tok=AutoTokenizer.from_pretrained(local,trust_remote_code=False,local_files_only=True)
    if tok.eos_token_id!=151645:raise RuntimeError("Wrong EOS")
    def tokenize(messages):
        ids=tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
        if not isinstance(ids,list) or not ids or len(ids)>2048:raise ValueError("Invalid revision prompt")
        return ids
    probes=cross.suite();cases=know.cases()
    cp=[cross.prompt(tok,p) for p in probes];kp=[know.prefix(tok,c) for c in cases]
    cm=[[{"role":"system","content":cross.SYSTEM}]+[{"role":r,"content":t} for r,t in p.turns] for p in probes]
    km=[[{"role":"system","content":know.SYSTEM},{"role":"user","content":c.question}] for c in cases]
    if [tokenize(m) for m in cm]!=cp or [tokenize(m) for m in km]!=kp:raise RuntimeError("Original prompt rendering differs")
    ci=[dict(ident=p.ident,form=p.form,domain=p.domain,expected=p.answer,prompt_sha256=prompt_hash(pr)) for p,pr in zip(probes,cp)]
    ki=[dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),prompt_sha256=prompt_hash(pr)) for c,pr in zip(cases,kp)]
    verify_identities(ci,old["candidate"]["cross"]);verify_identities(ki,old["candidate"]["knowledge"])
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path,payload=None,timeout=180):
        if path not in ("/health","/completion","/lora-adapters"):raise ValueError("Unexpected endpoint")
        body=None if payload is None else json.dumps(payload).encode()
        req=urllib.request.Request(f"http://127.0.0.1:{native.PORT}"+path,data=body,headers={"Content-Type":"application/json"})
        with opener.open(req,timeout=timeout) as response:raw=response.read(1000001)
        if len(raw)>1000000:raise ValueError("Oversized response")
        return json.loads(raw)
    command=[str(binary.resolve()),"-m",str(native.MODEL_PATH.resolve()),"--host","127.0.0.1","--port",str(native.PORT),
        "--ctx-size","4096","--parallel","1","--threads","4","--batch-size","256","--ubatch-size","256",
        "--n-gpu-layers","0","--no-context-shift","--lora-scaled",str(gguf.resolve())+":0","--lora-init-without-apply"]
    direct={"cross":[],"knowledge":[]};draft={"cross":[],"knowledge":[]};adaptive={"cross":[],"knowledge":[]}
    traces=[]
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
            set_adapter(request,gguf,1.)
            for kind,identities,prefixes,messages,examples,cap,offset in (
                ("cross",ci,cp,cm,probes,256,0),("knowledge",ki,kp,km,cases,96,32)):
                for i,(identity,prefix,msg,example) in enumerate(zip(identities,prefixes,messages,examples,strict=True)):
                    # Neither expected answer nor case metadata enters the controller.
                    initial=policy.generate(request,prefix,cap,SEED+offset+i)
                    trial=policy.execute(request,tokenize,msg,prefix,cap,SEED+offset+i)
                    scorer=(lambda row:grade_cross(row,example.answer)) if kind=="cross" else (lambda row:grade_knowledge(row,example))
                    direct[kind].append(dict(identity,**scorer(initial),total_generated_tokens=initial["tokens"],
                        total_elapsed_ms=initial["elapsed_ms"],generation_calls=1))
                    draft[kind].append(dict(identity,**scorer(trial["draft"])))
                    adaptive[kind].append(dict(identity,**scorer(trial["chosen"]),total_generated_tokens=trial["total_generated_tokens"],
                        total_elapsed_ms=trial["total_elapsed_ms"],generation_calls=trial["generation_calls"],
                        trigger=trial["trigger"],selected=trial["selected"]))
                    traces.append(dict(kind=kind,ident=identity["ident"],form=identity.get("form"),trial=trial))
                    print(f"{kind}: {i+1}/{len(identities)}",flush=True)
            check_adapters(request("/lora-adapters"),gguf,1.)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    if not native.check_model(native.MODEL_PATH) or file_digest(gguf)!=EXPORT_GGUF_SHA:raise RuntimeError("Model identity changed")
    reproduced=all(archive_matches(direct[k],old["candidate"][k]) for k in ("cross","knowledge"))
    comparisons={"cross":cross.paired(direct["cross"],adaptive["cross"]),
        "knowledge":retention_pairs(direct["knowledge"],adaptive["knowledge"]),
        "cross_vs_draft":cross.paired(draft["cross"],adaptive["cross"]),
        "knowledge_vs_draft":retention_pairs(draft["knowledge"],adaptive["knowledge"])}
    report=dict(status="COMPLETE_NATIVE_SELECTIVE_REVISION",export=evidence,archived_direct_exact=reproduced,
        summaries={name:{"cross":cross.summarize(rows["cross"],probes),"knowledge":retention_summary(rows["knowledge"])}
            for name,rows in (("direct",direct),("draft",draft),("adaptive",adaptive))},
        costs={name:{k:costs(v) for k,v in rows.items()} for name,rows in (("direct",direct),("adaptive",adaptive))},
        comparisons=comparisons,direct=direct,draft=draft,adaptive=adaptive,traces=traces,
        policy=dict(cross_budget=256,knowledge_budget=96,draft_fraction=.25,revision_fraction=.75,trigger_length_fraction=.5),
        official_ai_rating=None,production_approved=False,
        scope="64 reused public development prompts; fixed native adapted Q4_K_M; no external assistance or oracle selection. Equal maximum decoded-token allowance, extra prompt processing for revisions measured in elapsed time. Intrinsic self-revision is not independent verification. Cross-domain earlier assistant turns are prefilled diagnostic fixtures, not live multi-turn generation. No Android or independent rating.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","export","binary","archive"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.export,a.binary,a.archive)
