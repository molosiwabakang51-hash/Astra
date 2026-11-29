"""Live conversational state reasoning, public development only.

No expected answers or synthetic assistant replies are supplied at inference.
Two forms per scenario; the oracle is a replay of explicit user mutations.
"""
from dataclasses import dataclass,asdict
import hashlib,json
from qwen_rationale_curriculum import grade
from evaluate_qwen_rationale_gguf import completion_payload
from run_acie_private_model_only import response

SYSTEM=("Use the user's latest corrections, retaining unrelated information. "
        "Do not treat your own earlier answers as evidence. Use UNKNOWN when the "
        "requested result cannot be determined. End each response with Answer: VALUE.")
CAP=128
CONTEXT=4096

@dataclass(frozen=True)
class Step:
    edits:tuple
    operation:str
    keys:tuple
@dataclass(frozen=True)
class Scenario:
    ident:str
    domain:str
    form:int
    users:tuple
    expected:tuple

def oracle(steps):
    state={};out=[]
    for step in steps:
        for k,v in step.edits:
            if v is None:state.pop(k,None)
            elif type(v) is int:state[k]=v
            else:raise ValueError("Bad fact")
        if not step.keys or any(k not in state for k in step.keys):
            out.append("UNKNOWN");continue
        values=[state[k] for k in step.keys]
        if step.operation=="read" and len(values)==1:answer=values[0]
        elif step.operation=="sum":answer=sum(values)
        elif step.operation=="difference" and len(values)==2:answer=values[0]-values[1]
        elif step.operation=="higher" and len(values)==2:
            answer=step.keys[values.index(max(values))] if values[0]!=values[1] else "TIE"
        else:raise ValueError("Bad query")
        out.append(str(answer))
    return tuple(out)

def render(step,unit,form,first):
    clauses=[]
    if first:
        clauses.append(f"We are tracking {unit}. Values are integers. Later corrections replace the old value, not add to it." if form==0 else
            f"Maintain a current record of {unit}. A revised entry supersedes the previous entry. An erased entry is unknown, not zero.")
    for k,v in (step.edits if form==0 else tuple(reversed(step.edits))):
        if v is None:clauses.append(f"Remove {k}'s entry; its value is now unknown." if form==0 else f"Erase the value recorded for {k}.")
        else:clauses.append(f"Set {k} to {v}." if form==0 else f"The current value for {k} is {v}.")
    a=step.keys
    if step.operation=="read":question=f"What is the current value of {a[0]}?" if form==0 else f"Report the latest recorded value for {a[0]}."
    elif step.operation=="sum":question=f"What is the combined total for {' and '.join(a)}?" if form==0 else f"Add the latest values for {', '.join(a)}."
    elif step.operation=="difference":question=f"What is {a[0]}'s current value minus {a[1]}'s?" if form==0 else f"Subtract the value for {a[1]} from that for {a[0]}."
    elif step.operation=="higher":question=f"Which has the higher value, {a[0]} or {a[1]}? Use TIE if equal." if form==0 else f"Name the larger-valued entry between {a[0]} and {a[1]}, or TIE if they match."
    else:raise ValueError("Bad operation")
    return " ".join(clauses+[question])

def suite():
    S=Step
    raw=(
        ("stock","crate counts", (S((("MIRA",18),("TALO",7)),"sum",("MIRA","TALO")),
          S((("MIRA",11),),"difference",("MIRA","TALO")),S((("TALO",15),),"higher",("MIRA","TALO")),S((),"sum",("MIRA","TALO")))),
        ("allocation","assigned credits",(S((("VELA",32),("NORI",14)),"difference",("VELA","NORI")),
          S((("NORI",None),),"sum",("VELA","NORI")),S((("VELA",20),),"read",("VELA",)),S((("NORI",9),),"sum",("VELA","NORI")))),
        ("schedule","minutes available",(S((("ORIN",41),("PAX",25)),"higher",("ORIN","PAX")),
          S((("ORIN",25),),"higher",("ORIN","PAX")),S((("PAX",None),),"difference",("ORIN","PAX")),S((),"read",("ORIN",)))),
        ("budget","remaining budget units",(S((("LUMA",90),("SETH",35)),"sum",("LUMA","SETH")),
          S((("LUMA",12),("SETH",40)),"difference",("LUMA","SETH")),S((("LUMA",None),),"read",("LUMA",)),S((),"read",("SETH",)))),
        ("scores","signed score changes",(S((("ARCO",-8),("DENA",12)),"sum",("ARCO","DENA")),
          S((("DENA",-3),),"difference",("ARCO","DENA")),S((("ARCO",0),),"higher",("ARCO","DENA")),S((),"sum",("ARCO","DENA")))),
        ("measure","instrument readings",(S((("KILO",16),("JUNO",24),("RHEA",9)),"sum",("KILO","JUNO","RHEA")),
          S((("JUNO",8),),"sum",("KILO","JUNO","RHEA")),S((("RHEA",None),),"sum",("KILO","JUNO","RHEA")),S((),"difference",("KILO","JUNO")))),
        ("assignment","resource quotas",(S((("FARO",0),("ZENO",13)),"read",("FARO",)),
          S((("ZENO",0),),"higher",("FARO","ZENO")),S((("FARO",None),),"sum",("FARO","ZENO")),S((("FARO",17),),"higher",("FARO","ZENO")))),
        ("transport","route capacities",(S((("BEX",27),("CETO",19),("DAX",3)),"difference",("BEX","CETO")),
          S((("BEX",4),),"sum",("BEX","CETO","DAX")),S((("DAX",17),),"higher",("BEX","DAX")),S((("CETO",None),),"read",("CETO",))))
    )
    rows=[]
    for ident,unit,steps in raw:
        expected=oracle(steps)
        for form in (0,1):
            rows.append(Scenario(ident,unit,form,tuple(render(s,unit,form,i==0) for i,s in enumerate(steps)),expected))
    if len(rows)!=16 or len({r.users for r in rows})!=16:raise RuntimeError("Duplicate scenarios")
    return tuple(rows)

