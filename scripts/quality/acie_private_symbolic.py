"""Route D experimental native calculator assistance, exact production Kotlin bridge.

No reference answers or unrestricted tool execution. Plan arithmetic from
current user text only; exact evaluation does not validate semantics.
"""
import re,time,subprocess
from run_acie_private_model_only import require
from acie_private_adaptive import adaptive_policy_ok,generate,healthy,complete,OUTPUT_KEYS,STRATEGY
from run_qwen_calculator_probe import bridge

SYMBOLIC="bounded-calculator-v1"
TRACE={"plan","decision","computed","final","error"}
NUMBER=re.compile(r"(?<![\w.])\d{1,9}(?:\.\d{1,4})?(?![\w.]|\.\d)")

def policy_ok(p,context):
    from evaluate_acie_strategic_v2 import matches,HEX
    if not isinstance(p,dict) or p.get("strategy")!=SYMBOLIC or not matches(HEX,p.get("bridge_sha256")):return False
    q={k:v for k,v in p.items() if k!="bridge_sha256"};q["strategy"]=STRATEGY
    return adaptive_policy_ok(q,context)

def eligible(question):
    return 0<len(question)<=650 and len(NUMBER.findall(question))>=2

def decision(invoke,question,plan):
    if not eligible(question):return "skip",None,None
    if plan is None:return "plan_failure",None,None
    if not healthy(plan):return "plan_incomplete",None,None
    if plan["text"].strip()=="NONE":return "none",None,None
    result=invoke("evaluate",question,plan["text"])
    if result is None:return "rejected",None,None
    value,prompt=result
    require(isinstance(value,str) and re.fullmatch(r"[+-]?[0-9]{1,40}(?:\.[0-9]{1,12})?",value) is not None and isinstance(prompt,str) and 0<len(prompt)<=8192,"invalid bridge result")
    return "accepted",value,prompt

def replace_question(messages,text):
    return [dict(x) for x in messages[:-1]]+[dict(role="user",content=text)]

def execute_case(request,case,turns,p,context,scale,invoke):
    require(policy_ok(p,context) and scale==1.,"invalid symbolic route")
    messages=[dict(role="system",content=p["system"])]
    outputs=[];traces=[];failure=None;start=time.monotonic();assisted=False
    budget=p["max_new_tokens"];short=budget//4
    for i,user in enumerate(turns):
        messages.append(dict(role="user",content=user))
        t=dict(plan=None,decision="skip",computed=None,final=None,error=None)
        seed=(p["seed"]+i)%(2**31)
        cap=budget;prompt=messages
        if eligible(user):
            cap=budget-short
            try:
                plan_prompt=invoke("plan",user)
                require(isinstance(plan_prompt,str) and 0<len(plan_prompt)<=8192,"invalid planning prompt")
                t["plan"]=generate(request,[messages[0],dict(role="user",content=plan_prompt)],p,context,short,seed)
                t["decision"],t["computed"],synthesis=decision(invoke,user,t["plan"])
                if t["decision"]=="accepted":
                    assisted=True
                    prompt=replace_question(messages,synthesis)
            except (ValueError,TypeError,KeyError,OSError,RuntimeError):
                # A bridge error must not silently masquerade as a rejection.
                t["decision"]="bridge_or_plan_failure";t["computed"]=None;t["error"]="bridge_or_plan_failure"
                traces.append(t);failure="native_or_context_failure";break
        try:
            t["final"]=generate(request,prompt,p,context,cap,seed)
        except (ValueError,TypeError,KeyError,OSError,RuntimeError):
            t["error"]="final_failure";traces.append(t);failure="native_or_context_failure";break
        traces.append(t)
        row=t["final"]
        if complete(row) and not healthy(row):
            # Preserve the raw unsafe result only in the trace; do not append it.
            failure="native_or_context_failure";break
        outputs.append(row)
        if not complete(row):failure="incomplete_generation";break
        messages.append(dict(role="assistant",content=row["text"]))
    return dict(case,outputs=outputs,symbolic_trace=traces,outcome="failed" if failure else "complete",failure=failure,
        elapsed_ms=round((time.monotonic()-start)*1000),native_generated=bool(outputs),assisted=assisted,
        expected_turns=len(turns),completed_turns=sum(complete(x) for x in outputs))

def validate_trace(row,turns,p,context,invoke):
    require(policy_ok(p,context),"invalid frozen symbolic policy")
    traces=row.get("symbolic_trace");outputs=row.get("outputs")
    require(isinstance(traces,list) and isinstance(outputs,list) and 1<=len(traces)<=len(turns),"missing symbolic traces")
    budget=p["max_new_tokens"];short=budget//4;selected=[];assisted=False;failure=None;elapsed=0
    for i,t in enumerate(traces):
        require(isinstance(t,dict) and set(t)==TRACE,"invalid symbolic trace")
        user=turns[i];active=eligible(user)
        for k,cap in (("plan",short),("final",budget-short if active else budget)):
            x=t[k]
            if x is None:continue
            require(isinstance(x,dict) and set(x)==OUTPUT_KEYS and isinstance(x["text"],str) and len(x["text"])<=1000000
                and type(x["tokens"]) is int and 0<=x["tokens"]<=cap and type(x["elapsed_ms"]) is int and x["elapsed_ms"]>=0
                and x["stop"] in ("eos","word","limit") and type(x["truncated"]) is bool,"invalid symbolic generation")
            elapsed+=x["elapsed_ms"]
        if t["error"]=="bridge_or_plan_failure":
            require(active and t["decision"]=="bridge_or_plan_failure" and t["computed"] is None and t["final"] is None,"invalid planning failure")
            failure="native_or_context_failure"
        else:
            require((active and t["plan"] is not None) or (not active and t["plan"] is None),"unexpected planning attempt")
            d,value,_=decision(invoke,user,t["plan"])
            require(t["decision"]==d and t["computed"]==value,"tool evaluation mismatch")
            assisted|=d=="accepted"
            if t["final"] is None:
                require(t["error"]=="final_failure","missing final response")
                failure="native_or_context_failure"
            else:
                require(t["error"] is None,"unexpected tool error")
                if complete(t["final"]) and not healthy(t["final"]):failure="native_or_context_failure"
                else:
                    selected.append(t["final"])
                    if not complete(t["final"]):failure="incomplete_generation"
        if failure:require(i==len(traces)-1,"continued after symbolic failure")
    require(selected==outputs and row["assisted"] is assisted and row["failure"]==failure and elapsed<=row["elapsed_ms"]+2*len(traces),"symbolic trace/output mismatch")
    require((failure is None and len(traces)==len(turns) and row["outcome"]=="complete") or (failure is not None and row["outcome"]=="failed"),"symbolic outcome mismatch")
    return {k:v for k,v in row.items() if k!="symbolic_trace"}

def local_bridge(jar,expected):
    from run_acie_private_model_only import file_sha
    require(jar is not None and jar.is_file() and not jar.is_symlink() and file_sha(jar)==expected,"calculator bridge identity mismatch")
    def invoke(operation,question,proposal=None):
        require(operation in ("plan","evaluate"),"unsupported tool")
        try:return bridge(jar,operation,question,proposal)
        except (subprocess.SubprocessError,UnicodeError,ValueError,OSError):
            raise RuntimeError("local calculator bridge failure") from None
    return invoke
