"""Exact learned terminal adaptation transfer on Q4_K_M and live dialogue."""
import argparse,json,subprocess,time,urllib.request
from pathlib import Path
import qwen_native_candidate_export as exports
import qwen_live_context as live
TERMINAL_PINS={
    "residual":exports.PINS["residual"],
    "sft_only":("terminal/trained/sft_only","946a9dc035f2f2a70f78fa7ab51935ca0238af528e5769a8a514e29e38a0b385","da7b4bde9ffcb76e1602716bb007f24bfed210a439f70049ac64463c259b7be1",tuple(range(20,28))),
    "with_margin":("terminal/trained/with_margin","7809c7f80fc51c899b05dc66c4447907c6a756fdb45c00a4ebac6012ad5df9ed","afcafc7fb86c4e3aaaff56e186b0961a55565783774b3065a5c3e55250671283",tuple(range(20,28))),
}
TERMINAL_REPORT="7db2fe89c3bd93bad702c228411957b30ffc1856e7dd76bef81d928b7f883d0b"
from evaluate_qwen_rationale_gguf import (verified_export,verify_conversion_base,set_adapter,check_adapters,
    completion_payload,score_reply,MODEL,REVISION,BASE_HASHES,SEED)
from evaluate_qwen_native_broad_transfer import prompt_hash,verify_identities,retention_reply,retention_summary,retention_pairs,stable
from train_qwen_neural_pilot import file_digest
from train_qwen_rationale_transfer import summarize as math_summary
from qwen_rationale_curriculum import curriculum,controls,encode
from qwen_weighted_budget import pinned_json
import qwen_paraphrase_supervision as data
import qwen_cross_domain_transfer as cross
import qwen_full_answer_retention as know
import run_qwen_profile_comparison as native
RESIDUAL_REPORT="8d84052e31e619da803b32fafbb99dd845bc8c733d8a1350a13bba44e20bc496"

def compare_math(a,b):
    verify_identities(a,b)
    return dict(gained=sum(not x["correct"] and y["correct"] for x,y in zip(a,b)),
        lost=sum(x["correct"] and not y["correct"] for x,y in zip(a,b)),
        preserved=sum(x["correct"] and y["correct"] for x,y in zip(a,b)))

