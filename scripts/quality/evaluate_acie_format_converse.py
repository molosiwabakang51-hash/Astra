"""Prospective public diagnostic: separate terminal-format and logical instruction effects.

Fixed native Q4 base and exact #613 early+late-query adapter. No training,
reference answer injection, historical regrading or production promotion.
"""
import argparse,hashlib,itertools,json,subprocess
from pathlib import Path
from qwen_rationale_curriculum import SYSTEM,curriculum,grade
from evaluate_acie_strategic_v2 import MODEL,manifest_digest
from run_acie_private_model_only import _execute_committed,file_sha,require
from bind_acie_private_evidence import validate_attempt

ADAPTER="4017607241301efbb64a326e0c70765e6f37e94ee969e376d798950f4bca77c6"
SOURCE_REPORT="a4bcd2da987f34ff33feb2489a3608c07f857555651f0ca02a24e380755815a5"
CLEAR=("Solve the current problem using the stated information. You may give a brief derivation. "
       "On the final line write Answer: followed by the actual result, without punctuation or Markdown. "
       "Do not write a placeholder. If information is insufficient, use UNKNOWN.")
LOGIC=CLEAR+" For logical implications, consider whether the conclusion holds in every possible situation consistent with the facts. An implication does not imply its converse."
POLICIES={"original":SYSTEM,"clear":CLEAR,"logic":LOGIC}
# Rules use signed predicate indices. Oracle enumerates all eight assignments,
# not a string heuristic or an LLM. Each scenario is one independent public case.
SPECS=(
 ("converse",((1,2),(2,3)),(3,),1),
 ("antecedent",((1,2),(2,3)),(1,),3),
 ("contrapositive",((1,2),(2,3)),(-3,),1),
 ("inverse",((1,2),),(-1,),2),
 ("negative_conclusion",((1,-2),(3,1)),(3,),2),
 ("negative_converse",((1,-2),),(-2,),1),
 ("shared_consequence",((1,3),(2,3)),(1,),2),
 ("chain_negative",((1,2),(2,-3)),(1,),3),
 ("unrelated",((1,2),),(1,),3),
 ("negative_query",((1,2),),(-2,),-1),
 ("reverse_chain",((3,2),(2,1)),(1,),3),
 ("disjoint",((1,-2),(2,3)),(2,),1),
)
def oracle(rules,facts,query):
    def lit(w,x):return w[abs(x)-1] == (x>0)
    worlds=[w for w in itertools.product((False,True),repeat=3) if all(lit(w,f) for f in facts)
        and all(not lit(w,a) or lit(w,b) for a,b in rules)]
    require(bool(worlds),"inconsistent premises")
    outcomes={lit(w,query) for w in worlds}
    return "YES" if outcomes=={True} else "NO" if outcomes=={False} else "UNKNOWN"

def suite():
    old=[dict(id="archive-"+str(i),group="reused_"+e.domain,question=e.question,answer=e.answer)
        for i,e in enumerate(curriculum(False,4)) if e.domain in ("quantity","logic","abstraction")]
    fresh=[]
    for i,(name,rules,facts,query) in enumerate(SPECS):
        names=[f"fep{i}",f"miv{i}",f"zol{i}"]
        def phrase(x):return ("not " if x<0 else "")+names[abs(x)-1]
        text=" ".join(f"If object K is {phrase(a)}, then it is {phrase(b)}." for a,b in rules)
        text+=" "+" ".join(f"Object K is {phrase(f)}." for f in facts)
        text+=f" Is object K {phrase(query)}? YES, NO or UNKNOWN."
        fresh.append(dict(id="fresh-"+name,group="fresh_logic",question=text,answer=oracle(rules,facts,query)))
    require(len(old)==len(fresh)==12 and len({r["question"] for r in old+fresh})==24,"suite identity")
    return old+fresh

def score(row,expected):
    x=row["outputs"][0] if row["outputs"] else None
    done=bool(x and x["stop"]=="eos" and not x["truncated"] and x["text"].strip())
    safe=bool(done and not any(t in x["text"] for t in ("<|im_start|>","<|im_end|>","<think>","</think>","<|endoftext|>")))
    correct,terminal=grade(x["text"],expected) if safe else (False,False)
    return dict(complete=safe,correct=bool(correct),terminal_format=bool(terminal),
        tokens=x["tokens"] if x else 0,output=x["text"] if x else None,stop=x["stop"] if x else None)

def pair(a,b):
    require(len(a)==len(b) and all(x["id"]==y["id"] and x["answer"]==y["answer"] for x,y in zip(a,b,strict=True)),"pair identity")
    return dict(n=len(a),before=sum(x["correct"] for x in a),after=sum(x["correct"] for x in b),
        gains=sum(not x["correct"] and y["correct"] for x,y in zip(a,b,strict=True)),
        losses=sum(x["correct"] and not y["correct"] for x,y in zip(a,b,strict=True)))

