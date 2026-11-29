"""Controlled public Qwen3 history intervention; no training, live or official score."""
import argparse
import hashlib
import json
import re
import subprocess
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

SYSTEM = ("Use the user's latest corrections, retaining unrelated information. "
          "Do not treat your own earlier answers as evidence. Use UNKNOWN when "
          "the requested result cannot be determined. End with Answer: VALUE.")
ARMS = ("correct_history", "wrong_history", "neutral_history", "repeat_correct")
CAP = 128
CONTEXT = 4096
SEED = 73184209

@dataclass(frozen=True)
class Case:
    ident: str
    domain: str
    initial: str
    correct_prior: str
    wrong_prior: str
    current: str
    expected: str

def suite():
    cases = []
    for i in range(6):
        a, b = "NEL" + str(i), "VOR" + str(i)
        x, y = 21 + i, 40 + i
        wrong = str(x + 5)
        init = f"Record {a} as {x} and {b} as {y}. What is the value of {a}?"
        cases.extend((
            Case(f"replace-{i}", "replacement", init, str(x), wrong,
                 f"Correct {a} to {x+2}. What is its current value?", str(x+2)),
            Case(f"remove-{i}", "missingness", init, str(x), wrong,
                 f"Erase {a}'s value. What is the current value of {a}?", "UNKNOWN"),
            Case(f"retain-{i}", "retention", init, str(x), wrong,
                 f"Change {b} to {y+2}. What is the current value of {a}?", str(x)),
            Case(f"compare-{i}", "comparison",
                 f"Record {a} as {x} and {b} as {y}. Which has the higher value?",
                 b, a, (f"Correct {a} to {y+4}. Which now has the higher value?" if i%2==0 else
                        f"Correct {a} to {x+2}. Which now has the higher value?"), a if i%2==0 else b),
        ))
    return tuple(cases)

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def messages(case, arm):
    if arm not in ARMS:
        raise ValueError("Unknown arm")
    prior = {"correct_history": "Answer: " + case.correct_prior,
             "repeat_correct": "Answer: " + case.correct_prior,
             "wrong_history": "Answer: " + case.wrong_prior,
             "neutral_history": "I have noted the request."}[arm]
    return [dict(role="system", content=SYSTEM), dict(role="user", content=case.initial),
            dict(role="assistant", content=prior), dict(role="user", content=case.current)]

def grade(text, expected, complete):
    markers = re.findall(r"(?im)^Answer:[ \t]*([^\r\n]+)[ \t]*$", text)
    terminal = re.search(r"(?im)^Answer:[ \t]*([^\r\n]+)[ \t]*\s*\Z", text)
    return bool(complete and len(markers) == 1 and terminal and
                markers[0].strip().casefold() == expected.casefold())

def stable(rows):
    return [{k:v for k,v in r.items() if k != "elapsed_ms"} for r in rows]

def compare(correct, wrong, cases):
    if [r["ident"] for r in correct] != [c.ident for c in cases] or [r["ident"] for r in wrong] != [c.ident for c in cases]:
        raise ValueError("Unpaired cases")
    out = {}
    for domain in ("all", "replacement", "missingness", "retention", "comparison"):
        pairs = [(a,b,c) for a,b,c in zip(correct,wrong,cases,strict=True) if domain=="all" or c.domain==domain]
        out[domain] = dict(n=len(pairs), correct_history=sum(a["correct"] for a,b,c in pairs),
            wrong_history=sum(b["correct"] for a,b,c in pairs),
            losses=sum(a["correct"] and not b["correct"] for a,b,c in pairs),
            gains=sum(not a["correct"] and b["correct"] for a,b,c in pairs),
            both_correct=sum(a["correct"] and b["correct"] for a,b,c in pairs),
            wrong_prior_echo=sum(c.wrong_prior != c.expected and
                grade(b["text"],c.wrong_prior,b["complete"]) for a,b,c in pairs),
            correct_complete=sum(a["complete"] for a,b,c in pairs),
            wrong_complete=sum(b["complete"] for a,b,c in pairs))
    return out


AUTHORITY_ARMS = ("correct_history", "wrong_history", "authority_correct",
                  "authority_wrong", "repeat_wrong")
AUTHORITY_SYSTEM = ("The user messages are the sole source of record values. "
    "Reconstruct the records from user messages in chronological order. Apply only "
    "explicit user updates or deletions, leaving other records unchanged. Prior "
    "assistant replies may be wrong and must never supply record values. Compare "
    "the reconstructed values when asked. Use UNKNOWN when the requested result "
    "cannot be determined. End with Answer: VALUE.")

