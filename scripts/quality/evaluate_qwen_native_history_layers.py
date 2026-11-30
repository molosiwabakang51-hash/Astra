"""Pinned native ablation of early learned residual versus original late layers."""
import argparse,hashlib,json,subprocess,time,urllib.request
from pathlib import Path
import qwen_native_candidate_export as exports
import qwen_live_context as live
import qwen_dialogue_termination as policy
import qwen_history_susceptibility as history
from run_acie_private_model_only import response
from evaluate_qwen_rationale_gguf import (set_adapter,check_adapters,completion_payload,score_reply,MODEL,REVISION,SEED)
from evaluate_qwen_native_broad_transfer import prompt_hash,verify_identities,retention_reply,retention_pairs,stable
from train_qwen_neural_pilot import file_digest
from qwen_rationale_curriculum import curriculum,controls,encode
from qwen_weighted_budget import pinned_json
import qwen_paraphrase_supervision as data
import qwen_cross_domain_transfer as cross
import qwen_full_answer_retention as know
import run_qwen_profile_comparison as native

REPORT_SHA="957294950a45d8e257447f85282f92209b4603988e9931f80b9d43bfcbb95825"
ARMS=("base","full","early_only","late_only","repeat_base")
MASK_SHA={"early_only":"21a3868f3446669ae06f2ca6bc55773b2bd3256f32f0b08fb7524df46dac0d43",
          "late_only":"5fd44eaab7efe68ebae8b9abe0715c35c23670da7414cc2b030a3682915d9da6"}

def masked(raw,keep):
    """Preserve exact header and every retained factor; zero only disabled B."""
    if keep not in (tuple(range(20,24)),tuple(range(24,28))):
        raise ValueError("Invalid layer group")
    expected=exports.expected_tensors(tuple(range(20,28)))
    meta,original=exports.parse(raw,expected)
    header=raw[:len(raw)-sum(map(len,original.values()))]
    factors={k:(bytes(len(v)) if int(k.split(".")[1]) not in keep and k.endswith(".lora_b") else v)
             for k,v in original.items()}
    result=header+b"".join(factors.values())
    meta2,actual=exports.parse(result,expected)
    if meta2!=meta or actual!=factors or len(raw)!=len(result):
        raise ValueError("Masked factor validation failed")
    changed=[k for k in original if original[k]!=actual[k]]
    if len(changed)!=8 or any(int(k.split(".")[1]) in keep or not k.endswith(".lora_b") for k in changed):
        raise ValueError("Wrong disabled factors")
    return result,dict(retained_layers=list(keep),changed_factors=changed,
                       sha256=hashlib.sha256(result).hexdigest())

PROJECTION_REPORT_SHA="7efb1440e634148f041a71f62dad4d8a4e36b86fc42348a692aa5299745f70ca"
PROJECTION_SHA={"early_plus_late_q":"4017607241301efbb64a326e0c70765e6f37e94ee969e376d798950f4bca77c6",
                "early_plus_late_v":"e8a6640cd6c9028fd30f5430f938e7146b75ebb262a685be22c36fbf4ea00eba"}
PROJECTION_ARMS=("base","early_only","early_plus_late_q","early_plus_late_v","full","repeat_base")

def projection_mask(raw,keep):
    """Keep early q/v intact and add exactly one late projection group."""
    if keep not in ("attn_q","attn_v"):raise ValueError("Invalid projection")
    expected=exports.expected_tensors(tuple(range(20,28)))
    metadata,original=exports.parse(raw,expected)
    disabled={f"blk.{l}.{p}.weight.lora_b" for l in range(24,28)
              for p in ("attn_q","attn_v") if p!=keep}
    factors={k:bytes(len(v)) if k in disabled else v for k,v in original.items()}
    header=raw[:len(raw)-sum(map(len,original.values()))]
    result=header+b"".join(factors.values())
    meta2,actual=exports.parse(result,expected)
    changed={k for k in original if original[k]!=actual[k]}
    if metadata!=meta2 or actual!=factors or len(result)!=len(raw) or changed!=disabled:
        raise ValueError("Projection mask changed unexpected factors")
    return result,dict(retained_early_layers=list(range(20,24)),retained_late_projection=keep,
                       changed_factors=sorted(changed),sha256=hashlib.sha256(result).hexdigest())

