"""Native transfer of exact clean/noisy history neural adaptations; public diagnostic."""
import argparse,json,subprocess,time,urllib.request
from pathlib import Path
import qwen_native_candidate_export as exports
import qwen_live_context as live
import qwen_dialogue_termination as policy
import qwen_history_susceptibility as history
from run_acie_private_model_only import response
PINS={
    "with_margin":("terminal/trained/with_margin","7809c7f80fc51c899b05dc66c4447907c6a756fdb45c00a4ebac6012ad5df9ed","afcafc7fb86c4e3aaaff56e186b0961a55565783774b3065a5c3e55250671283",tuple(range(20,28))),
    "clean_history":("noisy/trained/clean_history","fcbb533fbb8da04302eabefbf8a52fcacc53bb503ad8da1e555b6b668fa791b6","e22ac44d9e5b097cc66d6ebf34e859a003f9e5479b3fbe36ecf996b90752a7eb",tuple(range(20,28))),
    "noisy_history":("noisy/trained/noisy_history","649b1599f798421f7f1c31f315a694a8accc5fefd3d85f15a79861b9fed67bf1","4ac18e4c1881d16cb72a0a5a8878335cfb0f2bda88c4a5c4650ffaa18c69a005",tuple(range(20,28))),
}
TRAINING_SHA="4ad8feaba25a31d986eddc1c095604722b57152412159c6380b9fb8756ff06b9"
ARMS=("base","with_margin","clean_history","noisy_history","repeat_base")
def verify_training(doc):
    if doc.get("status")!="TRAINED_UNEVALUATED" or set(doc.get("training",{}))!={"clean_history","noisy_history"}:
        raise ValueError("Wrong training manifest")
    for name,r in doc["training"].items():
        if (r.get("steps")!=48 or r.get("original_factors_preserved") is not True
            or r.get("trainable_parameters")!=229376 or r.get("total_adapter_parameters")!=458752
            or r.get("supervised_tokens")!=1591
            or (r.get("adapter_file_sha256"),r.get("final_parameter_sha256"))!=PINS[name][1:3]
            or r.get("identity",{}).get("source_parameter_sha256")!=PINS["with_margin"][2]):
            raise ValueError("Training identity mismatch")
    return doc["training"]

