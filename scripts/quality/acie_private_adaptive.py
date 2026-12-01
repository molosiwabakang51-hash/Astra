"""Private Route C: bounded, label-free intrinsic revision on pinned native Qwen3.

Only the committed user turns are visible to the controller. Drafts and
revisions remain local, and every attempted turn retains a selection trace.
This is experimental adaptive inference, not independent answer verification.
"""
import time
from run_acie_private_model_only import policy_ok,response,require,POLICY_KEYS
from qwen_selective_revision import complete,safe_draft,duplicate_line,revision_messages

STRATEGY="bounded-intrinsic-revision-v1"
RECOVERY_STRATEGY="bounded-unhealthy-recovery-v1"
STRATEGIES=(STRATEGY,RECOVERY_STRATEGY)
TRACE_KEYS={"draft","revision","trigger","selected","error"}
OUTPUT_KEYS={"text","tokens","stop","truncated","elapsed_ms"}

def adaptive_policy_ok(p,context):
    return (isinstance(p,dict) and set(p) in (POLICY_KEYS|{"strategy"},POLICY_KEYS|{"strategy","native_profile"}) and p["strategy"] in STRATEGIES
        and policy_ok({k:v for k,v in p.items() if k!="strategy"},context)
        and p["enable_thinking"] is False and p["temperature"]==0 and p["top_k"]==1
        and p["top_p"]==1 and p["min_p"]==0 and p["max_new_tokens"] in (96,256))

def healthy(row):
    return row is not None and complete(row) and safe_draft(row["text"]) and not duplicate_line(row["text"])

def trigger(row,cap,strategy=STRATEGY):
    require(strategy in STRATEGIES,"unknown adaptive strategy")
    if not complete(row):return "incomplete"
    if not safe_draft(row["text"]):return "control_marker"
    if duplicate_line(row["text"]):return "duplicate_line"
    if strategy==STRATEGY and row["tokens"]>=cap//2:return "long_draft"
    return None

def select(draft,revision):
    if healthy(revision):return "revision"
    if healthy(draft):return "draft"
    # An incomplete response is preserved as a failed final attempt. Never
    # present a control-marked or repeated EOS response as a successful answer.
    for name,row in (("revision",revision),("draft",draft)):
        if row is not None and not complete(row):return name
    return None

def generate(request,messages,p,context,cap,seed):
    text=request("/apply-template",{"messages":[dict(m) for m in messages],
        "chat_template_kwargs":{"enable_thinking":False}}).get("prompt")
    require(isinstance(text,str) and 0<len(text)<=262144 and text.rstrip().endswith("<think>\n\n</think>"),"template failure")
    tokens=request("/tokenize",{"content":text,"add_special":False,"parse_special":True}).get("tokens")
    require(isinstance(tokens,list) and tokens and all(type(t) is int and t>=0 for t in tokens) and len(tokens)+cap<=context,"context budget exhausted")
    payload=dict(prompt=tokens,n_predict=cap,temperature=p["temperature"],top_k=p["top_k"],top_p=p["top_p"],min_p=p["min_p"],
        repeat_penalty=1.,presence_penalty=0.,frequency_penalty=0.,seed=seed,cache_prompt=False,stream=False,ignore_eos=False,
        lora=[{"id":0,"scale":1.}])
    before=time.monotonic()
    row=response(request("/completion",payload),dict(p,max_new_tokens=cap))
    require(row["tokens"]<=cap,"native budget exceeded")
    row["elapsed_ms"]=round((time.monotonic()-before)*1000)
    return row