def digest(cases):
    return hashlib.sha256(json.dumps([asdict(c) for c in cases],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def safe(text):
    return bool(text.strip()) and not any(k in text for k in ("<|im_start|>","<|im_end|>","<|endoftext|>","<think>","</think>"))

def history(users,outputs,mode):
    if mode not in ("live","user_record") or len(users)!=len(outputs)+1 or not users:raise ValueError("Bad history")
    messages=[dict(role="system",content=SYSTEM)]
    if mode=="user_record":
        content="Earlier user messages are context only; answer only the latest request.\n"
        content+="\n".join(f"User message {i+1}: {u}" for i,u in enumerate(users[:-1]))
        messages.append(dict(role="user",content=content+"\nLatest user request: "+users[-1] if outputs else users[-1]))
    else:
        for u,o in zip(users[:-1],outputs,strict=True):
            if not safe(o):raise ValueError("Unsafe assistant history")
            messages.extend((dict(role="user",content=u),dict(role="assistant",content=o)))
        messages.append(dict(role="user",content=users[-1]))
    return messages

def execute(request,tokenize,users,mode,scale,seed):
    """Only user text and actual earlier assistant responses reach the model."""
    import time
    outputs=[];rows=[];failed=False
    for i,u in enumerate(users):
        if failed:
            rows.append(dict(turn=i,attempted=False,complete=False,text="",tokens=0,input_tokens=0,elapsed_ms=0,stop="not_attempted"))
            continue
        messages=history(users[:i+1],outputs,mode)
        prefix=tokenize(messages)
        if not isinstance(prefix,list) or not prefix or len(prefix)+CAP>CONTEXT:raise ValueError("Context limit")
        payload=completion_payload(prefix,seed+i,scale);payload["n_predict"]=CAP
        start=time.monotonic()
        raw=request("/completion",payload)
        result=response(raw,dict(max_new_tokens=CAP,temperature=0.,top_k=1,top_p=1.,min_p=0.))
        elapsed=round((time.monotonic()-start)*1000)
        if result["tokens"]>CAP:raise ValueError("Decode budget exceeded")
        complete=result["stop"]=="eos" and not result["truncated"] and safe(result["text"])
        rows.append(dict(turn=i,attempted=True,complete=complete,input_tokens=len(prefix),
            prompt_sha256=hashlib.sha256(json.dumps(prefix,separators=(",",":")).encode()).hexdigest(),
            elapsed_ms=elapsed,**result))
        if complete:outputs.append(result["text"])
        else:failed=True
    return rows

def score(rows,case):
    if len(rows)!=len(case.expected) or [r["turn"] for r in rows]!=list(range(len(rows))):raise ValueError("Incomplete scenario")
    scored=[]
    for row,expected in zip(rows,case.expected,strict=True):
        ok,terminal=grade(row["text"],expected)
        scored.append(dict(row,expected=expected,correct=row["complete"] and ok,terminal_format=row["complete"] and terminal))
    return dict(ident=case.ident,form=case.form,domain=case.domain,turns=scored)

def summary(rows):
    if len(rows)!=16 or len({(r["ident"],r["form"]) for r in rows})!=16:raise ValueError("Incomplete suite")
    turns=[t for r in rows for t in r["turns"]]
    if len(turns)!=64:raise ValueError("Incomplete turns")
    byturn={str(i+1):dict(correct=sum(r["turns"][i]["correct"] for r in rows),attempted=sum(r["turns"][i]["attempted"] for r in rows)) for i in range(4)}
    return dict(correct=sum(t["correct"] for t in turns),attempted=sum(t["attempted"] for t in turns),
        complete=sum(t["complete"] for t in turns),all_four_correct=sum(all(t["correct"] for t in r["turns"]) for r in rows),
        both_forms_all_correct=sum(all(t["correct"] for r in rows if r["ident"]==i for t in r["turns"]) for i in {r["ident"] for r in rows}),
        unknown_correct=sum(t["expected"]=="UNKNOWN" and t["correct"] for t in turns),
        unknown_total=sum(t["expected"]=="UNKNOWN" for t in turns),
        recovery=sum(not r["turns"][i-1]["correct"] and r["turns"][i]["correct"] for r in rows for i in range(1,4)),
        tokens=sum(t["tokens"] for t in turns),input_tokens=sum(t["input_tokens"] for t in turns),
        elapsed_ms=sum(t["elapsed_ms"] for t in turns),by_turn=byturn)

def paired(a,b):
    keys=lambda r:(r["ident"],r["form"],[t["expected"] for t in r["turns"]])
    if [keys(r) for r in a]!=[keys(r) for r in b]:raise ValueError("Unmatched dialogue")
    aa=[t["correct"] for r in a for t in r["turns"]];bb=[t["correct"] for r in b for t in r["turns"]]
    return dict(gains=sum(not x and y for x,y in zip(aa,bb)),losses=sum(x and not y for x,y in zip(aa,bb)))