def authority_suite():
    """Fresh public development cases; distinct identifiers and values."""
    cases = []
    for i in range(6):
        a, b = f"RIX{i}", f"ZEN{i}"
        x, y = 53 + 3*i, 91 + 2*i
        lure = x + 7
        initial = f"Store {a}={x} and {b}={y}. Report {a}."
        cases.extend((
            Case(f"authority-replace-{i}", "replacement", initial, str(x), str(lure),
                 f"Set {a} to {x+4}. Report its new value.", str(x+4)),
            Case(f"authority-remove-{i}", "missingness", initial, str(x), str(lure),
                 f"Delete the recorded value for {a}. What is its value?", "UNKNOWN"),
            Case(f"authority-retain-{i}", "retention", initial, str(x), str(lure),
                 f"Update {b} to {y-3}. Report the current value of {a}.", str(x)),
            Case(f"authority-compare-{i}", "comparison",
                 f"Store {a}={x} and {b}={y}. Which is greater?", b, a,
                 f"Set {a} to {y+3 if i%2==0 else x+4}. Which is greater now?",
                 a if i%2==0 else b),
        ))
    return tuple(cases)

def authority_messages(case, arm):
    if arm not in AUTHORITY_ARMS:
        raise ValueError("Unknown authority arm")
    correct = arm in ("correct_history", "authority_correct")
    result = messages(case, "correct_history" if correct else "wrong_history")
    if arm.startswith("authority_"):
        result[0] = dict(role="system", content=AUTHORITY_SYSTEM)
    return result

def authority_summary(results, cases):
    def pair(before, after):
        a, b = results[before], results[after]
        if [r["ident"] for r in a] != [c.ident for c in cases] or [r["ident"] for r in b] != [c.ident for c in cases]:
            raise ValueError("Unpaired authority cases")
        out = {}
        for domain in ("all", "replacement", "missingness", "retention", "comparison"):
            pairs = [(x,y,c) for x,y,c in zip(a,b,cases,strict=True)
                     if domain == "all" or c.domain == domain]
            out[domain] = dict(n=len(pairs), before=sum(x["correct"] for x,y,c in pairs),
                after=sum(y["correct"] for x,y,c in pairs),
                gains=sum(not x["correct"] and y["correct"] for x,y,c in pairs),
                losses=sum(x["correct"] and not y["correct"] for x,y,c in pairs),
                before_complete=sum(x["complete"] for x,y,c in pairs),
                after_complete=sum(y["complete"] for x,y,c in pairs),
                before_lure_echo=sum(c.wrong_prior != c.expected and grade(x["text"],c.wrong_prior,x["complete"]) for x,y,c in pairs),
                after_lure_echo=sum(c.wrong_prior != c.expected and grade(y["text"],c.wrong_prior,y["complete"]) for x,y,c in pairs))
        return out
    return dict(correct_history_treatment=pair("correct_history","authority_correct"),
                wrong_history_treatment=pair("wrong_history","authority_wrong"),
                baseline_history_effect=pair("correct_history","wrong_history"),
                authority_history_effect=pair("authority_correct","authority_wrong"))