def execute_case(request,case,turns,p,context,scale):
    require(adaptive_policy_ok(p,context) and scale==1.,"invalid adaptive route")
    messages=[{"role":"system","content":p["system"]}]
    traces=[];outputs=[];failure=None;start=time.monotonic()
    cap=p["max_new_tokens"]//4
    for i,user in enumerate(turns):
        messages.append({"role":"user","content":user})
        t=dict(draft=None,revision=None,trigger=None,selected=None,error=None)
        seed=(p["seed"]+i)%(2**31)
        try:
            t["draft"]=generate(request,messages,p,context,cap,seed)
        except (ValueError,TypeError,KeyError,OSError,RuntimeError):
            t["error"]="draft_failure";traces.append(t);failure="native_or_context_failure";break
        t["trigger"]=trigger(t["draft"],cap,p["strategy"])
        if t["trigger"] is not None:
            try:
                # Unhealthy EOS text (including repeated lines) must not
                # become authoritative history in the revision prompt.
                if healthy(t["draft"]):rev=revision_messages(messages,t["draft"])
                else:rev=revision_messages(messages,dict(t["draft"],stop="limit"))
                t["revision"]=generate(request,rev,p,context,p["max_new_tokens"]-cap,seed)
            except (ValueError,TypeError,KeyError,OSError,RuntimeError):
                t["error"]="revision_failure"
        t["selected"]=select(t["draft"],t["revision"]);traces.append(t)
        if t["selected"] is None:
            failure="native_or_context_failure";break
        row=t[t["selected"]];outputs.append(row)
        if not complete(row):failure="incomplete_generation";break
        messages.append({"role":"assistant","content":row["text"]})
    return dict(case,outputs=outputs,adaptive_trace=traces,outcome="failed" if failure else "complete",failure=failure,
        elapsed_ms=round((time.monotonic()-start)*1000),native_generated=bool(outputs),assisted=False,
        expected_turns=len(turns),completed_turns=sum(complete(x) for x in outputs))

def validate_trace(row,p,context):
    require(adaptive_policy_ok(p,context),"invalid frozen adaptive policy")
    traces=row.get("adaptive_trace");outputs=row.get("outputs")
    require(isinstance(traces,list) and isinstance(outputs,list) and 1<=len(traces)<=row["expected_turns"],"missing adaptive traces")
    cap=p["max_new_tokens"]//4;selected=[];elapsed=0;failure=None
    for i,t in enumerate(traces):
        require(isinstance(t,dict) and set(t)==TRACE_KEYS,"invalid adaptive trace")
        for key,limit in (("draft",cap),("revision",p["max_new_tokens"]-cap)):
            x=t[key]
            if x is None:continue
            require(isinstance(x,dict) and set(x)==OUTPUT_KEYS and isinstance(x["text"],str) and len(x["text"])<=1000000
                and type(x["tokens"]) is int and 0<=x["tokens"]<=limit and type(x["elapsed_ms"]) is int and x["elapsed_ms"]>=0
                and x["stop"] in ("eos","word","limit") and type(x["truncated"]) is bool,"invalid adaptive generation")
            elapsed+=x["elapsed_ms"]
        d,r=t["draft"],t["revision"]
        if d is None:
            require(r is None and t["trigger"] is None and t["selected"] is None and t["error"]=="draft_failure","invalid draft failure")
            failure="native_or_context_failure"
        else:
            expected=trigger(d,cap,p["strategy"])
            require(t["trigger"]==expected,"adaptive trigger mismatch")
            if expected is None:require(r is None and t["error"] is None,"unexpected revision")
            else:require((r is not None and t["error"] is None) or (r is None and t["error"]=="revision_failure"),"missing revision evidence")
            choice=select(d,r)
            require(t["selected"]==choice,"adaptive selection mismatch")
            if choice is None:failure="native_or_context_failure"
            else:
                selected.append(t[choice])
                if not complete(t[choice]):failure="incomplete_generation"
        if failure:require(i==len(traces)-1,"continued after adaptive failure")
    require(selected==outputs and row["failure"]==failure and elapsed<=row["elapsed_ms"]+2*len(traces),"adaptive trace/output mismatch")
    require((failure is None and len(traces)==row["expected_turns"] and row["outcome"]=="complete") or
        (failure is not None and row["outcome"]=="failed"),"adaptive trace outcome mismatch")
    return {k:v for k,v in row.items() if k!="adaptive_trace"}
