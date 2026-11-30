"""Actual public B/D comparison using exact native model and production calculator.
No private material; expected answers only downstream.
"""
import argparse,hashlib,json,subprocess
from pathlib import Path
from evaluate_acie_strategic_v2 import MODEL,manifest_digest
from evaluate_qwen_rationale_gguf import verified_export,EXPORT_GGUF_SHA
from run_acie_private_model_only import _execute_committed,file_sha,private_plan,require
from bind_acie_private_evidence import validate_attempt
from acie_private_symbolic import SYMBOLIC,local_bridge,validate_trace

CASES=(
 ("cost",("A clerk buys 13 notebooks at 7 coins each plus a 6 coin fee. Reply only with the number.",),("97",),True),
 ("stock",("A depot has 21 boxes with 8 items each. Remove 5 boxes. Reply only with the number.",),("128",),True),
 ("decimal",("Buy 5 litres at 2.40 coins per litre, then add 0.75 coins. Reply only with the number.",),("12.75",),True),
 ("cancel",("Evaluate (7/3)*3 exactly. Reply only with the number.",),("7",),True),
 ("negative",("A balance of 11 coins decreases by 19 coins. Reply only with the number.",),("-8",),True),
 ("nonmath",("A label reads 17 and another reads 23. Are the two labels identical? Reply only YES or NO.",),("NO",),False),
 ("missing",("A seller has 12 books and 7 magazines, with no prices provided. Is the total price uniquely known? Reply only YES or NO.",),("NO",),False),
 ("ambiguity",("The quantities are 2,50 and 7, with the comma convention unspecified. Is their sum uniquely determined? Reply only YES or NO.",),("NO",),False),
 ("context",("The recorded count is 18. Reply only with the number.",
       "Add 4 to the recorded count. Reply only with the number.",
       "What was the original count? Reply only with the number."),("18","22","18"),False),
 ("language",("Give the antonym of ancient. Reply with only one word.",),("modern",),False),
)

def score(row,answers):
    return [bool(i<len(row["outputs"]) and row["outputs"][i]["stop"]=="eos" and not row["outputs"][i]["truncated"]
        and row["outputs"][i]["text"].strip().casefold()==expected.casefold()) for i,expected in enumerate(answers)]

def paired(a,b):
    require(len(a)==len(b) and all(x["family"]==y["family"] and len(x["correct"])==len(y["correct"]) for x,y in zip(a,b,strict=True)),"case mismatch")
    pairs=[(x,y) for ra,rb in zip(a,b,strict=True) for x,y in zip(ra["correct"],rb["correct"],strict=True)]
    return dict(turns=len(pairs),before=sum(x for x,y in pairs),after=sum(y for x,y in pairs),
        gains=sum(not x and y for x,y in pairs),losses=sum(x and not y for x,y in pairs))

