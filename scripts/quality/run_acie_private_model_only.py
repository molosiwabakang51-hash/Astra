"""Execute independently held private ACIE v2 host model-only cases.

No grading, network downloads, training, CI submission or transcript upload.
Only the local pinned llama-server is used. Reviewer owns inputs and outputs.
"""
import argparse
import hashlib
import json
import math
import os
import secrets
from pathlib import Path
import subprocess
import time
import urllib.request
from evaluate_acie_strategic_v2 import (index_manifest,manifest_digest,read_json,require,HEX,matches)

ROUTES=("unmodified","optimized")
EXECUTION_ROUTES=ROUTES+("adaptive","symbolic")
POLICY_KEYS={"system","max_new_tokens","temperature","top_k","top_p","min_p","seed","enable_thinking","threads"}
PORT=18766
MAX_RUBRIC=65536
MAX_REPLY=1000000
MAX_TURNS=32
COMPLETION_TOKEN_MARGIN=8

def file_sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def policy_ok(p,context):
    if not isinstance(p,dict) or set(p) not in (POLICY_KEYS,POLICY_KEYS|{"native_profile"}):return False
    if "native_profile" in p:
        from acie_native_runtime_profile import spec_ok
        if not spec_ok(p["native_profile"]):return False
    if not isinstance(p["system"],str) or not 0<len(p["system"])<=8192:return False
    if type(p["enable_thinking"]) is not bool:return False
    if type(p["max_new_tokens"]) is not int or not 16<=p["max_new_tokens"]<=min(1024,context//2):return False
    if type(p["threads"]) is not int or not 1<=p["threads"]<=32:return False
    if type(p["seed"]) is not int or not 0<=p["seed"]<2**31:return False
    if type(p["top_k"]) is not int or not 1<=p["top_k"]<=100:return False
    return all(type(p[k]) in (int,float) and math.isfinite(p[k]) and low<=p[k]<=high
        for k,low,high in (("temperature",0,1),("top_p",.01,1),("min_p",0,1)))

def private_plan(root,planned):
    """Verify rubric bytes before any inference. Return only committed user turns."""
    import json
    def unique(pairs):
        d={}
        for k,v in pairs:
            require(k not in d,"duplicate rubric key");d[k]=v
        return d
    def bad(_):raise ValueError("nonfinite rubric JSON")
    root=root.resolve()
    cases=[]
    for ident,case in planned.items():
        path=root/(ident+".json")
        require(path.resolve().parent==root and not path.is_symlink(),"rubric outside private directory")
        with path.open("rb") as f:raw=f.read(MAX_RUBRIC+1)
        require(0<len(raw)<=MAX_RUBRIC and hashlib.sha256(raw).hexdigest()==case["rubric_sha256"],"rubric commitment mismatch")
        p=json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=bad)
        require(isinstance(p,dict) and set(p)=={"variant_id","user_turns","rubric"} and p["variant_id"]==ident,"rubric identity")
        turns=p["user_turns"]
        require(isinstance(turns,list) and 1<=len(turns)<=MAX_TURNS and all(isinstance(t,str) and 0<len(t)<=8192 for t in turns),"invalid user turns")
        require(isinstance(p["rubric"],str) and 0<len(p["rubric"])<=32768,"missing private criteria")
        cases.append((dict(case),tuple(turns)))
    return cases

def response(reply,p):
    require(isinstance(reply,dict) and isinstance(reply.get("content"),str),"invalid completion")
    stop=reply.get("stop_type");n=reply.get("tokens_predicted")
    require(stop in ("eos","word","limit") and type(reply.get("truncated")) is bool and type(n) is int and 0<=n<=p["max_new_tokens"]+COMPLETION_TOKEN_MARGIN,"invalid native completion boundary")
    cfg=reply.get("generation_settings")
    require(isinstance(cfg,dict),"missing native sampling settings")
    for k,v in (("temperature",p["temperature"]),("top_k",p["top_k"]),("top_p",p["top_p"]),("min_p",p["min_p"]),("n_predict",p["max_new_tokens"])):
        require(type(cfg.get(k)) in (float,int) and math.isclose(cfg[k],v,rel_tol=1e-6,abs_tol=1e-8),"sampling mismatch")
    return dict(text=reply["content"],tokens=n,stop=stop,truncated=reply["truncated"])

