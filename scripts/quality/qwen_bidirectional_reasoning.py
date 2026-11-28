"""Oracle-supervised reversible operation chains for actual neural training.

Forward-only repetition versus forward/inverse supervision. Split changes
value ranges, chain lengths, operation order, wording and semantic contexts.
Public development, not independent acceptance or an inference-time solver.
"""
from dataclasses import dataclass,asdict
import hashlib
import json
import random
from qwen_cross_domain_transfer import Probe,prompt
from qwen_rationale_curriculum import grade

SEED=853119
DOMAINS=("additive","affine")

@dataclass(frozen=True)
class Chain:
    ident:str
    domain:str
    initial:int
    operations:tuple
    final:int
    forms:tuple
    traces:tuple
    def probes(self):
        return (Probe(self.ident,self.domain,0,self.forms[0],str(self.final)),
                Probe(self.ident,self.domain,1,self.forms[1],str(self.initial)))

def step(x,op):
    sign,v=op
    if type(x) is not int or type(v) is not int or v<=0 or sign not in ("+","-","*"):
        raise ValueError("Invalid operation")
    return x+v if sign=="+" else x-v if sign=="-" else x*v

def reverse_step(x,op):
    sign,v=op
    if type(x) is not int or type(v) is not int or v<=0 or sign not in ("+","-","*"):
        raise ValueError("Invalid inverse operation")
    if sign=="+":return x-v
    if sign=="-":return x+v
    if x%v:raise ValueError("Nonintegral inverse")
    return x//v

def solve(initial,operations):
    if not operations:raise ValueError("Empty operation chain")
    forward=[];x=initial
    for op in operations:
        y=step(x,op)
        forward.append(f"{x} {op[0]} {op[1]} = {y}")
        x=y
    final=x
    backward=[]
    for op in reversed(operations):
        y=reverse_step(x,op)
        backward.append(f"{x} { {'+':'-','-':'+','*':'/'}[op[0]] } {op[1]} = {y}")
        x=y
    if x!=initial:raise RuntimeError("Inverse mismatch")
    return final,"; ".join(forward)+".","; ".join(backward)+"."

def descriptions(ops,training):
    if training:
        return "; then ".join({"+" :f"add {v}","-":f"subtract {v}","*":f"multiply by {v}"}[s] for s,v in ops)
    return "; ".join(f"stage {i+1}: "+{"+":f"increase by {v}","-":f"decrease by {v}","*":f"scale the current value by {v}"}[s] for i,(s,v) in enumerate(ops))

def suite(training):
    if type(training) is not bool:raise ValueError("Invalid split")
    rng=random.Random(SEED+int(not training))
    n=12 if training else 8
    out=[]
    split="train" if training else "dev"
    for domain in DOMAINS:
        for i in range(n):
            start=rng.randrange(25,95) if training else rng.randrange(220,550)
            length=3+(i%2) if training else 5+(i%2)
            if domain=="additive":
                signs=["+","-"]+[rng.choice(("+","-")) for _ in range(length-2)]
            else:
                signs=["+","-","*"]+[rng.choice(("+","-","*")) for _ in range(length-3)]
            rng.shuffle(signs)
            operations=tuple((s,rng.randrange(2,5) if s=="*" else rng.randrange(2,18) if training else rng.randrange(20,50)) for s in signs)
            final,forward,backward=solve(start,operations)
            x=start
            for op in operations:
                x=step(x,op)
                if x<0:break
            if x<0:
                # Shift the start once to make every training state meaningful.
                start+=100
                final,forward,backward=solve(start,operations)
            desc=descriptions(operations,training)
            if training:
                q1=f"Register K{i} begins at {start}. Apply in order: {desc}. What number is in the register at the end?"
                q2=f"Register K{i} ends at {final} after applying in order: {desc}. What number was in the register initially?"
            else:
                subject="A warehouse's recorded inventory" if domain=="additive" else "A calibrated machine's numeric register"
                q1=f"{subject} is initially {start}. The recorded chronological changes are {desc}. Determine the final recorded value."
                q2=f"{subject} is {final} after the recorded chronological changes {desc}. Recover the value immediately before the first change."
            forms=((("user",q1),),(("user",q2),))
            out.append(Chain(f"{split}-{domain}-{i}",domain,start,operations,final,forms,(forward,backward)))
    rng.shuffle(out)
    if len(out)!=2*n or len({p.turns for t in out for p in t.probes()})!=4*n:
        raise RuntimeError("Invalid curriculum size")
    return tuple(out)

def schedule(tasks,bidirectional):
    if type(bidirectional) is not bool:raise ValueError("Invalid arm")
    return tuple((t,f if bidirectional else 0) for t in tasks for f in (0,1))

def encode_task(tok,task,form):
    p=task.probes()[form]
    prefix=prompt(tok,p)
    head="Reason: "+task.traces[form]+"\nAnswer: "
    suffix=head+p.answer
    enc=tok(suffix,add_special_tokens=False,return_offsets_mapping=True)
    ids=list(enc["input_ids"]);offsets=enc["offset_mapping"]
    if not ids or ids!=tok.encode(suffix,add_special_tokens=False) or len(ids)!=len(offsets) or any(not 0<=a<b<=len(suffix) for a,b in offsets):
        raise ValueError("Invalid target tokenization")
    mask=[int(b>len(head)) for a,b in offsets]+[1]
    ids+=[tok.eos_token_id]
    if not any(mask[:-1]) or all(mask) or len(prefix)+len(ids)>640:raise ValueError("Invalid target boundary")
    return prefix+ids,prefix,mask

def digest(tasks):
    return hashlib.sha256(json.dumps([asdict(t) for t in tasks],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def summarize(rows,probes):
    from qwen_cross_domain_transfer import summarize as validate
    result=validate(rows,probes)["all"]
    def agg(rr):
        return dict(prompts=len(rr),correct=sum(r["correct"] for r in rr),complete=sum(r["complete"] for r in rr))
    return dict(all=result,forward=agg([r for r in rows if r["form"]==0]),
        inverse=agg([r for r in rows if r["form"]==1]),
        domains={d:{str(f):agg([r for r in rows if r["domain"]==d and r["form"]==f]) for f in (0,1)} for d in DOMAINS})