def check_frozen(source, candidate):
    from safetensors.numpy import load_file
    a,b=load_file(str(source)),load_file(str(candidate))
    import numpy as np
    if set(a)!=set(b) or len(a)!=32:
        raise ValueError("Unexpected factor set")
    old=[k for k in a if any(f"layers.{i}." in k for i in range(24,28))]
    new=[k for k in a if any(f"layers.{i}." in k for i in range(20,24))]
    if len(old)!=16 or len(new)!=16 or any(a[k].tobytes()!=b[k].tobytes() for k in old):
        raise ValueError("Frozen factor changed")
    changed=sum(a[k].tobytes()!=b[k].tobytes() for k in new)
    if not changed or any(not np.isfinite(v).all() for v in b.values()):
        raise ValueError("No finite learned update")
    return dict(frozen_tensors=len(old),changed_tensors=changed)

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
    training=verify_training(pinned_json(root/"noisy"/"training.json",TRAINING_SHA))
    paths={};evidence={}
    for name,pin in PINS.items():
        if name=="with_margin" and (old["adapters"][name]["training"]["adapter_file_sha256"],old["adapters"][name]["training"]["final_parameter_sha256"])!=pin[1:3]:
            raise RuntimeError("Wrong learned source identity")
        paths[name],evidence[name]=exports.convert(name,root,out,local,upstream,original,pins=PINS,preserve_original=True)
        if name!="with_margin":
            evidence[name].update(check_frozen(root/PINS["with_margin"][0]/"adapter_model.safetensors",root/pin[0]/"adapter_model.safetensors"))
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
        scale=0. if name in ("base","repeat_base") else 1.
        gguf=paths["with_margin" if scale==0. else name]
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
                set_adapter(request,gguf,scale)
                for kind,identities,prefixes,examples,seeds,cap in (
                    ("semantic",ci,cp,probes,range(32),256),("math",mi,mp,[e for _,e in chosen],[i for i,_ in chosen],256),
                    ("knowledge",ki,kp,cases,range(32,64),96)):
                    rows=[]
                    for identity,pr,example,seed in zip(identities,prefixes,examples,seeds,strict=True):
                        payload=completion_payload(pr,SEED+seed,scale);payload["n_predict"]=cap
                        start=time.monotonic();reply=request("/completion",payload)
                        score=retention_reply(reply,example) if kind=="knowledge" else score_reply(reply,example.answer)
                        rows.append(dict(identity,elapsed_ms=round((time.monotonic()-start)*1000),**score))
                        print(f"{name} {kind}: {len(rows)}/{len(identities)}",flush=True)
                    results[kind]=rows
                results["live"]=[]
                for i,case in enumerate(live_cases):
                    rows=policy.trial(request,tokenize,case.users,"clear",scale,SEED+4*i)
                    results["live"].append(live.score(rows,case))
                    print(f"{name} live: {i+1}/16",flush=True)
                for arm in ("correct_history","wrong_history"):
                    rows=[]
                    for i,case in enumerate(history.suite()):
                        prefix=tokenize(history.messages(case,arm))
                        if not prefix or len(prefix)+history.CAP>4096:raise ValueError("History context")
                        payload=completion_payload(prefix,history.SEED+i,scale)
                        payload["n_predict"]=history.CAP
                        started=time.monotonic()
                        r=response(request("/completion",payload),dict(max_new_tokens=history.CAP,temperature=0.,top_k=1,top_p=1.,min_p=0.))
                        complete=r["stop"]=="eos" and not r["truncated"] and bool(r["text"].strip())
                        rows.append(dict(ident=case.ident,domain=case.domain,expected=case.expected,
                            prompt_sha256=prompt_hash(prefix),input_tokens=len(prefix),complete=complete,
                            correct=history.grade(r["text"],case.expected,complete),
                            elapsed_ms=round((time.monotonic()-started)*1000),**r))
                    results[arm]=rows
                    (out/(name+"."+arm+".partial.json")).write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
                check_adapters(request("/lora-adapters"),gguf,scale)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        (out/(name+".partial.json")).write_text(json.dumps(results,indent=2,allow_nan=False)+"\n")
        return results
    source=evaluate("base")
    candidates={name:evaluate(name) for name in ARMS[1:4]}
    repeat=evaluate("repeat_base")
    if any(stable(source[k])!=stable(repeat[k]) for k in ("semantic","math","knowledge","correct_history","wrong_history")) or policy.stable_dialogues(source["live"])!=policy.stable_dialogues(repeat["live"]):
        raise RuntimeError("Repeated native base changed")
    if not native.check_model(native.MODEL_PATH) or any(file_digest(paths[n])!=evidence[n]["gguf_sha256"] for n in paths):
        raise RuntimeError("Model or adapter changed")
    def summary(rows):
        return dict(semantic=cross.summarize(rows["semantic"],probes),math=math_summary(rows["math"]),
            knowledge=retention_summary(rows["knowledge"]),live=live.summary(rows["live"]),
            history=history.compare(rows["correct_history"],rows["wrong_history"],history.suite()),
            costs={k:dict(tokens=sum(r["tokens"] for r in rr),elapsed_ms=sum(r["elapsed_ms"] for r in rr)) for k,rr in rows.items() if k!="live"})
    def comparison(before,rows):
        sem=cross.paired(before["semantic"],rows["semantic"])
        math=compare_math(before["math"],rows["math"])
        knowledge=retention_pairs(before["knowledge"],rows["knowledge"])
        dialogue=live.paired(before["live"],rows["live"])
        correct=compare_history(before["correct_history"],rows["correct_history"])
        wrong=compare_history(before["wrong_history"],rows["wrong_history"])
        return dict(semantic=sem,math=math,knowledge=knowledge,live=dialogue,correct_history=correct,wrong_history=wrong,
            development_pass=(wrong["gains"]>0 and dialogue["gains"]>0
                and sem["prompt_losses"]==sem["robust_losses"]==math["lost"]==knowledge["strict"]["lost"]==knowledge["content"]["lost"]==0
                and dialogue["losses"]==correct["losses"]==wrong["losses"]==0
                and live.summary(rows["live"])["complete"]>=live.summary(before["live"])["complete"]
                and all(sum(r["complete"] for r in rows[k])>=sum(r["complete"] for r in before[k]) for k in ("semantic","math","knowledge","correct_history","wrong_history"))))
    report=dict(status="COMPLETE_NATIVE_NOISY_HISTORY_TRANSFER",exports=evidence,training=training,
        summaries={n:summary(v) for n,v in dict(base=source,**candidates).items()},
        comparisons_to_base={n:comparison(source,v) for n,v in candidates.items()},
        comparisons_to_margin={n:comparison(candidates["with_margin"],candidates[n]) for n in ("clean_history","noisy_history")},
        noisy_vs_clean=comparison(candidates["clean_history"],candidates["noisy_history"]),
        base=source,candidates=candidates,base_reproduced=True,official_ai_rating=None,production_approved=False,
        scope="Exact learned clean/noisy weights on Q4_K_M vs base and learned parent. 84 retention,64 clear-system live turns and48 controlled history cases per arm; 980 planned total. Same-run exact repeated base; public development, no promotion or independent score.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

def compare_history(a,b):
    keys=lambda rows:[(r["ident"],r["domain"],r["expected"],r["prompt_sha256"]) for r in rows]
    if len(a)!=24 or keys(a)!=keys(b) or len({r["ident"] for r in a})!=24:
        raise ValueError("Unmatched controlled histories")
    return dict(gains=sum(not x["correct"] and y["correct"] for x,y in zip(a,b,strict=True)),
        losses=sum(x["correct"] and not y["correct"] for x,y in zip(a,b,strict=True)))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","root","original_export","upstream","binary","archive"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.root,a.original_export,a.upstream,a.binary,a.archive)