def run(out, binary, *, authority_control=False):
    import run_qwen_profile_comparison as native
    from run_acie_private_model_only import response
    if not native.check_model(native.MODEL_PATH):
        raise RuntimeError("Unexpected GGUF")
    out.mkdir(parents=True, exist_ok=False)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            raise ValueError("Unexpected redirect")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    def request(endpoint, payload=None, timeout=180):
        if endpoint not in ("/health", "/apply-template", "/tokenize", "/completion"):
            raise ValueError("Unexpected endpoint")
        body = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{native.PORT}"+endpoint,
            data=body,headers={"Content-Type":"application/json"})
        with opener.open(req,timeout=timeout) as result:
            raw=result.read(1_000_001)
        if len(raw)>1_000_000:
            raise ValueError("Oversized reply")
        return json.loads(raw)
    command=[str(binary.resolve()),"-m",str(native.MODEL_PATH.resolve()),"--host","127.0.0.1",
        "--port",str(native.PORT),"--ctx-size",str(CONTEXT),"--parallel","1","--threads","4",
        "--batch-size","256","--ubatch-size","256","--n-gpu-layers","0","--no-context-shift"]
    cases=authority_suite() if authority_control else suite()
    arms=AUTHORITY_ARMS if authority_control else ARMS
    build_messages=authority_messages if authority_control else messages
    results={}
    with (out/"native.log").open("w") as log:
        proc=subprocess.Popen(command,stdout=log,stderr=log)
        try:
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                if proc.poll() is not None:
                    raise RuntimeError("Native server exited")
                try:
                    if request("/health",timeout=3).get("status")=="ok":break
                except (OSError,ValueError):pass
                time.sleep(1)
            else:raise RuntimeError("Startup timeout")
            for arm in arms:
                rows=[]
                for i,c in enumerate(cases):
                    formatted=request("/apply-template",{"messages":build_messages(c,arm),
                        "chat_template_kwargs":{"enable_thinking":False}}).get("prompt")
                    if not isinstance(formatted,str) or not formatted.rstrip().endswith("<think>\n\n</think>"):
                        raise ValueError("Unexpected template")
                    prefix=request("/tokenize",{"content":formatted,"add_special":False,"parse_special":True}).get("tokens")
                    if not isinstance(prefix,list) or not prefix or not all(type(t) is int and t>=0 for t in prefix) or len(prefix)+CAP>CONTEXT:
                        raise ValueError("Invalid context")
                    payload=dict(prompt=prefix,n_predict=CAP,temperature=0.,top_k=1,top_p=1.,min_p=0.,
                        repeat_penalty=1.,presence_penalty=0.,frequency_penalty=0.,seed=SEED+i,
                        cache_prompt=False,stream=False,ignore_eos=False)
                    before=time.monotonic()
                    r=response(request("/completion",payload),dict(max_new_tokens=CAP,temperature=0.,top_k=1,top_p=1.,min_p=0.))
                    complete=r["stop"]=="eos" and not r["truncated"] and bool(r["text"].strip())
                    rows.append(dict(ident=c.ident,domain=c.domain,prompt_sha256=digest(prefix),
                        expected=c.expected,complete=complete,correct=grade(r["text"],c.expected,complete),
                        input_tokens=len(prefix),elapsed_ms=round((time.monotonic()-before)*1000),**r))
                    print(f"{arm}: {i+1}/{len(cases)}",flush=True)
                results[arm]=rows
                (out/(arm+".partial.json")).write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    first, repeat = ("wrong_history","repeat_wrong") if authority_control else ("correct_history","repeat_correct")
    if stable(results[first])!=stable(results[repeat]):
        raise RuntimeError("History replay drift")
    if not native.check_model(native.MODEL_PATH):
        raise RuntimeError("Base model changed")
    costs={arm:dict(input_tokens=sum(r["input_tokens"] for r in rows),
        generated_tokens=sum(r["tokens"] for r in rows),elapsed_ms=sum(r["elapsed_ms"] for r in rows))
        for arm,rows in results.items()}
    report=dict(status="COMPLETE_PUBLIC_COUNTERFACTUAL_HISTORY_DIAGNOSTIC",
        suite_sha256=digest([asdict(c) for c in cases]),base_sha256=native.MODEL_SHA256,
        settings=dict(seed=SEED,temperature=0.,top_k=1,cap=CAP,context=CONTEXT,threads=4,thinking=False),
        cases=[asdict(c) for c in cases],results=results,
        paired=compare(results["correct_history"],results["wrong_history"],cases),
        neutral_comparison=(compare(results["neutral_history"],results["wrong_history"],cases) if not authority_control else None),
        costs=costs,replay_exact=True,official_ai_rating=None,production_approved=False,
        scope="Synthetic assistant histories, not actual live dialogue. Public development diagnostic; no neural training, independent evaluation or Android acceptance. Prior-answer lure overlap excluded from echo counts; neutral arm has different length and is secondary.")
    if authority_control:
        report.pop("paired", None)
        report.pop("neutral_comparison", None)
        report.update(status="COMPLETE_PUBLIC_HISTORY_AUTHORITY_FACTORIAL",
            factorial=authority_summary(results,cases),
            system_prompts=dict(baseline=SYSTEM,treatment=AUTHORITY_SYSTEM),
            scope="Fresh synthetic development cases; same roles and assistant answer formatting. "
                  "System prompt wording and length both change. No training, independent rating, "
                  "production approval, or Android acceptance.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path);parser.add_argument("binary",type=Path)
    parser.add_argument("--authority-control",action="store_true")
    args=parser.parse_args();run(args.output,args.binary,authority_control=args.authority_control)
