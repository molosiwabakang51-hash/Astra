"""Same-host, same-binary weight-repacking intervention on frozen public native prompts.

Compare repack on/off twice (ABBA) with exact old and recent archive rows.
Historical CPU features are not controlled; never relabel historical outcomes.
"""
import argparse,hashlib,json,os,re,socket,subprocess,time,urllib.request
from pathlib import Path
import qwen_paraphrase_supervision as data
import qwen_cross_domain_transfer as cross
from qwen_rationale_curriculum import curriculum,controls,encode
from evaluate_qwen_rationale_gguf import MODEL,REVISION,SEED,set_adapter,check_adapters,completion_payload,score_reply
from evaluate_qwen_native_broad_transfer import prompt_hash,verify_identities,stable
from qwen_weighted_budget import pinned_json
from train_qwen_neural_pilot import file_digest
import run_qwen_profile_comparison as native

OLD="7efb1440e634148f041a71f62dad4d8a4e36b86fc42348a692aa5299745f70ca"
NEW="a4bcd2da987f34ff33feb2489a3608c07f857555651f0ca02a24e380755815a5"
FULL="4ecd0324dc70f2d15e7c466fc37606b0be4066f72da7d23e1a75f9517f1b471d"
ARMS=(("on",True),("off",False),("repeat_off",False),("repeat_on",True))

def backend_warnings(text):
    return sorted(set(re.findall(r"cannot use buft '([^']+)', fallback to CPU",text)))

def compare(a,b):
    verify_identities(a,b)
    aa,bb=stable(a),stable(b)
    return dict(n=len(a),exact=sum(x==y for x,y in zip(aa,bb,strict=True)),
        changed_output=sum(x["output_sha256"]!=y["output_sha256"] for x,y in zip(a,b,strict=True)),
        before_correct=sum(x["correct"] for x in a),after_correct=sum(x["correct"] for x in b),
        gains=sum(not x["correct"] and y["correct"] for x,y in zip(a,b,strict=True)),
        losses=sum(x["correct"] and not y["correct"] for x,y in zip(a,b,strict=True)),
        before_complete=sum(x["complete"] for x in a),after_complete=sum(x["complete"] for x in b),
        before_tokens=sum(x["tokens"] for x in a),after_tokens=sum(x["tokens"] for x in b),
        before_ms=sum(x["elapsed_ms"] for x in a),after_ms=sum(x["elapsed_ms"] for x in b))

def environment(binary):
    # Record runtime plus dynamically linked ggml/llama libraries. ldd is
    # invoked only on the locally built trusted executable.
    deps=subprocess.check_output(["ldd",str(binary.resolve())],text=True)
    paths={Path(v).resolve() for v in re.findall(r"=>\s+(/\S+)",deps)}
    return dict(binary_sha256=file_digest(binary),libraries={str(p):file_digest(p) for p in sorted(paths) if p.is_file()},
        ldd=deps,cpuinfo=Path("/proc/cpuinfo").read_text(),
        uname=subprocess.check_output(["uname","-a"],text=True).strip(),
        version=subprocess.run([str(binary.resolve()),"--version"],capture_output=True,text=True,check=True).stderr)

