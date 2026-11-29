"""Native termination and prompt sensitivity with strict archived controls."""
import argparse,json,subprocess,time,urllib.request
from pathlib import Path
from evaluate_qwen_rationale_gguf import verified_export,set_adapter,check_adapters,MODEL,REVISION,SEED,EXPORT_GGUF_SHA
from train_qwen_neural_pilot import file_digest
import run_qwen_profile_comparison as native
import qwen_live_context as data
import qwen_dialogue_termination as policy
from qwen_weighted_budget import pinned_json
ARCHIVE_SHA="62447ea6b435e2d65824239e6b683406d9b51cb53a31c160eb34a1dd59bfb81a"
RESIDUAL_SHA="d56d09c1e2ebc51ef3e108dcb42f0c3ecd69360d821bf8b07f928d0e32ba51d8"

def run(out,export,binary,archive,residual):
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
    old=pinned_json(archive/"report.json",ARCHIVE_SHA)
    if old["suite_sha256"]!=data.digest(cases) or not old["adapted_reproduced"]:raise RuntimeError("Wrong archive")
    candidate=residual/"residual.f32.gguf"
    if file_digest(candidate)!=RESIDUAL_SHA:raise RuntimeError("Wrong verified residual")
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
    stable=policy.stable_dialogues
    def checkpoint(name):
        (out/"partial.json").write_text(json.dumps(dict(status="PARTIAL_UNVERIFIED",routes=routes,last_route=name),indent=2,allow_nan=False)+"\n")
    def evaluate(path,configs,logname):
        cmd=command.copy();cmd[cmd.index("--lora-scaled")+1]=str(path.resolve())+":0"
        with (out/logname).open("w+") as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=log)
            try:
                deadline=time.monotonic()+180
                while time.monotonic()<deadline:
                    if proc.poll() is not None:raise RuntimeError("Native server exited")
                    try:
                        if request("/health",timeout=3).get("status")=="ok":break
                    except (OSError,ValueError):pass
                    time.sleep(1)
                else:raise RuntimeError("Native startup timeout")
                for name,scale,arm in configs:
                    set_adapter(request,path,scale)
                    rr=[]
                    for i,case in enumerate(cases):
                        result=policy.trial(request,tokenize,case.users,arm,scale,SEED+4*i)
                        rr.append(data.score(result,case))
                        print(f"{name}: {i+1}/16",flush=True)
                    check_adapters(request("/lora-adapters"),path,scale)
                    routes[name]=rr
                    checkpoint(name)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    evaluate(gguf,(("adapted_legacy",1.,"legacy"),("base_clear",0.,"clear"),
        ("adapted_clear",1.,"clear"),("adapted_legacy_penalty",1.,"legacy_penalty"),
        ("adapted_clear_penalty",1.,"clear_penalty"),("repeat_adapted_legacy",1.,"legacy")),"original.native.log")
    evaluate(candidate,(("residual_clear",1.,"clear"),("residual_clear_penalty",1.,"clear_penalty")),"residual.native.log")
    archived=policy.compare_replays(old["routes"]["adapted_live"],routes["adapted_legacy"])
    repeated=policy.compare_replays(routes["adapted_legacy"],routes["repeat_adapted_legacy"])
    (out/"reproduction.json").write_text(json.dumps(dict(archived=archived,same_run=repeated),indent=2)+"\n")
    if not repeated["exact"]:raise RuntimeError("Same-run adapted baseline changed")
    if not native.check_model(native.MODEL_PATH) or file_digest(gguf)!=EXPORT_GGUF_SHA or file_digest(candidate)!=RESIDUAL_SHA:
        raise RuntimeError("Weights changed")
    report=dict(status="COMPLETE_NATIVE_DIALOGUE_TERMINATION",export=evidence,residual_sha256=RESIDUAL_SHA,
        suite_sha256=data.digest(cases),archived_adapted_reproduced=archived["exact"],same_run_adapted_reproduced=True,reproduction=archived,
        summaries={k:data.summary(v) for k,v in routes.items()},routes=routes,
        diagnostics={k:policy.diagnostics(v) for k,v in routes.items()},
        comparisons={k:data.paired(routes[a],routes[b]) for k,a,b in (
            ("prompt","adapted_legacy","adapted_clear"),("penalty_legacy","adapted_legacy","adapted_legacy_penalty"),
            ("penalty_clear","adapted_clear","adapted_clear_penalty"),("neural_clear","base_clear","adapted_clear"),
            ("residual_clear","adapted_clear","residual_clear"),("residual_penalty","residual_clear","residual_clear_penalty"))},
        archived_base_clear_comparison=data.paired(old["routes"]["base_live"],routes["base_clear"]) if archived["exact"] else None,
        official_ai_rating=None,production_approved=False,
        scope="Same public live-context 16 scenarios, four turns each, eight configurations (512 planned turns). Archived reproduction recorded explicitly; require exact same-run adapted replay. No archived comparison if archived baseline differs. Two explicit interventions: clearer system wording and repeat_penalty 1.1 versus 1.0; no output rewriting or relaxed grading. Base-clear and residual-clear comparisons; history differs after first turn by design. Not independent, no Android inference or neural parameter update.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","export","binary","archive","residual"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.export,a.binary,a.archive,a.residual)
