"""One fixed half-strength residual against native base and full strength."""
import argparse,json,subprocess,time,urllib.request
from pathlib import Path
import qwen_residual_strength as strength
import qwen_live_context as live
import qwen_dialogue_termination as policy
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
RESIDUAL_REPORT="2c7bf597ae3cfde5de34b0595c2b866f4669b15f0c6a9fce6b210c41372cb9fc"
LIVE_REPORT="8204116b1265d89db02efaf01b81bbf533ffa5a6da0ccd63434d2018a01c50f3"
RESIDUAL_GGUF="d56d09c1e2ebc51ef3e108dcb42f0c3ecd69360d821bf8b07f928d0e32ba51d8"

def compare_math(a,b):
    verify_identities(a,b)
    return dict(gained=sum(not x["correct"] and y["correct"] for x,y in zip(a,b)),
        lost=sum(x["correct"] and not y["correct"] for x,y in zip(a,b)),
        preserved=sum(x["correct"] and y["correct"] for x,y in zip(a,b)))

def run(out,root,binary,live_archive):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    out.mkdir(parents=True,exist_ok=False)
    if not native.check_model(native.MODEL_PATH):raise RuntimeError("Wrong native base")
    old=pinned_json(root/"report.json",RESIDUAL_REPORT)
    old_live=pinned_json(live_archive/"report.json",LIVE_REPORT)
    gguf=root/"residual.f32.gguf"
    evidence=old["exports"]["residual"]
    if not old["original_reproduced"] or not old_live["same_run_adapted_reproduced"] or evidence["gguf_sha256"]!=RESIDUAL_GGUF or file_digest(gguf)!=RESIDUAL_GGUF or not evidence["bitwise_equal"]:
        raise RuntimeError("Wrong recovered native weights")
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model"]))
    if local.name!=REVISION:raise RuntimeError("Wrong tokenizer revision")
    tok=AutoTokenizer.from_pretrained(local,trust_remote_code=False,local_files_only=True)
    if tok.eos_token_id!=151645:raise RuntimeError("Wrong EOS")
    def tokenize(messages):
        return tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
    tasks=data.suite(False)
    live_cases=live.suite()
    if old_live["suite_sha256"]!=live.digest(live_cases):raise RuntimeError("Live suite changed")
    probes=tuple(p for t in tasks for p in t.probes());cases=know.cases()
    chosen=[(i,e) for i,e in enumerate(curriculum(False,8)+controls()) if e.domain in ("quantity","abstraction","control")]
    cp=[cross.prompt(tok,p) for p in probes];kp=[know.prefix(tok,c) for c in cases]
    mp=[encode(tok,e,False)[2] for _,e in chosen]
    ci=[dict(ident=p.ident,form=p.form,domain=p.domain,expected=p.answer,prompt_sha256=prompt_hash(pr)) for p,pr in zip(probes,cp)]
    ki=[dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),prompt_sha256=prompt_hash(pr)) for c,pr in zip(cases,kp)]
    mi=[dict(ident=str(i),domain=e.domain,expected=e.answer,prompt_sha256=prompt_hash(pr)) for (i,e),pr in zip(chosen,mp)]
    for rows,archived in ((ci,old["candidates"]["residual"]["semantic"]),(ki,old["candidates"]["residual"]["knowledge"]),(mi,old["candidates"]["residual"]["math"])):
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
        scale=strength.SCALES[name]
        scaled=strength.scaled_request(request,scale)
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
                strength.select(request,gguf,scale)
                for kind,identities,prefixes,examples,seeds,cap in (
                    ("semantic",ci,cp,probes,range(32),256),("math",mi,mp,[e for _,e in chosen],[i for i,_ in chosen],256),
                    ("knowledge",ki,kp,cases,range(32,64),96)):
                    rows=[]
                    for identity,pr,example,seed in zip(identities,prefixes,examples,seeds,strict=True):
                        payload=completion_payload(pr,SEED+seed,1.);payload["n_predict"]=cap
                        start=time.monotonic();reply=scaled("/completion",payload)
                        score=retention_reply(reply,example) if kind=="knowledge" else score_reply(reply,example.answer)
                        rows.append(dict(identity,elapsed_ms=round((time.monotonic()-start)*1000),**score))
                        print(f"{name} {kind}: {len(rows)}/{len(identities)}",flush=True)
                    results[kind]=rows
                results["live"]=[]
                for i,case in enumerate(live_cases):
                    rows=policy.trial(scaled,tokenize,case.users,"clear",1.,SEED+4*i)
                    results["live"].append(live.score(rows,case))
                    print(f"{name} live: {i+1}/16",flush=True)
                check_adapters(request("/lora-adapters"),gguf,scale)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        (out/(name+".partial.json")).write_text(json.dumps(results,indent=2,allow_nan=False)+"\n")
        return results
    source=evaluate("base")
    candidates={name:evaluate(name) for name in ("half","full")}
    repeat=evaluate("repeat_base")
    if any(stable(source[k])!=stable(repeat[k]) for k in ("semantic","math","knowledge")) or strength.stable_live(source["live"])!=strength.stable_live(repeat["live"]):raise RuntimeError("Native base replay changed")
    if not native.check_model(native.MODEL_PATH) or file_digest(gguf)!=RESIDUAL_GGUF:
        raise RuntimeError("Model or adapter changed")
    def summary(rows):
        return dict(semantic=cross.summarize(rows["semantic"],probes),math=math_summary(rows["math"]),
            knowledge=retention_summary(rows["knowledge"]),live=live.summary(rows["live"]),
            costs={k:dict(tokens=sum(r["tokens"] for r in rr),elapsed_ms=sum(r["elapsed_ms"] for r in rr)) for k,rr in rows.items() if k!="live"})
    def comparison(before,rows):
        sem=cross.paired(before["semantic"],rows["semantic"])
        math=compare_math(before["math"],rows["math"])
        knowledge=retention_pairs(before["knowledge"],rows["knowledge"])
        dialogue=live.paired(before["live"],rows["live"])
        return dict(semantic=sem,math=math,knowledge=knowledge,live=dialogue,
            development_pass=(sem["prompt_gains"]>0 and sem["robust_gains"]>0 and
                sem["prompt_losses"]==sem["robust_losses"]==math["lost"]==knowledge["strict"]["lost"]==knowledge["content"]["lost"]==0
                and dialogue["losses"]==0 and live.summary(rows["live"])["complete"]>=live.summary(before["live"])["complete"]
                and all(sum(r["complete"] for r in rows[k])>=sum(r["complete"] for r in before[k]) for k in ("semantic","math","knowledge"))))
    report=dict(status="COMPLETE_NATIVE_RESIDUAL_STRENGTH",export=evidence,
        summaries={n:summary(v) for n,v in dict(base=source,**candidates).items()},
        comparisons={n:comparison(source,v) for n,v in candidates.items()},
        half_vs_full=comparison(candidates["full"],candidates["half"]),
        archived_full_reproduced={k:stable(candidates["full"][k])==stable(old["candidates"]["residual"][k]) for k in ("semantic","math","knowledge")},
        archived_live_reproduced={k:policy.compare_replays(old_live["routes"][route],rows["live"]) for k,route,rows in (("base","base_clear",source),("full","residual_clear",candidates["full"]))},
        base=source,candidates=candidates,base_reproduced=True,official_ai_rating=None,production_approved=False,
        scope="One fixed 0.5 residual scale vs base0 and full1 on identical native Q4_K_M. 84 prior tasks and64 clear-system live turns per arm, exact same-run repeat base, archive replay diagnostic only. No scale sweep, new weight training, score relaxation, independent rating or production promotion.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","root","binary","live_archive"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.root,a.binary,a.live_archive)