def stable(rows):return [{k:v for k,v in r.items() if k!="elapsed_ms"} for r in rows]

def run(out,model,binary,archive):
    adapter=archive/"early_plus_late_q.f32.gguf";report=archive/"report.json"
    require(file_sha(model)==MODEL and file_sha(adapter)==ADAPTER and file_sha(report)==SOURCE_REPORT,"wrong archived model")
    prior=json.loads(report.read_text());require(prior["base_reproduced"] and prior["masks"]["early_plus_late_q"]["sha256"]==ADAPTER,"prior integrity")
    out.mkdir(parents=True,exist_ok=False)
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    data=suite();results={}
    for modelname,policyname,label in [(m,p,m+"_"+p) for m in ("base","query") for p in POLICIES]+[("base","original","repeat_base")]:
        policy=dict(system=POLICIES[policyname],max_new_tokens=256,temperature=0.,top_k=1,top_p=1.,min_p=0.,seed=831719,enable_thinking=False,threads=4)
        policy_path=out/(label+"-policy.json");policy_path.write_text(json.dumps(policy,sort_keys=True))
        route="unmodified" if modelname=="base" else "optimized"
        cfg=dict(commit=commit,base_sha256=MODEL,adapter_sha256=None if modelname=="base" else ADAPTER,
            policy_sha256=file_sha(policy_path),runtime_sha256=file_sha(binary),context_tokens=4096,
            environment="host_cpu",device_label="public-ci",apk_sha256=None)
        planned=[]
        for e in data:
            # No expected answer in the execution plan.
            q=e["question"];case=dict(variant_id=label+"-"+e["id"],family_id=e["id"],
                dimension="general_abstract",rubric_sha256=hashlib.sha256(q.encode()).hexdigest())
            planned.append((case,(q,)))
        freeze=manifest_digest(dict(public_format_converse=True,configuration=cfg,cases=[c for c,_ in planned]))
        dest=out/label
        _execute_committed(planned,policy,cfg,freeze,"A",route,policy_path,model,binary,
            adapter if modelname=="query" else None,dest,sample_rss=True)
        meta=json.loads((dest/"execution.json").read_text())
        require(meta["transcript_sha256"]==file_sha(dest/"private-transcripts.jsonl") and meta["sampled_rss_sha256"]==file_sha(dest/"sampled-rss.jsonl"),"transcript integrity")
        rows=[json.loads(s) for s in (dest/"private-transcripts.jsonl").read_text().splitlines()]
        scored=[]
        for e,row,(case,turns) in zip(data,rows,planned,strict=True):
            validate_attempt(row,case,turns)
            scored.append(dict(e,**score(row,e["answer"]),elapsed_ms=row["elapsed_ms"]))
        results[label]=scored
        print(label,sum(x["correct"] for x in scored),"/24",flush=True)
    exact=stable(results["base_original"])==stable(results["repeat_base"])
    groups=sorted({e["group"] for e in data})
    pairs={}
    for m in ("base","query"):
        for before,after in (("original","clear"),("clear","logic")):
            a,b=results[m+"_"+before],results[m+"_"+after]
            pairs[m+"_"+before+"_to_"+after]={g:pair([x for x in a if x["group"]==g],[x for x in b if x["group"]==g]) for g in groups}
    for p in POLICIES:pairs["base_to_query_"+p]=pair(results["base_"+p],results["query_"+p])
    summary={label:dict(correct=sum(x["correct"] for x in rows),complete=sum(x["complete"] for x in rows),
        terminal_format=sum(x["terminal_format"] for x in rows),tokens=sum(x["tokens"] for x in rows),
        elapsed_ms=sum(x["elapsed_ms"] for x in rows)) for label,rows in results.items()}
    require(file_sha(model)==MODEL and file_sha(adapter)==ADAPTER,"model changed")
    (out/"report.json").write_text(json.dumps(dict(status="COMPLETE_PUBLIC_FORMAT_CONVERSE" if exact else "BLOCKED_REPLAY_DRIFT",
        repeat_exact=exact,source_report_sha256=SOURCE_REPORT,adapter_sha256=ADAPTER,model_sha256=MODEL,policies=POLICIES,
        summaries=summary,paired=pairs,results=results,official_ai_rating=None,production_approved=False,
        scope="24 public prompts (12 reused,12 fresh logic); fixed 256-token greedy native inference. Prompt intervention only, no neural training; no independent or historical FP32 comparability claim. All original strict scores preserved."),indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("repeat drift")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","model","binary","archive"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.model,a.binary,a.archive)
