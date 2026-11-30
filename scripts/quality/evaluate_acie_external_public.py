"""Execute one independently authored public development form on actual native Qwen3."""
import argparse,json,subprocess,socket,time,secrets,os,urllib.request
from pathlib import Path
import acie_external_public_benchmark as data
from evaluate_acie_strategic_v2 import MODEL,manifest_digest
from run_acie_private_model_only import _execute_committed,file_sha,require,policy_ok,PORT
from bind_acie_private_evidence import validate_attempt
from acie_native_runtime_profile import capture,digest as profile_digest

def preflight(binary,model,sha):
    # Same runtime options as the execution core. No prompts sent before freeze.
    with socket.socket() as s:
        s.settimeout(.5)
        require(s.connect_ex(("127.0.0.1",PORT))!=0,"occupied port")
    key=secrets.token_urlsafe(32)
    cmd=[str(binary.resolve()),"-m",str(model.resolve()),"--offline","--log-disable","--jinja","--api-key",key,
        "--host","127.0.0.1","--port",str(PORT),"--ctx-size","4096","--parallel","1","--threads","4",
        "--n-gpu-layers","0","--no-context-shift","--repack"]
    env={k:v for k,v in os.environ.items() if not k.startswith(("LLAMA_ARG_","HF_","HUGGING_FACE"))}
    proc=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
    try:
        deadline=time.monotonic()+180
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic()<deadline:
            require(proc.poll() is None,"preflight server exited")
            try:
                req=urllib.request.Request("http://127.0.0.1:"+str(PORT)+"/health",headers={"Authorization":"Bearer "+key})
                with opener.open(req,timeout=3) as f:status=json.load(f)
                if status.get("status")=="ok":return capture(proc.pid,sha,True)
            except (OSError,ValueError):pass
            time.sleep(1)
        raise RuntimeError("preflight startup timeout")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()

def stable(rows):
    return [{k:v for k,v in r.items() if k!="elapsed_ms"} for r in rows]

def run(out,model,binary,form):
    require(file_sha(model)==MODEL,"wrong model")
    require(form in ("A","B"),"form")
    out.mkdir(parents=True,exist_ok=False)
    raw=out/"sources";raw.mkdir()
    for n in data.SOURCES:data.fetch(n,raw/n)
    forms=data.forms(data.load("arc",raw/"arc"),data.load("boolq",raw/"boolq"))
    for n in data.SOURCES:(raw/n).unlink()
    raw.rmdir()
    cases=forms[form];repeat=data.replay(cases)
    suite=dict(sources=data.SOURCES,forms={f:[dict(id=r["id"],question_sha256=data.digest(r["question"].encode()),expected=r["expected"],source=r["source"],source_id=r["source_id"]) for r in rr] for f,rr in forms.items()})
    (out/"suite.json").write_text(json.dumps(suite,indent=2,allow_nan=False)+"\n")
    runtime=file_sha(binary);profile=preflight(binary,model,runtime)
    policy=dict(system=data.SYSTEM,max_new_tokens=96,temperature=0.,top_k=1,top_p=1.,min_p=0.,
        seed=912783,enable_thinking=False,threads=4,native_profile=dict(repack=True,sha256=profile_digest(profile)))
    require(policy_ok(policy,4096),"invalid public native policy")
    path=out/"policy.json";path.write_text(json.dumps(policy,sort_keys=True))
    config=dict(commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),base_sha256=MODEL,
        adapter_sha256=None,policy_sha256=file_sha(path),runtime_sha256=runtime,context_tokens=4096,
        environment="host_cpu",device_label="public-ci",apk_sha256=None)
    results={}
    for label,rr in (("base",cases),("repeat",repeat)):
        plan=[(dict(variant_id=label+"-"+r["id"],family_id=r["id"],dimension="factual" if r["source"]=="arc" else "language",
            rubric_sha256=data.digest(data.canonical([r["question"],r["expected"]]))),(r["question"],)) for r in rr]
        freeze=manifest_digest(dict(public_external_development=True,form=form,configuration=config,cases=[c for c,_ in plan],suite_sha256=file_sha(out/"suite.json")))
        dest=out/label
        _execute_committed(plan,policy,config,freeze,form,"unmodified",path,model,binary,None,dest,sample_rss=True)
        meta=json.loads((dest/"execution.json").read_text())
        require(meta["transcript_sha256"]==file_sha(dest/"private-transcripts.jsonl") and meta["sampled_rss_sha256"]==file_sha(dest/"sampled-rss.jsonl") and meta["native_profile"]==profile,"execution hash/profile")
        lines=(dest/"private-transcripts.jsonl").read_bytes().splitlines(keepends=True)
        rss=[json.loads(l) for l in (dest/"sampled-rss.jsonl").read_text().splitlines()]
        graded=[]
        for case,(planned,turns),line,obs in zip(rr,plan,lines,rss,strict=True):
            row=json.loads(line);validate_attempt(row,planned,turns)
            require(obs["variant_id"]==row["variant_id"] and obs["line_sha256"]==data.digest(line),"RSS binding")
            graded.append(dict(id=case["id"],source=case["source"],expected=case["expected"],**data.score(row,case["expected"])))
        results[label]=graded
        (out/(label+".json")).write_text(json.dumps(graded,indent=2,allow_nan=False)+"\n")
    index={r["id"]:r for r in results["base"]}
    exact=stable([index[r["id"]] for r in results["repeat"]])==stable(results["repeat"])
    report=dict(status="COMPLETE_PUBLIC_EXTERNAL_FORM" if exact else "BLOCKED_REPLAY_DRIFT",form=form,
        scope="Public content-pinned subset; 100 unique cases, ten repeats. Not independent acceptance. Public pretraining contamination possible; no training on these cases. Strict bare label and EOS. Descriptive Wilson intervals, not family-adjusted acceptance bounds. Never pool forms from unmatched runtime profiles.",
        suite_sha256=file_sha(out/"suite.json"),configuration=config,native_profile=profile,repeat_exact=exact,
        results=data.summary(results["base"]),official_ai_rating=None,production_approved=False,
        attribution=data.SOURCES)
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report["results"]),flush=True)
    if not exact:raise RuntimeError("repeat drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","model","binary"):p.add_argument(n,type=Path)
    p.add_argument("--form",choices=("A","B"),required=True)
    a=p.parse_args();run(a.output,a.model,a.binary,a.form)