def run(out,root,original_export,upstream,binary,archive):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    out.mkdir(parents=True,exist_ok=False)
    if not native.check_model(native.MODEL_PATH):raise RuntimeError("Wrong native base")
    original,original_meta=verified_export(original_export)
    old=pinned_json(archive/"report.json",TERMINAL_REPORT)
    if (old["model"],old["revision"],old["base_weight_sha256"])!=(MODEL,REVISION,BASE_HASHES) or not old["source_reproduced"] or not old["archived_source_reproduced"]:
        raise RuntimeError("Wrong source trial")
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model",*BASE_HASHES]))
    verify_conversion_base(local)
    tok=AutoTokenizer.from_pretrained(local,trust_remote_code=False,local_files_only=True)
    if tok.eos_token_id!=151645:raise RuntimeError("Wrong EOS")
    paths={};evidence={}
    for name,pin in TERMINAL_PINS.items():
        if name!="residual" and (old["adapters"][name]["training"]["adapter_file_sha256"],old["adapters"][name]["training"]["final_parameter_sha256"])!=pin[1:3]:raise RuntimeError("Wrong trained candidate identity")
        paths[name],evidence[name]=exports.convert(name,root,out,local,upstream,original,pins=TERMINAL_PINS,preserve_original=True)
    (out/"exports.json").write_text(json.dumps(evidence,indent=2)+"\n")
    def tokenize(messages):
        return tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
    live_cases=live.suite()
    if old["live_suite_sha256"]!=live.digest(live_cases):raise RuntimeError("Live suite drift")
    tasks=data.suite(False)
    if data.digest(tasks)!=old["development_suite_sha256"]:raise RuntimeError("Semantic suite drift")
    probes=tuple(p for t in tasks for p in t.probes());cases=know.cases()
    chosen=[(i,e) for i,e in enumerate(curriculum(False,8)+controls()) if e.domain in ("quantity","abstraction","control")]
    cp=[cross.prompt(tok,p) for p in probes];kp=[know.prefix(tok,c) for c in cases]
    mp=[encode(tok,e,False)[2] for _,e in chosen]
    ci=[dict(ident=p.ident,form=p.form,domain=p.domain,expected=p.answer,prompt_sha256=prompt_hash(pr)) for p,pr in zip(probes,cp)]
    ki=[dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),prompt_sha256=prompt_hash(pr)) for c,pr in zip(cases,kp)]
    mi=[dict(ident=str(i),domain=e.domain,expected=e.answer,prompt_sha256=prompt_hash(pr)) for (i,e),pr in zip(chosen,mp)]
    for rows,archived in ((ci,old["source"]),(ki,old["source_knowledge"]),(mi,old["source_math"])):
        verify_identities(rows,archived)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path,payload=None,timeout=180):
        if path not in ("/health","/lora-adapters","/completion"):raise ValueError("Unsupported endpoint")
        data=None if payload is None else json.dumps(payload).encode()
        req=urllib.request.Request(f"http://127.0.0.1:{native.PORT}"+path,data=data,headers={"Content-Type":"application/json"})
        with opener.open(req,timeout=timeout) as response:raw=response.read(1_000_001)
        if len(raw)>1_000_000:raise RuntimeError("Oversized response")
        return json.loads(raw)
    def evaluate(name):
        gguf=paths[name]
        command=[str(binary.resolve()),"-m",str(native.MODEL_PATH.resolve()),"--host","127.0.0.1",
            "--port",str(native.PORT),"--ctx-size","4096","--parallel","1","--threads","4",
            "--batch-size","256","--ubatch-size","256","--n-gpu-layers","0","--no-context-shift",
            "--lora-scaled",str(gguf.resolve())+":0","--lora-init-without-apply"]
        results={}
        with (out/(name+".native.log")).open("w+") as log:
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
                for kind,identities,prefixes,examples,seeds,cap in (
                    ("semantic",ci,cp,probes,range(32),256),("math",mi,mp,[e for _,e in chosen],[i for i,_ in chosen],256),
                    ("knowledge",ki,kp,cases,range(32,64),96)):
                    rows=[]
                    for identity,pr,example,seed in zip(identities,prefixes,examples,seeds,strict=True):
                        payload=completion_payload(pr,SEED+seed,1.);payload["n_predict"]=cap
                        start=time.monotonic();reply=request("/completion",payload)
                        score=retention_reply(reply,example) if kind=="knowledge" else score_reply(reply,example.answer)
                        rows.append(dict(identity,elapsed_ms=round((time.monotonic()-start)*1000),**score))
                        print(f"{name} {kind}: {len(rows)}/{len(identities)}",flush=True)
                    results[kind]=rows
                results["live"]=[]
                for i,case in enumerate(live_cases):
                    rows=live.execute(request,tokenize,case.users,"live",1.,SEED+4*i)
                    results["live"].append(live.score(rows,case))
                    print(f"{name} live: {i+1}/16",flush=True)
                check_adapters(request("/lora-adapters"),gguf,1.)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        (out/(name+".partial.json")).write_text(json.dumps(results,indent=2,allow_nan=False)+"\n")
        return results
    source=evaluate("residual")
    candidates={name:evaluate(name) for name in ("sft_only","with_margin")}
    repeat=evaluate("residual")
    stable_live=lambda rows:[dict(r,turns=[{k:v for k,v in t.items() if k!="elapsed_ms"} for t in r["turns"]]) for r in rows]
    if any(stable(source[k])!=stable(repeat[k]) for k in ("semantic","math","knowledge")) or stable_live(source["live"])!=stable_live(repeat["live"]):raise RuntimeError("Repeated native source changed")
    if not native.check_model(native.MODEL_PATH) or any(file_digest(paths[n])!=evidence[n]["gguf_sha256"] for n in paths):
        raise RuntimeError("Model or adapter changed")
    def summary(rows):
        return dict(semantic=cross.summarize(rows["semantic"],probes),math=math_summary(rows["math"]),
            knowledge=retention_summary(rows["knowledge"]),live=live.summary(rows["live"]),
            costs={k:dict(tokens=sum(r["tokens"] for r in rr),elapsed_ms=sum(r["elapsed_ms"] for r in rr)) for k,rr in rows.items() if k!="live"})
    def comparison(rows):
        sem=cross.paired(source["semantic"],rows["semantic"])
        math=compare_math(source["math"],rows["math"])
        knowledge=retention_pairs(source["knowledge"],rows["knowledge"])
        dialogue=live.paired(source["live"],rows["live"])
        return dict(semantic=sem,math=math,knowledge=knowledge,live=dialogue,
            development_pass=(sem["prompt_gains"]>0 and sem["robust_gains"]>0 and
                sem["prompt_losses"]==sem["robust_losses"]==math["lost"]==knowledge["strict"]["lost"]==knowledge["content"]["lost"]==0
                and dialogue["gains"]>0 and dialogue["losses"]==0
                and live.summary(rows["live"])["complete"]>=live.summary(source["live"])["complete"]
                and all(sum(r["complete"] for r in rows[k])>=sum(r["complete"] for r in source[k]) for k in ("semantic","math","knowledge"))))
    report=dict(status="COMPLETE_NATIVE_TERMINAL_TRANSFER",exports=evidence,
        summaries={n:summary(v) for n,v in dict(residual=source,**candidates).items()},
        comparisons={n:comparison(v) for n,v in candidates.items()},
        original=source,candidates=candidates,original_reproduced=True,live_margin_vs_sft=live.paired(candidates["sft_only"]["live"],candidates["with_margin"]["live"]),official_ai_rating=None,production_approved=False,
        scope="Actual learned residual and two terminal-trained adapters on Q4_K_M, bitwise exact conversion, 84 retained development prompts and 64 planned live turns per arm, exact repeated native residual reference. Strict no-loss gate. Host CPU only; public development, no independent rating or promotion.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","root","original_export","upstream","binary","archive"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.root,a.original_export,a.upstream,a.binary,a.archive)
