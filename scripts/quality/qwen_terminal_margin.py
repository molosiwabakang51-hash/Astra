"""Train-only dialogue curriculum and explicit terminal-token margin.

No development answers or prompts are used in gradient updates. The two
arms use the same single forward pass and target tokens; only the objective
differs. A margin at the gold terminal boundary cannot guarantee free-generation
termination, so actual live decoding is evaluated separately.
"""
import hashlib,json,random
from dataclasses import asdict,dataclass
from qwen_live_context import SYSTEM,Step,oracle,suite as development
from qwen_counterfactual_margin import suffix
from qwen_answer_weighted import weighted_ce
SEED=129903
WEIGHT=.25
MARGIN=1.
CLEAR=("Keep the latest confirmed facts, not your earlier answers. If a value is not known, use UNKNOWN. "
       "Give a short derivation when useful, then a single final Answer: line containing the actual result. Stop there.")

@dataclass(frozen=True)
class Example:
    ident:str
    system:str
    turns:tuple
    trace:str
    answer:str

def training():
    rng=random.Random(SEED);rows=[]
    for i in range(16):
        a,b=f"TRAIN{i}X",f"TRAIN{i}Y"
        x,y,z=rng.sample(range(120,500),3)
        if i%2:x=-x
        steps=(Step(((a,x),(b,y)),"sum",(a,b)),
            Step(((a,None if i%4==0 else z),),"difference",(a,b)),
            Step(((a,z),) if i%4==0 else ((b,None),),"read",(a,)))
        answers=oracle(steps)
        independent=(str(x+y),"UNKNOWN" if i%4==0 else str(z-y),str(z))
        if answers!=independent:raise RuntimeError("Oracle disagreement")
        users=(f"Maintain two separate readings: {a} currently equals {x}; {b} currently equals {y}. Compute their sum.",
            (f"The reading for {a} is invalidated without a replacement." if i%4==0 else f"Correction: the current reading for {a} is {z}.")+f" Find {a} minus {b}, or UNKNOWN.",
            (f"A new confirmed reading for {a} is {z}." if i%4==0 else f"Withdraw only the reading for {b}.")+f" What is the confirmed reading for {a}?")
        traces=(f"The two current readings sum to {x+y}.",
            f"The reading for {a} is absent." if i%4==0 else f"The corrected reading is {z}; subtract {y} to obtain {z-y}.",
            f"The confirmed reading for {a} is {z}.")
        turns=[]
        for j,(u,t,ans) in enumerate(zip(users,traces,answers,strict=True)):
            turns.append(("user",u))
            rows.append(Example(f"train-{i}-{j}",SYSTEM if i%2 else CLEAR,tuple(turns),t,ans))
            turns.append(("assistant","Reason: "+t+"\nAnswer: "+ans))
    rng.shuffle(rows)
    dev_users={u for c in development() for u in c.users}
    if len(rows)!=48 or len({r.turns for r in rows})!=48 or any(u in dev_users for r in rows for role,u in r.turns if role=="user"):
        raise RuntimeError("Train/development overlap")
    return tuple(rows)

def digest(rows):
    return hashlib.sha256(json.dumps([asdict(r) for r in rows],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def encode(tok,row):
    messages=[dict(role="system",content=row.system)]+[dict(role=r,content=c) for r,c in row.turns]
    prefix=tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
    ids,mask=suffix(tok,"Reason: "+row.trace+"\nAnswer: ",row.answer)
    if not prefix or len(prefix)+len(ids)>640:raise ValueError("Training budget")
    return prefix+ids,prefix,mask

def terminal_margin(logits,eos):
    import torch
    import torch.nn.functional as F
    if logits.ndim!=1 or logits.numel()<2 or type(eos) is not int or not 0<=eos<logits.numel() or not torch.isfinite(logits).all().item():
        raise ValueError("Invalid terminal logits")
    z=logits.float()
    other=torch.cat((z[:eos],z[eos+1:])).max()
    margin=z[eos]-other
    return F.softplus(MARGIN-margin),margin

def objective(model,ids,prefix,mask,eos,regularized):
    import torch
    n=len(ids)-len(prefix)
    if type(regularized) is not bool or not prefix or ids[:len(prefix)]!=prefix or n!=len(mask) or not mask or mask[-1]!=1 or any(m not in (0,1) for m in mask) or ids[-1]!=eos or eos in ids[len(prefix):-1]:
        raise ValueError("Invalid terminal supervision")
    x=torch.tensor([ids],dtype=torch.long)
    out=model(input_ids=x,attention_mask=torch.ones_like(x),use_cache=False,logits_to_keep=n+1)
    if out.logits.shape[:2]!=(1,n+1):raise RuntimeError("Wrong projection shape")
    logits=out.logits[0,:-1]
    ce=weighted_ce(logits,torch.tensor(ids[len(prefix):],dtype=torch.long),torch.tensor(mask,dtype=torch.bool),4.)
    aux,margin=terminal_margin(logits[-1],eos)
    loss=ce+WEIGHT*aux if regularized else ce
    if not all(torch.isfinite(t).item() for t in (loss,ce,aux,margin)):raise RuntimeError("Nonfinite objective")
    return loss,float(ce.detach()),float(aux.detach()),float(margin.detach())