def run(out,old_dir,new_dir,full,binary):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    old=pinned_json(old_dir/"report.json",OLD);new=pinned_json(new_dir/"report.json",NEW)
    if old["status"]!="COMPLETE_NATIVE_LAYER_ABLATION" or new["status"]!="COMPLETE_NATIVE_LATE_PROJECTION_FACTORIAL" or not old["base_reproduced"] or not new["base_reproduced"]:raise ValueError("archive identity")
    if file_digest(full)!=FULL or old["masks"]["full"]["sha256"]!=FULL or new["masks"]["full"]["sha256"]!=FULL or not native.check_model(native.MODEL_PATH):raise ValueError("model identity")
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model"]))
    if local.name!=REVISION:raise ValueError("tokenizer revision")
    tok=AutoTokenizer.from_pretrained(local,local_files_only=True,trust_remote_code=False)
    if tok.eos_token_id!=151645:raise ValueError("EOS")
    probes=tuple(p for t in data.suite(False) for p in t.probes())
    math=[(i,e) for i,e in enumerate(curriculum(False,8)+controls()) if e.domain in ("quantity","abstraction","control")]
    groups={"semantic":[(dict(ident=p.ident,form=p.form,domain=p.domain,expected=p.answer,prompt_sha256=prompt_hash(pr)),pr,SEED+i) for i,p in enumerate(probes) for pr in [cross.prompt(tok,p)]],
        "math":[(dict(ident=str(i),domain=e.domain,expected=e.answer,prompt_sha256=prompt_hash(pr)),pr,SEED+i) for i,e in math for pr in [encode(tok,e,False)[2]]]}
    if [len(v) for v in groups.values()]!=[32,20]:raise ValueError("suite cardinality")
    for k,v in groups.items():
        for archive in (old,new):verify_identities([i for i,_,_ in v],archive["base"][k])
    out.mkdir(parents=True,exist_ok=False)
    env_record=environment(binary);(out/"environment.json").write_text(json.dumps(env_record,indent=2)+"\n")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path,payload=None,timeout=180):
        if path not in ("/health","/lora-adapters","/completion"):raise ValueError("endpoint")
        req=urllib.request.Request(f"http://127.0.0.1:{native.PORT}"+path,data=None if payload is None else json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
        with opener.open(req,timeout=timeout) as f:raw=f.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError("oversized")
        return json.loads(raw)
    results={};logs={}
    for name,repack in ARMS:
        with socket.socket() as sock:
            sock.settimeout(.5)
            if sock.connect_ex(("127.0.0.1",native.PORT))==0:raise RuntimeError("occupied port")
        cmd=[str(binary.resolve()),"-m",str(native.MODEL_PATH.resolve()),"--host","127.0.0.1","--port",str(native.PORT),
            "--ctx-size","4096","--parallel","1","--threads","4","--batch-size","256","--ubatch-size","256",
            "--n-gpu-layers","0","--no-context-shift","--lora-scaled",str(full.resolve())+":0","--lora-init-without-apply",
            "--repack" if repack else "--no-repack"]
        logfile=out/(name+".native.log");result={}
        env={k:v for k,v in os.environ.items() if not k.startswith("LLAMA_ARG_")}
        with logfile.open("w") as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=log,env=env)
            try:
                deadline=time.monotonic()+180
                while time.monotonic()<deadline:
                    if proc.poll() is not None:raise RuntimeError("native exit")
                    try:
                        if request("/health",timeout=3).get("status")=="ok":break
                    except (OSError,ValueError):pass
                    time.sleep(1)
                else:raise RuntimeError("startup timeout")
                set_adapter(request,full,0.)
                for group,items in groups.items():
                    rows=[]
                    for ident,pr,seed in items:
                        start=time.monotonic();reply=request("/completion",completion_payload(pr,seed,0.))
                        rows.append(dict(ident,elapsed_ms=round((time.monotonic()-start)*1000),**score_reply(reply,ident["expected"])))
                        print(name,group,len(rows),"/",len(items),flush=True)
                    result[group]=rows
                    (out/(name+"."+group+".json")).write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
                check_adapters(request("/lora-adapters"),full,0.)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        results[name]=result;logs[name]=dict(requested_repack=repack,command=cmd,sha256=file_digest(logfile),
            fallback_buffers=backend_warnings(logfile.read_text(errors="replace")))
    comparisons={k:compare(results["on"][k],results["off"][k]) for k in groups}
    repeat={n:{k:compare(results[n][k],results["repeat_"+n][k]) for k in groups} for n in ("on","off")}
    exact=all(v["exact"]==v["n"] for n in repeat.values() for v in n.values())
    archive={n:{a:{k:compare(source["base"][k],rows[k]) for k in groups} for a,source in (("old",old),("recent",new))} for n,rows in results.items()}
    if not native.check_model(native.MODEL_PATH) or file_digest(full)!=FULL or environment(binary)!=env_record:
        # /proc/cpuinfo can include variable CPU MHz; only immutable executable
        # and library identities are compared below, not volatile CPU readings.
        now=environment(binary)
        if not native.check_model(native.MODEL_PATH) or file_digest(full)!=FULL or any(now[k]!=env_record[k] for k in ("binary_sha256","libraries","version")):raise RuntimeError("runtime identity changed")
    (out/"report.json").write_text(json.dumps(dict(status="COMPLETE_PUBLIC_REPACK_REPLAY" if exact else "BLOCKED_WITHIN_MODE_DRIFT",
        old_report_sha256=OLD,recent_report_sha256=NEW,model_sha256=native.MODEL_SHA256,adapter_sha256=FULL,environment_sha256=file_digest(out/"environment.json"),
        repeated_exact=exact,logs=logs,comparisons=comparisons,repeats=repeat,archived_comparisons=archive,results=results,
        official_ai_rating=None,production_approved=False,
        scope="52 frozen public prompts per arm, 208 scheduled base-only requests with loaded zero-scale adapter, one native binary and host. Runtime toggle is the intervention. Hardware-dependent backend selection and historical causality remain unproven; no independent or Android acceptance."),indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("within-mode replay changed")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","old","recent","full","binary"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.old,a.recent,a.full,a.binary)