def committed_response(reply, policy, payload):
    """Check the pinned server's per-request readback before accepting evidence."""
    result = response(reply, policy)
    reported = reply["generation_settings"]
    for key in ("seed", "ignore_eos", "stream"):
        actual = reported.get(key)
        require(type(actual) is type(payload[key]) and actual == payload[key], "sampling mismatch")
    for key in ("repeat_penalty", "presence_penalty", "frequency_penalty"):
        actual = reported.get(key)
        require(type(actual) in (int, float) and actual == payload[key], "penalty mismatch")

    applied = reported.get("lora")
    expected = payload.get("lora", [])
    require(isinstance(applied, list) and len(applied) == len(expected), "adapter readback mismatch")
    for actual, requested in zip(applied, expected, strict=True):
        require(isinstance(actual, dict) and type(actual.get("id")) is int
                and type(actual.get("scale")) in (int, float)
                and actual == requested, "adapter readback mismatch")
    return result


def execute_case(request,case,turns,p,context,scale):
    messages=[{"role":"system","content":p["system"]}]
    outputs=[];start=time.monotonic();failure=None
    for i,user in enumerate(turns):
        messages.append({"role":"user","content":user})
        try:
            formatted=request("/apply-template",{"messages":[dict(m) for m in messages],"chat_template_kwargs":{"enable_thinking":p["enable_thinking"]}})
            text=formatted.get("prompt")
            require(isinstance(text,str) and 0<len(text)<=262144,"template failure")
            if not p["enable_thinking"]:
                # Qwen3 non-thinking suffix, pinned runtime template. Fail if
                # this native runtime ignores the requested template option.
                require(text.rstrip().endswith("<think>\n\n</think>"),"non-thinking template not applied")
            tokens=request("/tokenize",{"content":text,"add_special":False,"parse_special":True}).get("tokens")
            require(isinstance(tokens,list) and tokens and all(type(t) is int and t>=0 for t in tokens),"tokenization failure")
            require(len(tokens)+p["max_new_tokens"]<=context,"context budget exhausted")
            payload=dict(prompt=tokens,n_predict=p["max_new_tokens"],temperature=p["temperature"],top_k=p["top_k"],
                top_p=p["top_p"],min_p=p["min_p"],repeat_penalty=1.,presence_penalty=0.,frequency_penalty=0.,
                seed=(p["seed"]+i)%(2**31),cache_prompt=False,stream=False,ignore_eos=False)
            if scale is not None:payload["lora"]=[{"id":0,"scale":scale}]
            before=time.monotonic()
            result=committed_response(request("/completion",payload),p,payload)
            result["elapsed_ms"]=round((time.monotonic()-before)*1000)
            outputs.append(result)
            if result["stop"]!="eos" or result["truncated"] or not result["text"].strip():
                failure="incomplete_generation";break
            messages.append({"role":"assistant","content":result["text"]})
        except (ValueError,TypeError,KeyError,OSError,RuntimeError):
            # No exception text: it might contain private content.
            failure="native_or_context_failure";break
    return dict(case,outputs=outputs,outcome="failed" if failure else "complete",failure=failure,
        elapsed_ms=round((time.monotonic()-start)*1000),native_generated=bool(outputs),assisted=False,
        expected_turns=len(turns),completed_turns=sum(x["stop"]=="eos" and not x["truncated"] and bool(x["text"].strip()) for x in outputs))

