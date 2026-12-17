"""Actual matched native Qwen3 transfer on fresh algorithmic development cases."""
import argparse,hashlib,json,subprocess
from pathlib import Path
import qwen_fresh_math_transfer as data
from qwen_rationale_curriculum import grade
from evaluate_acie_strategic_v2 import MODEL,manifest_digest
from run_acie_private_model_only import _execute_committed,file_sha,require
from bind_acie_private_evidence import validate_attempt

ADAPTER="4017607241301efbb64a326e0c70765e6f37e94ee969e376d798950f4bca77c6"
REPORT="a4bcd2da987f34ff33feb2489a3608c07f857555651f0ca02a24e380755815a5"

def score(row,expected):
    x=row["outputs"][0] if row["outputs"] else None
    complete=bool(x and x["stop"]=="eos" and not x["truncated"] and x["text"].strip())
    safe=bool(complete and not any(t in x["text"] for t in ("<|im_start|>","<|im_end|>","<think>","</think>","<|endoftext|>")))
    correct,terminal=grade(x["text"],expected) if safe else (False,False)
    return dict(complete=safe,correct=bool(correct),terminal=bool(terminal),tokens=x["tokens"] if x else 0,
        output=x["text"] if x else None,elapsed_ms=row["elapsed_ms"])

def paired(a,b):
    key=lambda x:(x["id"],x["family"],x["expected"],x["question_sha256"])
    require(bool(a) and [key(x) for x in a]==[key(x) for x in b] and len({x["id"] for x in a})==len(a),"case mismatch")
    def group(p):
        return dict(n=len(p),before=sum(x["correct"] for x,y in p),after=sum(y["correct"] for x,y in p),
            gains=sum(not x["correct"] and y["correct"] for x,y in p),losses=sum(x["correct"] and not y["correct"] for x,y in p),
            before_complete=sum(x["complete"] for x,y in p),after_complete=sum(y["complete"] for x,y in p),
            before_tokens=sum(x["tokens"] for x,y in p),after_tokens=sum(y["tokens"] for x,y in p),
            before_ms=sum(x["elapsed_ms"] for x,y in p),after_ms=sum(y["elapsed_ms"] for x,y in p))
    pairs=list(zip(a,b,strict=True))
    return {"all":group(pairs),**{f:group([p for p in pairs if p[0]["family"]==f]) for f in sorted({x["family"] for x in a})}}

def stable(rows):return [{k:v for k,v in x.items() if k!="elapsed_ms"} for x in rows]

def run(out,model,binary,archive):
    adapter=archive/"early_plus_late_q.f32.gguf";report=archive/"report.json"
    require(file_sha(model)==MODEL and file_sha(adapter)==ADAPTER and file_sha(report)==REPORT,"wrong archived model")
    prior=json.loads(report.read_text())
    require(prior["base_reproduced"] and prior["masks"]["early_plus_late_q"]["sha256"]==ADAPTER,"prior identity")
    out.mkdir(parents=True,exist_ok=False)
    cases=data.suite();(out/"suite.json").write_text(json.dumps(cases,indent=2)+"\n")
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    policy=dict(system=data.SYSTEM,max_new_tokens=256,temperature=0.,top_k=1,top_p=1.,min_p=0.,seed=data.SEED,enable_thinking=False,threads=4)
    policy_path=out/"policy.json";policy_path.write_text(json.dumps(policy,sort_keys=True))
    results={}
    for label,route in (("base","unmodified"),("query","optimized"),("repeat_base","unmodified")):
        config=dict(commit=commit,base_sha256=MODEL,adapter_sha256=ADAPTER if route=="optimized" else None,
            policy_sha256=file_sha(policy_path),runtime_sha256=file_sha(binary),context_tokens=4096,
            environment="host_cpu",device_label="public-ci",apk_sha256=None)
        plan=[(dict(variant_id=label+"-"+e["id"],family_id=e["family"]+"-"+e["id"],
            dimension="mathematical",rubric_sha256=hashlib.sha256(e["question"].encode()).hexdigest()),(e["question"],)) for e in cases]
        # Deliberately omit expected outputs from model input and execution plan.
        freeze=manifest_digest(dict(public_fresh_math=True,cases=[c for c,_ in plan],configuration=config))
        dest=out/label
        _execute_committed(plan,policy,config,freeze,"A",route,policy_path,model,binary,adapter if route=="optimized" else None,dest,sample_rss=True)
        meta=json.loads((dest/"execution.json").read_text())
        require(meta["transcript_sha256"]==file_sha(dest/"private-transcripts.jsonl") and meta["sampled_rss_sha256"]==file_sha(dest/"sampled-rss.jsonl"),"evidence mismatch")
        rows=[json.loads(s) for s in (dest/"private-transcripts.jsonl").read_text().splitlines()];graded=[]
        for e,row,(case,turns) in zip(cases,rows,plan,strict=True):
            validate_attempt(row,case,turns)
            graded.append(dict(id=e["id"],family=e["family"],expected=e["answer"],question_sha256=case["rubric_sha256"],**score(row,e["answer"])))
        results[label]=graded
        print(label,sum(x["correct"] for x in graded),"/24",flush=True)
    exact=stable(results["base"])==stable(results["repeat_base"])
    (out/"report.json").write_text(json.dumps(dict(status="COMPLETE_PUBLIC_FRESH_MATH" if exact else "BLOCKED_REPLAY_DRIFT",
        model_sha256=MODEL,adapter_sha256=ADAPTER,source_report_sha256=REPORT,suite_sha256=data.digest(cases),repeat_exact=exact,
        results=results,comparison=paired(results["base"],results["query"]),official_ai_rating=None,production_approved=False,
        scope="24 fresh public developer-authored numerical variants across six structural families; 72 requests; explicit terminal contract, strict grading, no private acceptance or training, no production promotion."),indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("baseline replay drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","model","binary","archive"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.model,a.binary,a.archive)
