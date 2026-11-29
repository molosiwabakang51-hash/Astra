"""Bounded intrinsic self-revision; no labels, tools or external verifier.

The trigger uses only completion health and length, not correctness. It is a
fixed engineering hypothesis, not a calibrated uncertainty estimator.
"""
from run_acie_private_model_only import response
from evaluate_qwen_rationale_gguf import completion_payload

CHECK=("Re-examine the original question and its explicit constraints. Consider an "
       "alternative interpretation or counterexample before settling on the answer. "
       "Correct any actual error; otherwise retain the answer. Follow the original "
       "system instruction and requested response format.")

def complete(row):
    return row["stop"]=="eos" and not row["truncated"] and bool(row["text"].strip())

def duplicate_line(text):
    lines=[" ".join(x.split()).casefold() for x in text.splitlines() if x.strip()]
    return any(a==b for a,b in zip(lines,lines[1:]))

def safe_draft(text):
    return not any(x in text for x in ("<|im_start|>","<|im_end|>","<|endoftext|>","<think>","</think>"))

def reason(row,short):
    if not complete(row):return "incomplete"
    if not safe_draft(row["text"]):return "control_marker"
    if duplicate_line(row["text"]):return "duplicate_line"
    if row["tokens"]>=short//2:return "long_draft"
    return None

def revision_messages(messages,draft):
    if (not isinstance(messages,list) or not messages or messages[0]["role"]!="system" or messages[-1]["role"]!="user"):
        raise ValueError("Invalid original conversation")
    result=[dict(x) for x in messages]
    if complete(draft) and safe_draft(draft["text"]):
        result.extend(({"role":"assistant","content":draft["text"]},{"role":"user","content":CHECK}))
    else:
        # Never place an incomplete or control-marked draft into the chat history.
        result[-1]["content"]+="\n\n"+CHECK
    return result

def generate(request,prefix,cap,seed):
    import time
    if type(cap) is not int or not 1<=cap<=256 or not isinstance(prefix,list) or not prefix or len(prefix)+cap>4096:
        raise ValueError("Invalid generation budget")
    payload=completion_payload(prefix,seed,1.)
    payload["n_predict"]=cap
    start=time.monotonic()
    raw=request("/completion",payload)
    p=dict(max_new_tokens=cap,temperature=0.,top_k=1,top_p=1.,min_p=0.)
    row=response(raw,p)
    if row["tokens"]>cap:raise ValueError("Native generation exceeded requested cap")
    row["elapsed_ms"]=round((time.monotonic()-start)*1000)
    return row

def execute(request,tokenize,messages,prefix,total,seed):
    """A single fixed-budget policy; the evaluator is strictly downstream."""
    if type(total) is not int or total not in (96,256):
        raise ValueError("Unsupported budget")
    short=total//4
    draft=generate(request,prefix,short,seed)
    trigger=reason(draft,short)
    revision=None
    chosen=draft
    selected="draft"
    if trigger is not None:
        # Count actual generated draft tokens, not just its cap. The sum of
        # generation limits cannot exceed the fixed direct budget.
        remaining=total-draft["tokens"]
        # Do not grant a longer revision than the predeclared 3/4 allocation.
        cap=min(total-short,remaining)
        rp=tokenize(revision_messages(messages,draft))
        revision=generate(request,rp,cap,seed)
        if complete(revision) and safe_draft(revision["text"]) and not duplicate_line(revision["text"]):
            chosen=revision;selected="revision"
        elif not complete(draft):
            chosen=revision;selected="failed_revision"
    attempts=[draft]+([revision] if revision is not None else [])
    tokens=sum(x["tokens"] for x in attempts)
    if tokens>total:raise RuntimeError("Exceeded total decode budget")
    return dict(draft=draft,revision=revision,chosen=dict(chosen),selected=selected,trigger=trigger,
        total_generated_tokens=tokens,total_elapsed_ms=sum(x["elapsed_ms"] for x in attempts),
        generation_calls=len(attempts),budget=total)
