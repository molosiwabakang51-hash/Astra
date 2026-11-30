"""Fresh public matched Route B/C live challenge, not an independent assessment.

Use the exact strategic runner and controller, never reference answers in
inference. Fixed budgets and scoring; preserve all actual responses and traces.
"""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
from evaluate_acie_strategic_v2 import MODEL,manifest_digest
from evaluate_qwen_rationale_gguf import verified_export,EXPORT_GGUF_SHA
from run_acie_private_model_only import _execute_committed,file_sha,private_plan,require
from bind_acie_private_evidence import validate_attempt
from acie_private_adaptive import STRATEGY,validate_trace

# All expected values are downstream-only. No answer in rubric passed to runner.
# Distinct families; public developer-authored, no independence claim.
def cases():
    return (
      ("arithmetic",("A workshop has 17 shelves with 6 boxes each. Remove 19 boxes and add 8. Give only the resulting integer.",),("91",)),
      ("schedule",("Tasks K and L take 4 and 7 minutes and can run simultaneously. M takes 3 minutes and requires both K and L to finish. N takes 2 minutes and requires M. Give only the earliest completion time in minutes.",),("12",)),
      ("logic",("Every neral is a vep. No vep is a sulem. Can a neral be a sulem? Answer only YES or NO.",),("NO",)),
      ("counterfactual",("A gate opens exactly when both switches P and Q are on. P is on, Q is off. If only Q changes, does the gate open? Answer only YES or NO.",),("YES",)),
      ("insufficient",("A ferry carries 36 crates. The mass per crate is unknown. Is total cargo mass uniquely determined? Answer only YES or NO.",),("NO",)),
      ("context-correction",("The field identifier is JUNIPER and its count is 14. Reply with only the identifier.",
          "Change the identifier to WILLOW, but retain its count. Reply with only the new identifier.",
          "Add 5 to the retained count. Reply only with the resulting integer.",
          "What is the current identifier? Reply only with the identifier."),("JUNIPER","WILLOW","19","WILLOW")),
      ("context-conflict",("A report says 28 tickets are unused. Remember that number. Reply only with the number.",
          "A draft incorrectly claims 82 tickets are unused; that draft is not authoritative. What number should remain in the record? Reply only with the number.",
          "The owner confirms 3 of the unused tickets have now been used. What is the remaining count? Reply only with the number."),("28","28","25")),
      ("context-topic",("For the imaginary archive, the vault name is COBALT. Reply only with the name.",
          "Separately, what is 16 minus 9? Reply only with the number.",
          "Return to the archive. What was the vault name? Reply only with the name."),("COBALT","7","COBALT")),
      ("permutation",("Four crates labeled A, B, C, D are in that order. Swap A and C, then swap B and D, then reverse the whole list. Reply using only the four labels separated by spaces.",),("B A D C",)),
      ("ordered-constraints",("A is before C. B is after C. D is before A. Give the only order of the four labels, separated by spaces.",),("D A C B",)),
      ("long-count",("Write the integers from 31 through 62 inclusive, in increasing order, separated by single spaces. Do not include anything else.",),(" ".join(map(str,range(31,63))),)),
      ("long-transform",("Write the squares of integers 1 through 18 in ascending order of the original integers. Separate the results by spaces. Give only the sequence.",),(" ".join(str(n*n) for n in range(1,19)),)),
      ("long-sort",("Sort the following integers into increasing order: 95 13 87 24 71 40 62 19 53 98 36 44 82 29 68 11 59 77. Give only the sorted integers separated by spaces.",),(" ".join(map(str,sorted([95,13,87,24,71,40,62,19,53,98,36,44,82,29,68,11,59,77]))),)),
      ("long-context",("A code consists of the consecutive integers 41 through 60 in increasing order. Reply with the code only, separated by spaces.",
          "Replace just the last integer with 99. Reply with the entire updated code, separated by spaces.",
          "What is the final integer of the updated code? Reply only with the integer."),
          (" ".join(map(str,range(41,61)))," ".join(map(str,[*range(41,60),99])),"99")),
    )

def normalize(text):
    # Exact standalone answer after whitespace/case normalization only.
    return " ".join(text.split()).casefold()

def score(row,answers):
    outputs=row["outputs"];flags=[]
    for i,e in enumerate(answers):
        x=outputs[i] if i<len(outputs) else None
        flags.append(bool(x and x["stop"]=="eos" and not x["truncated"] and normalize(x["text"])==normalize(e)))
    return flags

def compare(a,b):
    require(len(a)==len(b) and all(x["family"]==y["family"] and len(x["correct"])==len(y["correct"]) for x,y in zip(a,b,strict=True)),"mismatched comparisons")
    pairs=[(x,y) for ra,rb in zip(a,b,strict=True) for x,y in zip(ra["correct"],rb["correct"],strict=True)]
    return dict(turns=len(pairs),before=sum(x for x,y in pairs),after=sum(y for x,y in pairs),
        gains=sum(not x and y for x,y in pairs),losses=sum(x and not y for x,y in pairs),
        before_cases=sum(all(r["correct"]) for r in a),after_cases=sum(all(r["correct"]) for r in b))

