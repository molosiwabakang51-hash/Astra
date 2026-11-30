"""Actual public Qwen3 smoke for prospective native profile enforcement.

No private prompts, ratings, or reviewer credit. Preflight starts the exact
same local runtime before freezing the public policy. Reject an incorrect
commitment before opening any transcript, then exercise fresh restarts.
"""
import argparse,hashlib,json,os,secrets,socket,subprocess,time,urllib.request
from pathlib import Path
from acie_native_runtime_profile import capture,digest,validate_record
from run_acie_private_model_only import PORT,require,file_sha,_execute_committed,policy_ok
from evaluate_acie_strategic_v2 import MODEL,manifest_digest
from evaluate_qwen_rationale_gguf import verified_export,EXPORT_GGUF_SHA
from bind_acie_private_evidence import validate_attempt

def preflight(model,binary,repack):
    with socket.socket() as sock:
        sock.settimeout(.5)
        require(sock.connect_ex(("127.0.0.1",PORT))!=0,"loopback port occupied")
    key=secrets.token_urlsafe(32)
    cmd=[str(binary.resolve()),"-m",str(model.resolve()),"--offline","--log-disable","--jinja","--api-key",key,
         "--host","127.0.0.1","--port",str(PORT),"--ctx-size","4096","--parallel","1","--threads","4",
         "--n-gpu-layers","0","--no-context-shift","--repack" if repack else "--no-repack"]
    env={k:v for k,v in os.environ.items() if not k.startswith(("LLAMA_ARG_","HF_","HUGGING_FACE"))}
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*a,**kw):raise ValueError("unexpected redirect")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    process=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
    try:
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            require(process.poll() is None,"preflight process exited")
            try:
                req=urllib.request.Request("http://127.0.0.1:"+str(PORT)+"/health",headers={"Authorization":"Bearer "+key})
                with opener.open(req,timeout=3) as reply:ready=json.loads(reply.read(65536)).get("status")=="ok"
                if ready:return capture(process.pid,file_sha(binary),repack)
            except OSError:pass
            time.sleep(1)
        raise RuntimeError("preflight timeout")
    finally:
        if process.poll() is None:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()

def run(out,model,binary,export):
    adapter,_=verified_export(export)
    require(file_sha(model)==MODEL and file_sha(adapter)==EXPORT_GGUF_SHA,"wrong model or adapter")
    out.mkdir(parents=True,exist_ok=False)
    binary_sha=file_sha(binary)
    profile=preflight(model,binary,True)
    spec=dict(repack=True,sha256=digest(profile))
    (out/"preflight.json").write_text(json.dumps(profile,indent=2))
    p=dict(system="Answer directly and briefly.",max_new_tokens=96,temperature=0.,top_k=1,top_p=1.,min_p=0.,
        seed=77891,enable_thinking=False,threads=4,native_profile=spec)
    require(policy_ok(p,4096),"invalid profile policy")
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    turns=("Remember fictional token VIOLET. Repeat it.","Replace the token with CEDAR. Repeat the new token.",
           "What is the current token?")
    case=dict(variant_id="public-runtime-profile",family_id="public-profile",dimension="context",
        rubric_sha256=hashlib.sha256(json.dumps(turns).encode()).hexdigest())
    def execute(name,route,policy,expected_failure=False):
        path=out/(name+"-policy.json");path.write_text(json.dumps(policy,sort_keys=True))
        cfg=dict(commit=commit,base_sha256=MODEL,adapter_sha256=None if route=="unmodified" else EXPORT_GGUF_SHA,
            policy_sha256=file_sha(path),runtime_sha256=binary_sha,context_tokens=4096,environment="host_cpu",
            device_label="public-ci",apk_sha256=None)
        dest=out/name
        expected=manifest_digest(dict(public_smoke=True,configuration=cfg,case=case))
        try:
            _execute_committed([(case,turns)],policy,cfg,expected,"A",route,path,model,binary,
                None if route=="unmodified" else adapter,dest,sample_rss=True)
        except ValueError as err:
            if not expected_failure or str(err)!="runtime profile differs from frozen policy":raise
            require(dest.is_dir() and not list(dest.iterdir()),"mismatch left transcript or completion evidence")
            return dict(rejected_before_transcript=True)
        require(not expected_failure,"incorrect profile unexpectedly accepted")
        meta=json.loads((dest/"execution.json").read_text())
        validate_record(meta["native_profile"],spec,binary_sha)
        require(meta["native_profile"]==profile and meta["transcript_sha256"]==file_sha(dest/"private-transcripts.jsonl"),"profile/evidence drift")
        raw=(dest/"private-transcripts.jsonl").read_text().splitlines()
        require(len(raw)==1,"unexpected attempts")
        row=json.loads(raw[0]);validate_attempt(row,case,turns)
        require(row["outcome"]=="complete" and row["completed_turns"]==len(turns),"incomplete public smoke")
        require(meta["sampled_rss_sha256"]==file_sha(dest/"sampled-rss.jsonl"),"resource evidence drift")
        return dict(profile_sha256=spec["sha256"],completed_turns=row["completed_turns"],
            transcript_sha256=meta["transcript_sha256"],sampled_rss_sha256=meta["sampled_rss_sha256"],
            output=[x["text"] for x in row["outputs"]])
    wrong=dict(p,native_profile=dict(spec,sha256="0"*64))
    results={"wrong_commitment":execute("wrong","unmodified",wrong,True),
             "base":execute("base","unmodified",p),
             "adapted":execute("adapted","optimized",p),
             "repeat":execute("repeat","unmodified",p)}
    require(results["base"]["output"]==results["repeat"]["output"],"base output replay drift")
    report=dict(status="COMPLETE_PUBLIC_NATIVE_PROFILE_SMOKE",results=results,profile_sha256=spec["sha256"],
        base_repeat_exact=True,independent_rating=None,production_approved=False,
        scope="Actual native preflight, three fresh executions with three user turns each, wrong frozen profile rejected before transcript. Public transport and profile evidence, not private acceptance or Android.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","model","binary","export"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.model,a.binary,a.export)
