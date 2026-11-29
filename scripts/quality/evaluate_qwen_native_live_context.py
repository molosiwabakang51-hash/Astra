"""Actual native live contextual reasoning: frozen, adapted, history ablation."""
import argparse,json,subprocess,time,urllib.request
from pathlib import Path
from evaluate_qwen_rationale_gguf import verified_export,set_adapter,check_adapters,MODEL,REVISION,SEED,EXPORT_GGUF_SHA
from train_qwen_neural_pilot import file_digest
import run_qwen_profile_comparison as native
import qwen_live_context as data

def run(out,export,binary):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    out.mkdir(parents=True,exist_ok=False)
    if not native.check_model(native.MODEL_PATH):raise RuntimeError("Wrong quantized base")
    gguf,evidence=verified_export(export)
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model"]))
    if local.name!=REVISION:raise RuntimeError("Wrong tokenizer revision")
    tok=AutoTokenizer.from_pretrained(local,trust_remote_code=False,local_files_only=True)
    if tok.eos_token_id!=151645:raise RuntimeError("Wrong EOS")
    def tokenize(messages):
        return tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
    cases=data.suite()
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
    routes={}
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
            for name,scale,mode in (("base_live",0.,"live"),("adapted_live",1.,"live"),
                ("adapted_user_record",1.,"user_record"),("repeat_adapted",1.,"live")):
                set_adapter(request,gguf,scale)
                rr=[]
                for i,case in enumerate(cases):
                    result=data.execute(request,tokenize,case.users,mode,scale,SEED+4*i)
                    rr.append(data.score(result,case))
                    print(f"{name}: {i+1}/16",flush=True)
                check_adapters(request("/lora-adapters"),gguf,scale)
                routes[name]=rr
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    stable=lambda rows:[dict(r,turns=[{k:v for k,v in t.items() if k!="elapsed_ms"} for t in r["turns"]]) for r in rows]
    if stable(routes["adapted_live"])!=stable(routes["repeat_adapted"]):raise RuntimeError("Live adapted baseline changed")
    if not native.check_model(native.MODEL_PATH) or file_digest(gguf)!=EXPORT_GGUF_SHA:raise RuntimeError("Weights changed")
    report=dict(status="COMPLETE_NATIVE_LIVE_CONTEXT",export=evidence,suite_sha256=data.digest(cases),
        summaries={k:data.summary(v) for k,v in routes.items()},routes=routes,
        paired_neural=data.paired(routes["base_live"],routes["adapted_live"]),
        paired_history_ablation=data.paired(routes["adapted_live"],routes["adapted_user_record"]),
        adapted_reproduced=True,official_ai_rating=None,production_approved=False,
        scope="Eight public synthetic state-tracking scenarios, two forms and four actual user turns each. 64 planned turns per arm, 256 total. All assistant turns actually generated, no gold replies or expected labels in inference. User-record ablation changes prompt formatting and removes previous assistant responses; not a pure causal attribution to errors. Each failed generation counts current and remaining turns as incorrect. Native host only; not independent benchmark, long-term memory or device validation.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","export","binary"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.export,a.binary)
