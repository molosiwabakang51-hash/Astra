"""Public synthetic smoke for the actual private-runner execution core.

Not an assessment, not a private manifest, not independently authored.
No accuracy score or reviewer credits. Do not train on these smoke prompts.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from evaluate_acie_strategic_v2 import MODEL,manifest_digest
from evaluate_qwen_rationale_gguf import verified_export,EXPORT_GGUF_SHA
from run_acie_private_model_only import (_execute_committed,file_sha,private_plan,policy_ok,require)
from bind_acie_private_evidence import validate_attempt
from acie_private_adaptive import STRATEGY,adaptive_policy_ok,validate_trace

def run(out,model,binary,export):
    gguf,_=verified_export(export)
    require(file_sha(model)==MODEL and file_sha(gguf)==EXPORT_GGUF_SHA,"wrong smoke model or adapter")
    out.mkdir(parents=True,exist_ok=False)
    fixture=out/"public-fixture";fixture.mkdir()
    p=dict(system="Answer each question briefly and directly.",max_new_tokens=96,temperature=0.,
        top_k=1,top_p=1.,min_p=0.,seed=77891,enable_thinking=False,threads=4)
    policy=out/"public-policy.json";policy.write_text(json.dumps(p,sort_keys=True))
    require(policy_ok(p,4096),"invalid smoke policy")
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    results={}
    extended=["Remember the fictional warehouse code ORCHID. Repeat the code."]+[f"What is {i} plus 1? Answer briefly." for i in range(1,22)]+["The warehouse code is now LANTERN. Repeat the new code.","What is the current warehouse code?"]
    require(len(extended)==24,"invalid extended smoke")
    adaptive=dict(p,strategy=STRATEGY)
    adaptive_path=out/"public-adaptive-policy.json"
    adaptive_path.write_text(json.dumps(adaptive,sort_keys=True))
    require(adaptive_policy_ok(adaptive,4096),"invalid adaptive smoke policy")
    for route in ("unmodified","optimized","adaptive"):
        run_policy=adaptive if route=="adaptive" else p
        run_path=adaptive_path if route=="adaptive" else policy
        cases={}
        for i,turns in enumerate((["What is 2 plus 2?"],["My fictional codeword is MINT. Repeat it.","What codeword did I give you?"],extended)):
            ident=f"public-smoke-{route}-{i}"
            raw=json.dumps(dict(variant_id=ident,user_turns=turns,
                rubric="Public execution fixture only; no grading or credit.")).encode()
            (fixture/(ident+".json")).write_bytes(raw)
            cases[ident]=dict(variant_id=ident,family_id=f"public-smoke-{i}",dimension="context" if i else "mathematical",
                rubric_sha256=hashlib.sha256(raw).hexdigest())
        selected=private_plan(fixture,cases)
        cfg=dict(commit=commit,base_sha256=MODEL,adapter_sha256=None if route=="unmodified" else EXPORT_GGUF_SHA,
            policy_sha256=file_sha(run_path),runtime_sha256=file_sha(binary),context_tokens=4096,
            environment="host_cpu",device_label="public-ci",apk_sha256=None)
        commitment=manifest_digest(dict(public_smoke=True,route=route,cases=list(cases.values()),configuration=cfg))
        dest=out/route
        _execute_committed(selected,run_policy,cfg,commitment,"A",route,run_path,model,binary,
            None if route=="unmodified" else gguf,dest,sample_rss=True)
        rows=[json.loads(line) for line in (dest/"private-transcripts.jsonl").read_text().splitlines()]
        require(len(rows)==3,"missing smoke attempts")
        for row,(case,turns) in zip(rows,selected,strict=True):
            validate_attempt(validate_trace(row,run_policy,4096) if route=="adaptive" else row,case,turns)
        require(route=="adaptive" or all(r["outcome"]=="complete" and r["native_generated"] and not r["assisted"] for r in rows[:2]),
            "native smoke incomplete: "+str([(r["variant_id"],r["failure"],r["completed_turns"]) for r in rows]))
        require(route=="adaptive" or [r["completed_turns"] for r in rows[:2]]==[1,2],"multiturn smoke failure")
        meta=json.loads((dest/"execution.json").read_text())
        require(meta["independent_rating"] is None and meta["transcript_sha256"]==file_sha(dest/"private-transcripts.jsonl"),"invalid evidence boundary")
        raw_lines=(dest/"private-transcripts.jsonl").read_bytes().splitlines(keepends=True)
        observations=[json.loads(line) for line in (dest/"sampled-rss.jsonl").read_text().splitlines()]
        require(meta["sampled_rss_sha256"]==file_sha(dest/"sampled-rss.jsonl") and len(observations)==len(raw_lines)==3,"missing resource sidecar")
        for row,line,obs in zip(rows,raw_lines,observations,strict=True):
            require(obs["variant_id"]==row["variant_id"] and obs["line_sha256"]==hashlib.sha256(line).hexdigest(),"resource evidence mismatch")
            require(obs["status"]=="sampled" and obs["samples"]>=2 and obs["observed_peak_rss_bytes"]>0,"missing sampled RSS")
        results[route]=dict(sampled_rss_observations=observations,sampled_rss_sha256=meta["sampled_rss_sha256"],cases=3,expected_turns=27,completed_turns=sum(r["completed_turns"] for r in rows),extended_outcome=rows[2]["outcome"],extended_completed_turns=rows[2]["completed_turns"],extended_failure=rows[2]["failure"],generated_tokens=sum(x["tokens"] for row in rows for x in row["outputs"]),
            total_elapsed_ms=sum(row["elapsed_ms"] for row in rows),transcript_sha256=meta["transcript_sha256"],
            configuration=cfg)
        if route=="adaptive":
            traces=[t for row in rows for t in row["adaptive_trace"]]
            results[route].update(generation_calls=sum(t[k] is not None for t in traces for k in ("draft","revision")),total_generated_tokens=sum(t[k]["tokens"] for t in traces for k in ("draft","revision") if t[k] is not None),revision_triggers=sum(t["trigger"] is not None for t in traces),revision_failures=sum(t["error"]=="revision_failure" for t in traces),selected_revisions=sum(t["selected"]=="revision" for t in traces))
    report=dict(status="COMPLETE_PUBLIC_NATIVE_EXECUTION_SMOKE",routes=results,independent_rating=None,production_approved=False,
        scope="Three public synthetic cases per route across original, optimized and adaptive, including one 24-turn dialogue with actual prior generated responses. Extended failures preserved, not counted as complete. Real native transport only, not correctness grading, private assessment or Android. RSS observations are single-server sampled lower bounds only.")
    (out/"smoke-report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("output","model","binary","export"):a.add_argument(n,type=Path)
    p=a.parse_args();run(p.output,p.model,p.binary,p.export)