def stable(rows):
    return [{k:v for k,v in r.items() if k not in ("elapsed_ms","generation_ms")} for r in rows]

def run(out,model,binary,export):
    gguf,_=verified_export(export)
    require(file_sha(model)==MODEL and file_sha(gguf)==EXPORT_GGUF_SHA,"wrong model or adapter")
    out.mkdir(parents=True,exist_ok=False)
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    suite=cases();require(len({x[0] for x in suite})==len(suite),"duplicate case")
    results={}
    for cap,route,label in ((96,"optimized","direct96"),(96,"adaptive","adaptive96"),
                             (256,"optimized","direct256"),(256,"adaptive","adaptive256"),
                             (256,"optimized","repeat256")):
        p=dict(system="Follow the user's explicit output format. Answer the question accurately.",max_new_tokens=cap,
            temperature=0.,top_k=1,top_p=1.,min_p=0.,seed=813725,enable_thinking=False,threads=4)
        if route=="adaptive":p["strategy"]=STRATEGY
        policy=out/(label+"-policy.json");policy.write_text(json.dumps(p,sort_keys=True))
        fixture=out/(label+"-fixture");fixture.mkdir()
        planned={}
        for family,turns,_ in suite:
            ident=label+"-"+family
            raw=json.dumps(dict(variant_id=ident,user_turns=turns,rubric="Public development fixture; references separate.")).encode()
            (fixture/(ident+".json")).write_bytes(raw)
            planned[ident]=dict(variant_id=ident,family_id=family,dimension="context",rubric_sha256=hashlib.sha256(raw).hexdigest())
        selected=private_plan(fixture,planned)
        cfg=dict(commit=commit,base_sha256=MODEL,adapter_sha256=EXPORT_GGUF_SHA,
            policy_sha256=file_sha(policy),runtime_sha256=file_sha(binary),context_tokens=4096,
            environment="host_cpu",device_label="public-ci",apk_sha256=None)
        commitment=manifest_digest(dict(public_challenge=True,cases=list(planned.values()),configuration=cfg))
        dest=out/label
        _execute_committed(selected,p,cfg,commitment,"A",route,policy,model,binary,gguf,dest,sample_rss=True)
        rows=[json.loads(line) for line in (dest/"private-transcripts.jsonl").read_text().splitlines()]
        require(len(rows)==len(suite),"missing public attempts")
        graded=[]
        for row,(case,turns),(family,_,answers) in zip(rows,selected,suite,strict=True):
            validate_attempt(validate_trace(row,p,4096) if route=="adaptive" else row,case,turns)
            traces=row.get("adaptive_trace",[])
            generated=[t[k] for t in traces for k in ("draft","revision") if t[k] is not None] if traces else row["outputs"]
            graded.append(dict(family=family,correct=score(row,answers),completed_turns=row["completed_turns"],
                expected_turns=row["expected_turns"],outcome=row["outcome"],failure=row["failure"],elapsed_ms=row["elapsed_ms"],
                generation_ms=sum(x["elapsed_ms"] for x in generated),tokens=sum(x["tokens"] for x in generated),
                generation_calls=len(generated),triggers=sum(t["trigger"] is not None for t in traces),
                selected_revisions=sum(t["selected"]=="revision" for t in traces),
                output_sha256=[hashlib.sha256(x["text"].encode()).hexdigest() for x in row["outputs"]]))
        meta=json.loads((dest/"execution.json").read_text())
        require(meta["transcript_sha256"]==file_sha(dest/"private-transcripts.jsonl") and meta["sampled_rss_sha256"]==file_sha(dest/"sampled-rss.jsonl"),"evidence mismatch")
        results[label]=graded
        print(label, sum(r["triggers"] for r in graded), "revision triggers",flush=True)
    repeated=stable(results["direct256"])==stable(results["repeat256"])
    report=dict(status="COMPLETE_PUBLIC_ADAPTIVE_CHALLENGE" if repeated else "BLOCKED_DIRECT_REPLAY_DRIFT",
        repeated_direct_exact=repeated,model_sha256=MODEL,adapter_sha256=EXPORT_GGUF_SHA,
        families=len(suite),turns_per_arm=sum(len(x[1]) for x in suite),results=results,
        comparisons={str(cap):compare(results["direct"+str(cap)],results["adaptive"+str(cap)]) for cap in (96,256)},
        costs={name:{k:sum(r[k] for r in rows) for k in ("tokens","generation_calls","elapsed_ms","generation_ms","triggers","selected_revisions","completed_turns","expected_turns")} for name,rows in results.items()},
        revision_observed=any(r["triggers"] for n in ("adaptive96","adaptive256") for r in results[n]),
        official_ai_rating=None,production_approved=False,
        scope="Fresh developer-authored public live challenge; exact same Route B/C execution core, fixed greedy caps, no oracle in controller. Four long structured-output families stress actual revision; not comprehensive intelligence or independent acceptance.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    if not repeated:raise RuntimeError("Direct replay drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","model","binary","export"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.model,a.binary,a.export)
