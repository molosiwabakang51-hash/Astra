"""Actual native model-to-logic translation versus direct neural inference."""
import argparse,hashlib,json,subprocess,time,urllib.request
from pathlib import Path
from dataclasses import asdict
import qwen_symbolic_entailment as logic
import qwen_cross_domain_transfer as cross
from evaluate_qwen_rationale_gguf import (verified_export,set_adapter,check_adapters,
    completion_payload,score_reply,MODEL,REVISION,SEED,EXPORT_GGUF_SHA)
from train_qwen_neural_pilot import file_digest
from run_acie_private_model_only import response
import run_qwen_profile_comparison as native

def generate(request,prefix,scale,seed):
    if not prefix or len(prefix)+256>4096:raise ValueError("Context budget")
    start=time.monotonic()
    raw=request("/completion",completion_payload(prefix,seed,scale))
    result=response(raw,dict(max_new_tokens=256,temperature=0.,top_k=1,top_p=1.,min_p=0.))
    if result["tokens"]>256:raise ValueError("Decode budget")
    return raw,result,round((time.monotonic()-start)*1000)

def summary(rows):
    if len(rows)!=24 or len({(r["ident"],r["form"]) for r in rows})!=24:raise ValueError("Incomplete route")
    ids={r["ident"] for r in rows}
    return dict(prompts=24,correct=sum(r["correct"] for r in rows),
        both_correct=sum(all(r["correct"] for r in rows if r["ident"]==i) for i in ids),
        tokens=sum(r["tokens"] for r in rows),elapsed_ms=sum(r["elapsed_ms"] for r in rows),
        valid_programs=sum(r.get("status")=="solved" for r in rows),
        faithful_programs=sum(r.get("faithful",False) for r in rows),
        faithful_correct=sum(r.get("faithful",False) and r["correct"] for r in rows))

def compare(a,b):
    if [(r["ident"],r["form"],r["expected"]) for r in a]!=[(r["ident"],r["form"],r["expected"]) for r in b]:raise ValueError("Unmatched cases")
    return dict(gains=sum(not x["correct"] and y["correct"] for x,y in zip(a,b)),
        losses=sum(x["correct"] and not y["correct"] for x,y in zip(a,b)))

def run(out,export,binary):
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    out.mkdir(parents=True,exist_ok=False)
    if not native.check_model(native.MODEL_PATH):raise RuntimeError("Wrong base")
    gguf,evidence=verified_export(export)
    local=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.txt","*.model"]))
    if local.name!=REVISION:raise RuntimeError("Wrong tokenizer")
    tok=AutoTokenizer.from_pretrained(local,trust_remote_code=False,local_files_only=True)
    if tok.eos_token_id!=151645:raise RuntimeError("Wrong EOS")
    tasks=logic.suite()
    def tokenize(system,user):
        return tok.apply_chat_template([dict(role="system",content=system),dict(role="user",content=user)],
            tokenize=True,add_generation_prompt=True,enable_thinking=False)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path,payload=None,timeout=180):
        if path not in ("/health","/completion","/lora-adapters"):raise ValueError("Unexpected endpoint")
        body=None if payload is None else json.dumps(payload).encode()
        req=urllib.request.Request(f"http://127.0.0.1:{native.PORT}"+path,data=body,headers={"Content-Type":"application/json"})
        with opener.open(req,timeout=timeout) as response:raw=response.read(1000001)
        if len(raw)>1000000:raise ValueError("Oversized response")
        return json.loads(raw)
    command=[str(binary.resolve()),"-m",str(native.MODEL_PATH.resolve()),"--host","127.0.0.1","--port",str(native.PORT),
        "--ctx-size","4096","--parallel","1","--threads","4","--batch-size","256","--ubatch-size","256",
        "--n-gpu-layers","0","--no-context-shift","--lora-scaled",str(gguf.resolve())+":0","--lora-init-without-apply"]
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
            for name,scale,assisted in (("base_direct",0.,False),("base_symbolic",0.,True),
                ("adapted_direct",1.,False),("adapted_symbolic",1.,True),("repeat_direct",1.,False)):
                set_adapter(request,gguf,scale)
                rows=[]
                for case in tasks:
                    for form,user in enumerate(case.forms):
                        prefix=tokenize(logic.SYSTEM if assisted else cross.SYSTEM,user)
                        raw,result,elapsed=generate(request,prefix,scale,SEED+len(rows))
                        # Reference constraints/labels are unavailable to generation and solving.
                        expected=logic.reference_answer(case)
                        row=dict(ident=case.ident,form=form,expected=expected,assisted=assisted,
                            tokens=result["tokens"],elapsed_ms=elapsed,output=result["text"],
                            stop=result["stop"],truncated=result["truncated"],
                            prompt_sha256=hashlib.sha256(json.dumps(prefix,separators=(",",":")).encode()).hexdigest())
                        if assisted:
                            before=time.monotonic()
                            solved=logic.execute(result["text"],result["stop"]=="eos" and not result["truncated"])
                            solver_ms=round((time.monotonic()-before)*1000,3)
                            row.update(solved,solver_ms=solver_ms,correct=solved["answer"]==expected,
                                faithful=logic.fidelity(solved["program"],case))
                        else:
                            scored=score_reply(raw,expected)
                            row.update(correct=scored["correct"],complete=scored["complete"])
                        rows.append(row)
                        print(f"{name}: {len(rows)}/24",flush=True)
                check_adapters(request("/lora-adapters"),gguf,scale)
                routes[name]=rows
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    stable=lambda rows:[{k:v for k,v in x.items() if k!="elapsed_ms"} for x in rows]
    if stable(routes["adapted_direct"])!=stable(routes["repeat_direct"]):raise RuntimeError("Adapted direct not reproduced")
    if not native.check_model(native.MODEL_PATH) or file_digest(gguf)!=EXPORT_GGUF_SHA:raise RuntimeError("Model identity changed")
    report=dict(status="COMPLETE_NATIVE_NEURAL_SYMBOLIC_ENTAILMENT",export=evidence,
        suite_sha256=hashlib.sha256(json.dumps([asdict(c) for c in tasks],sort_keys=True,separators=(",",":")).encode()).hexdigest(),
        summaries={k:summary(v) for k,v in routes.items()},
        paired={name:compare(routes[a],routes[b]) for name,a,b in (
            ("base_assistance","base_direct","base_symbolic"),("adapted_assistance","adapted_direct","adapted_symbolic"),
            ("neural_direct","base_direct","adapted_direct"),("neural_translation","base_symbolic","adapted_symbolic"))},
        routes=routes,adapted_direct_reproduced=True,official_ai_rating=None,production_approved=False,
        scope="12 public underlying constraint problems, two forms each; frozen and adapted Q4_K_M native direct or neural-generated CNF plus bounded deterministic verifier. Same max 256 generated tokens; different system prompts, additional solver computation tracked separately. No reference labels or constraints reach inference. Validity, semantic fidelity and answer correctness separated; malformed/inconsistent programs fail closed. Narrow tool-assisted developmental diagnostic, not private acceptance or Android integration.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","export","binary"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.export,a.binary)