def run(manifest,expected,form,route,private,policy_path,model,binary,adapter,out,*,sample_rss=False,calculator_bridge=None):
    require(form in ("A","B") and route in EXECUTION_ROUTES,"unsupported execution route")
    require(matches(HEX,expected) and manifest_digest(manifest)==expected,"external commitment mismatch")
    configs,planned=index_manifest(manifest);c=configs[route]
    require(file_sha(model)==c["base_sha256"] and file_sha(binary)==c["runtime_sha256"] and file_sha(policy_path)==c["policy_sha256"],"frozen file identity mismatch")
    if route!="unmodified":require(adapter is not None and file_sha(adapter)==c["adapter_sha256"],"adapter identity mismatch")
    else:require(adapter is None,"unmodified route must not load adapter")
    p=read_json(policy_path)
    if route=="adaptive":
        from acie_private_adaptive import adaptive_policy_ok
        require(adaptive_policy_ok(p,c["context_tokens"]),"invalid frozen adaptive policy")
    elif route=="symbolic":
        from acie_private_symbolic import policy_ok as symbolic_policy_ok
        require(symbolic_policy_ok(p,c["context_tokens"]),"invalid frozen symbolic policy")
    else:require(policy_ok(p,c["context_tokens"]),"invalid frozen policy")
    cases=private_plan(private,planned[form,route])
    return _execute_committed(cases,p,c,expected,form,route,policy_path,model,binary,adapter,out,sample_rss=sample_rss,calculator_bridge=calculator_bridge)