def pair(a,b):
    verify_identities(a,b)
    return dict(gains=sum(not x["correct"] and y["correct"] for x,y in zip(a,b,strict=True)),
                losses=sum(x["correct"] and not y["correct"] for x,y in zip(a,b,strict=True)))

def run(out,archive,binary,projection_archive=None):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    out.mkdir(parents=True,exist_ok=False)
    if not native.check_model(native.MODEL_PATH):raise RuntimeError("Wrong base")
    old=pinned_json(archive/"report.json",REPORT_SHA)
    if old["status"]!="COMPLETE_NATIVE_NOISY_HISTORY_TRANSFER" or not old["base_reproduced"]:
        raise ValueError("Wrong prior experiment")
    full=archive/"clean_history.f32.gguf"
    if not full.is_file() or full.stat().st_size>8*1024*1024 or file_digest(full)!=old["exports"]["clean_history"]["gguf_sha256"]:
        raise ValueError("Wrong learned adapter")
    raw=full.read_bytes()
    paths={"full":full};evidence={"full":dict(sha256=file_digest(full))}
    arms=ARMS if projection_archive is None else PROJECTION_ARMS
    previous=None
    if projection_archive is not None:
        previous=pinned_json(projection_archive/"report.json",PROJECTION_REPORT_SHA)
        if previous["status"]!="COMPLETE_NATIVE_LAYER_ABLATION" or not previous["base_reproduced"] or previous["masks"]["full"]["sha256"]!=file_digest(full):
            raise ValueError("Wrong prior layer experiment")
        if previous["masks"]["early_only"]["sha256"]!=MASK_SHA["early_only"]:
            raise ValueError("Wrong early archive mask")
    groups=(("early_only",tuple(range(20,24))),("late_only",tuple(range(24,28)))) if previous is None else (("early_only",tuple(range(20,24))),)
    for name,keep in groups:
        buf,evidence[name]=masked(raw,keep)
        if evidence[name]["sha256"]!=MASK_SHA[name]:raise ValueError("Unexpected independently verified mask digest")
        paths[name]=out/(name+".f32.gguf")
        paths[name].write_bytes(buf)
    if previous is not None:
        for name,keep in (("early_plus_late_q","attn_q"),("early_plus_late_v","attn_v")):
            buf,evidence[name]=projection_mask(raw,keep)
            if evidence[name]["sha256"]!=PROJECTION_SHA[name]:raise ValueError("Unexpected independent projection mask digest")
            paths[name]=out/(name+".f32.gguf")
            paths[name].write_bytes(buf)
    (out/"masks.json").write_text(json.dumps(evidence,indent=2)+"\n")
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model"]))
    if local.name!=REVISION:raise ValueError("Wrong tokenizer revision")
    tok=AutoTokenizer.from_pretrained(local,trust_remote_code=False,local_files_only=True)
    if tok.eos_token_id!=151645:raise ValueError("Wrong EOS")
    def tokenize(messages):
        return tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
    live_cases=live.suite()
    if [(c.ident,c.form,list(c.expected)) for c in live_cases]!=[(r["ident"],r["form"],[t["expected"] for t in r["turns"]]) for r in old["base"]["live"]]:raise RuntimeError("Live suite drift")
    tasks=data.suite(False)

    probes=tuple(p for t in tasks for p in t.probes());cases=know.cases()
    chosen=[(i,e) for i,e in enumerate(curriculum(False,8)+controls()) if e.domain in ("quantity","abstraction","control")]
    cp=[cross.prompt(tok,p) for p in probes];kp=[know.prefix(tok,c) for c in cases]
    mp=[encode(tok,e,False)[2] for _,e in chosen]
    ci=[dict(ident=p.ident,form=p.form,domain=p.domain,expected=p.answer,prompt_sha256=prompt_hash(pr)) for p,pr in zip(probes,cp)]
    ki=[dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),prompt_sha256=prompt_hash(pr)) for c,pr in zip(cases,kp)]
    mi=[dict(ident=str(i),domain=e.domain,expected=e.answer,prompt_sha256=prompt_hash(pr)) for (i,e),pr in zip(chosen,mp)]
    for rows,archived in ((ci,old["base"]["semantic"]),(ki,old["base"]["knowledge"]),(mi,old["base"]["math"])):
        verify_identities(rows,archived)
    for arm in ("correct_history","wrong_history"):
        identities=[dict(ident=c.ident,domain=c.domain,expected=c.expected,prompt_sha256=prompt_hash(tokenize(history.messages(c,arm)))) for c in history.suite()]
        verify_identities(identities,old["base"][arm])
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
        gguf=paths["full" if scale==0. else name]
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
    candidates={name:evaluate(name) for name in arms[1:-1]}
    repeat=evaluate("repeat_base")
    if any(stable(source[k])!=stable(repeat[k]) for k in ("semantic","math","knowledge","correct_history","wrong_history")) or policy.stable_dialogues(source["live"])!=policy.stable_dialogues(repeat["live"]):
        raise RuntimeError("Repeated native base changed")
    if not native.check_model(native.MODEL_PATH) or any(file_digest(paths[n])!=evidence[n]["sha256"] for n in paths):
        raise RuntimeError("Model or mask changed")
    def summary(rows):
        return {k:dict(correct=sum(t["correct"] for t in rr),complete=sum(t["complete"] for t in rr),n=len(rr),tokens=sum(t["tokens"] for t in rr),elapsed_ms=sum(t["elapsed_ms"] for t in rr))
                for k,rr in rows.items() if k!="live"}|{"live":live.summary(rows["live"])}
    def comparison(a,b):
        paired={k:pair(a[k],b[k]) for k in ("semantic","math","correct_history","wrong_history")}
        paired["knowledge"]=retention_pairs(a["knowledge"],b["knowledge"])
        paired["live"]=live.paired(a["live"],b["live"])
        paired["strict_no_loss"]=(all(paired[k]["losses"]==0 for k in ("semantic","math","correct_history","wrong_history","live"))
            and all(paired["knowledge"][k]["lost"]==0 for k in ("strict","content"))
            and all(summary(b)[k]["complete"]>=summary(a)[k]["complete"] for k in a))
        return paired
    def archive_replay(current,archived):
        return {k:(policy.compare_replays(archived[k],current[k]) if k=="live" else dict(exact=stable(current[k])==stable(archived[k]),different=sum(x!=y for x,y in zip(stable(current[k]),stable(archived[k]),strict=True)))) for k in current}
    report=dict(status="COMPLETE_NATIVE_LAYER_ABLATION",masks=evidence,base=source,candidates=candidates,
        archived_replay={"base":archive_replay(source,old["base"]),"full":archive_replay(candidates["full"],old["candidates"]["clean_history"])},
        summaries={n:summary(v) for n,v in dict(base=source,**candidates).items()},
        comparisons_to_base={n:comparison(source,v) for n,v in candidates.items()},
        comparisons_to_full={n:comparison(candidates["full"],v) for n,v in candidates.items() if n!="full"},
        base_reproduced=True,official_ai_rating=None,production_approved=False,
        scope="Public developmental ablation; zero B factors for one group at a time, no new training or independent score. Reused public native prompts, not evidence of unseen generalisation.")
    if previous is not None:
        report["status"]="COMPLETE_NATIVE_LATE_PROJECTION_FACTORIAL"
        report["archived_layer_replay"]={n:archive_replay(source if n=="base" else candidates[n],previous["base"] if n=="base" else previous["candidates"][n]) for n in ("base","early_only","full")}
        report["comparisons_to_early"]={n:comparison(candidates["early_only"],v) for n,v in candidates.items() if n!="early_only"}
        report["scope"]="Public 2x2 late q/v factor ablation on fixed learned early q/v; same-run base repeat, archived layer replay, no new training or independent rating. Reused developmental cases, no production approval."
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","archive","binary"):p.add_argument(n,type=Path)
    p.add_argument("--projection-archive",type=Path)
    a=p.parse_args();run(a.output,a.archive,a.binary,a.projection_archive)