def run(out,model,binary,export,jar):
    gguf,_=verified_export(export)
    require(file_sha(model)==MODEL and file_sha(gguf)==EXPORT_GGUF_SHA,"wrong model")
    jar_sha=file_sha(jar);invoke=local_bridge(jar,jar_sha)
    # Exercise actual compiled production parser, not a Python arithmetic substitute.
    check="There are 7 packs with 3 items each. Reply only with the number."
    require(invoke("evaluate",check,"CALC: 7*3")[0]=="21" and invoke("evaluate",check,"CALC: 7*4") is None,"production bridge contract")
    require(invoke("evaluate","Add 2,50 and 7.","CALC: 2+7") is None,"ambiguous operands accepted")
    out.mkdir(parents=True,exist_ok=False)
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    results={}
    for label,route in (("direct","optimized"),("symbolic","symbolic"),("repeat","optimized")):
        p=dict(system="Follow the user response format. Answer accurately.",max_new_tokens=256,temperature=0.,top_k=1,top_p=1.,min_p=0.,seed=918271,enable_thinking=False,threads=4)
        if route=="symbolic":p.update(strategy=SYMBOLIC,bridge_sha256=jar_sha)
        policy=out/(label+"-policy.json");policy.write_text(json.dumps(p,sort_keys=True))
        fixture=out/(label+"-fixture");fixture.mkdir();planned={}
        for family,turns,_,_ in CASES:
            ident=label+"-"+family
            raw=json.dumps(dict(variant_id=ident,user_turns=turns,rubric="Public development fixture; references separate.")).encode()
            (fixture/(ident+".json")).write_bytes(raw)
            planned[ident]=dict(variant_id=ident,family_id=family,dimension="mathematical",rubric_sha256=hashlib.sha256(raw).hexdigest())
        selected=private_plan(fixture,planned)
        cfg=dict(commit=commit,base_sha256=MODEL,adapter_sha256=EXPORT_GGUF_SHA,policy_sha256=file_sha(policy),
            runtime_sha256=file_sha(binary),context_tokens=4096,environment="host_cpu",device_label="public-ci",apk_sha256=None)
        freeze=manifest_digest(dict(public_symbolic=True,cases=list(planned.values()),configuration=cfg))
        dest=out/label
        _execute_committed(selected,p,cfg,freeze,"A",route,policy,model,binary,gguf,dest,
            sample_rss=True,calculator_bridge=jar if route=="symbolic" else None)
        rows=[json.loads(line) for line in (dest/"private-transcripts.jsonl").read_text().splitlines()]
        require(len(rows)==len(CASES),"missing attempts");graded=[]
        for row,(case,turns),(family,_,answers,eligible) in zip(rows,selected,CASES,strict=True):
            traces=row.get("symbolic_trace",[])
            validate_attempt(validate_trace(row,turns,p,4096,invoke) if route=="symbolic" else row,case,turns,allow_assisted=route=="symbolic")
            generated=[t[k] for t in traces for k in ("plan","final") if t[k] is not None] if traces else row["outputs"]
            graded.append(dict(family=family,correct=score(row,answers),eligible_reference=eligible,
                assisted=row["assisted"],decisions=[t["decision"] for t in traces],computed=[t["computed"] for t in traces],
                completed_turns=row["completed_turns"],outcome=row["outcome"],failure=row["failure"],
                tokens=sum(x["tokens"] for x in generated),calls=len(generated),elapsed_ms=row["elapsed_ms"],
                outputs=[hashlib.sha256(x["text"].encode()).hexdigest() for x in row["outputs"]]))
        meta=json.loads((dest/"execution.json").read_text())
        require(meta["transcript_sha256"]==file_sha(dest/"private-transcripts.jsonl") and meta["sampled_rss_sha256"]==file_sha(dest/"sampled-rss.jsonl"),"evidence mismatch")
        results[label]=graded
    stable=lambda rows:[{k:v for k,v in x.items() if k!="elapsed_ms"} for x in rows]
    repeated=stable(results["direct"])==stable(results["repeat"])
    report=dict(status="COMPLETE_PUBLIC_SYMBOLIC_DIAGNOSTIC" if repeated else "BLOCKED_DIRECT_REPLAY_DRIFT",
        repeated_direct_exact=repeated,bridge_sha256=jar_sha,model_sha256=MODEL,adapter_sha256=EXPORT_GGUF_SHA,
        results=results,comparison=paired(results["direct"],results["symbolic"]),
        eligible_assisted=sum(x["eligible_reference"] and x["assisted"] for x in results["symbolic"]),
        unsuitable_assisted=sum(not x["eligible_reference"] and x["assisted"] for x in results["symbolic"]),
        costs={name:{k:sum(x[k] for x in rows) for k in ("tokens","calls","elapsed_ms","completed_turns")} for name,rows in results.items()},
        official_ai_rating=None,production_approved=False,
        scope="Ten public developer-authored case families, 12 user turns per arm; exact production Kotlin arithmetic bridge, host native B/D and repeated B. Arithmetic validity does not establish semantic correctness. No independent rating or physical Android acceptance.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    if not repeated:raise RuntimeError("Direct replay drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","model","binary","export","jar"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.model,a.binary,a.export,a.jar)