def _execute_committed(cases,p,c,expected,form,route,policy_path,model,binary,adapter,out,*,sample_rss=False,calculator_bridge=None):
    """Shared native execution core; only run() enforces the full private manifest."""
    # Keep sensitive outputs local and never overwrite. Reviewer must run on
    # an isolated host; --offline and loopback do not prove airplane mode.
    require(type(sample_rss) is bool,"invalid RSS observation option")
    if sample_rss:
        require(Path("/proc/self/status").is_file(),"Linux procfs required for RSS observation")
        from acie_sampled_rss import Sampler,bind_observation
    executor=execute_case
    if route=="adaptive":
        from acie_private_adaptive import execute_case as executor
    if route=="symbolic":
        from acie_private_symbolic import execute_case as symbolic_execute,local_bridge,policy_ok as symbolic_policy_ok
        from functools import partial
        require(symbolic_policy_ok(p,c["context_tokens"]),"invalid symbolic execution policy")
        executor=partial(symbolic_execute,invoke=local_bridge(calculator_bridge,p["bridge_sha256"]))
    else:require(calculator_bridge is None,"unexpected calculator bridge")
    out.mkdir(parents=True,exist_ok=False,mode=0o700)
    api_key=secrets.token_urlsafe(32)
    # Reject redirects; private prompt data must stay on this exact endpoint.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):raise ValueError("unexpected redirect")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def request(endpoint,payload=None,timeout=180):
        require(endpoint in ("/health","/apply-template","/tokenize","/completion","/lora-adapters"),"unsupported endpoint")
        req=urllib.request.Request("http://127.0.0.1:"+str(PORT)+endpoint,
            data=None if payload is None else json.dumps(payload).encode(),headers={"Content-Type":"application/json","Authorization":"Bearer "+api_key})
        with opener.open(req,timeout=timeout) as r:raw=r.read(MAX_REPLY+1)
        require(len(raw)<=MAX_REPLY,"oversized native response")
        return json.loads(raw)
    cmd=[str(binary.resolve()),"-m",str(model.resolve()),"--offline","--log-disable","--jinja","--api-key",api_key,"--host","127.0.0.1","--port",str(PORT),
         "--ctx-size",str(c["context_tokens"]),"--parallel","1","--threads",str(p["threads"]),
         "--n-gpu-layers","0","--no-context-shift"]
    profile_spec=p.get("native_profile");profile=None
    if profile_spec is not None:
        from acie_native_runtime_profile import capture,validate_record,spec_ok
        require(spec_ok(profile_spec),"invalid native profile policy")
        cmd+=["--repack" if profile_spec["repack"] else "--no-repack"]
    scale=None
    if adapter is not None:cmd+=["--lora-scaled",str(adapter.resolve())+":1"];scale=1.
    # Prevent a pre-existing listener from accepting private prompts.
    import socket
    with socket.socket() as sock:
        sock.settimeout(.5)
        require(sock.connect_ex(("127.0.0.1",PORT))!=0,"loopback port already occupied")
    env={k:v for k,v in os.environ.items() if not k.startswith(("LLAMA_ARG_","HF_","HUGGING_FACE"))}
    process=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
    try:
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            require(process.poll() is None,"native server exited")
            try:
                if request("/health",timeout=3).get("status")=="ok":break
            except (OSError,ValueError):pass
            time.sleep(1)
        else:raise RuntimeError("native startup timeout")
        if profile_spec is not None:
            profile=validate_record(capture(process.pid,c["runtime_sha256"],profile_spec["repack"]),profile_spec,c["runtime_sha256"])
        if adapter is not None:
            from evaluate_qwen_rationale_gguf import set_adapter
            set_adapter(request,adapter,1.)
        else:
            require(request("/lora-adapters")==[],"unexpected loaded adapter")
        # One private JSON line per attempted case, flushed for interruption
        # recovery. Never use this file as a reviewed record automatically.
        fd=os.open(out/"private-transcripts.jsonl",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        from contextlib import ExitStack
        with ExitStack() as stack:
            f=stack.enter_context(os.fdopen(fd,"wb"))
            resource=None
            if sample_rss:
                resource=stack.enter_context(os.fdopen(os.open(out/"sampled-rss.jsonl",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf-8"))
            for case,turns in cases:
                if resource is not None:
                    with Sampler(process.pid) as sampler:
                        row=executor(request,case,turns,p,c["context_tokens"],scale)
                else:
                    row=executor(request,case,turns,p,c["context_tokens"],scale)
                line=(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n").encode("utf-8")
                f.write(line);f.flush()
                if resource is not None:
                    resource.write(json.dumps(bind_observation(case,line,sampler.observation()),allow_nan=False)+"\n")
                    resource.flush()
        require(file_sha(model)==c["base_sha256"] and file_sha(binary)==c["runtime_sha256"] and file_sha(policy_path)==c["policy_sha256"],"frozen files changed")
        if adapter is not None:require(file_sha(adapter)==c["adapter_sha256"],"adapter changed")
        if route=="symbolic":require(file_sha(calculator_bridge)==p["bridge_sha256"],"calculator bridge changed")
        meta=dict(status="UNREVIEWED_NATIVE_OUTPUTS",route=route,form=form,configuration=c,freeze_sha256=expected,
            attempts=len(cases),transcript_sha256=file_sha(out/"private-transcripts.jsonl"),independent_rating=None,
            peak_ram_bytes=None,resource_note="Reviewer must collect per-case peak RAM and verify isolation. No automatic credits.")
        if profile_spec is not None:
            require(capture(process.pid,c["runtime_sha256"],profile_spec["repack"])==profile,"native runtime profile changed")
            meta["native_profile"]=profile
        if sample_rss:
            meta["sampled_rss_sha256"]=file_sha(out/"sampled-rss.jsonl")
            meta["resource_note"]="Optional single-process sampled RSS lower bounds, bound to transcript lines; reviewer must verify per-case peak RAM and isolation. Not exact peak or physical Android evidence."
        fd=os.open(out/"execution.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(meta,f,indent=2)
    finally:
        if process.poll() is None:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for name in ("manifest","private","policy","model","binary","output"):a.add_argument(name,type=Path)
    a.add_argument("--expected-freeze-sha256",required=True)
    a.add_argument("--form",choices=("A","B"),required=True)
    a.add_argument("--route",choices=EXECUTION_ROUTES,required=True)
    a.add_argument("--adapter",type=Path)
    a.add_argument("--sample-rss",action="store_true",help="Optional local Linux sampled native RSS lower bounds; no automatic rating.")
    a.add_argument("--calculator-bridge",type=Path)
    p=a.parse_args()
    run(read_json(p.manifest),p.expected_freeze_sha256,p.form,p.route,p.private,p.policy,p.model,p.binary,p.adapter,p.output,sample_rss=p.sample_rss,calculator_bridge=p.calculator_bridge)
if __name__=="__main__":main()
