"""Oracle-verified deduction curriculum with explicit counterexample witnesses.

Training: four variables, binary clauses and non-query facts. Development:
five variables, at least one ternary clause, different symbols and longer
constraints. Public development only, not independently held-out evaluation.
"""
from dataclasses import dataclass,asdict
from itertools import product
import hashlib
import json
import random
import re
from qwen_cross_domain_transfer import Probe,prompt

SEED=902317
LABELS=("YES","NO","UNKNOWN")

def validate(n,clauses,query):
    if type(n) is not int or not 2<=n<=8 or type(query) is not int or not 1<=query<=n:
        raise ValueError("Invalid deduction query")
    if not isinstance(clauses,tuple) or not 1<=len(clauses)<=32 or len(set(clauses))!=len(clauses):
        raise ValueError("Invalid clause set")
    for c in clauses:
        if not isinstance(c,tuple) or not 1<=len(c)<=3 or any(type(x) is not int or not 1<=abs(x)<=n for x in c):
            raise ValueError("Invalid clause")
        if len({abs(x) for x in c})!=len(c):raise ValueError("Repeated/tautological literal")

def satisfies(bits,clauses):
    return all(any(bits[abs(x)-1]==int(x>0) for x in c) for c in clauses)

def models(n,clauses,query):
    validate(n,clauses,query)
    return tuple(bits for bits in product((0,1),repeat=n) if satisfies(bits,clauses))

def independent_counts(n,clauses,query):
    """Independent bitset clause intersection, not the assignment predicate."""
    validate(n,clauses,query)
    all_mask=(1<<(1<<n))-1
    masks={}
    for var in range(1,n+1):
        m=0
        for i in range(1<<n):
            if (i>>(var-1))&1:m|=1<<i
        masks[var]=m
    remaining=all_mask
    for c in clauses:
        clause_mask=0
        for x in c:clause_mask|=masks[x] if x>0 else all_mask^masks[-x]
        remaining&=clause_mask
    return ((remaining&masks[query]).bit_count(),(remaining&(all_mask^masks[query])).bit_count())

def groups(n,clauses,query):
    ms=models(n,clauses,query)
    yes=tuple(b for b in ms if b[query-1])
    no=tuple(b for b in ms if not b[query-1])
    if (len(yes),len(no))!=independent_counts(n,clauses,query):
        raise RuntimeError("Independent oracles disagree")
    if not ms:raise ValueError("Unsatisfiable task")
    return yes,no

def answer(yes,no):
    if not yes and not no:raise ValueError("Inconsistent constraints")
    return "YES" if not no else "NO" if not yes else "UNKNOWN"

@dataclass(frozen=True)
class Task:
    ident:str
    symbols:str
    clauses:tuple
    query:int
    forms:tuple
    label:str
    counts:tuple
    witnesses:tuple
    def probes(self):
        return tuple(Probe(self.ident,"deduction",i,form,self.label) for i,form in enumerate(self.forms))

def render(symbols,clauses,query,training):
    def literal(x):
        return f"{symbols[abs(x)-1]}={int(x>0)}"
    def prose(x):
        return f"{symbols[abs(x)-1]} is {'true' if x>0 else 'false'}"
    q=symbols[query-1]
    if training:
        first="Every symbol is binary (0 or 1). Every clause must be satisfied; at least one equality in each parenthesis must hold. "
        second="All variables have truth values. Each requirement below must hold; a requirement is fulfilled when at least one of its statements holds. "
    else:
        first="A controller permits only binary states satisfying every listed condition. Each parenthesized group is an OR condition, and all groups must hold together. "
        second="A legal configuration assigns true or false to every switch. For every listed rule, at least one stated switch value must occur. All rules apply simultaneously. "
    a=first+"; ".join("("+" OR ".join(map(literal,c))+")" for c in clauses)+". "
    b=second+"; ".join("at least one of ["+"; ".join(map(prose,c))+"]" for c in reversed(clauses))+". "
    a+=f"Evaluate {q}=1. Answer YES if true in every feasible assignment, NO if false in every feasible assignment, UNKNOWN if both values are possible."
    b+=f"Does {q} have to be true? YES means every legal configuration makes it true; NO means every legal configuration makes it false; UNKNOWN means legal configurations exist for both values."
    return ((("user",a),),(("user",b),))

def suite(training):
    if type(training) is not bool:raise ValueError("Invalid split")
    symbols="ABCD" if training else "PQRST"
    n=len(symbols);rng=random.Random(SEED+int(not training))
    quota=dict(zip(LABELS,(8,8,8) if training else (5,5,6)))
    seen=set();result=[]
    for attempt in range(50000):
        if not any(quota.values()):break
        query=rng.randint(1,n)
        clauses=set()
        # One observed fact, never the queried value; inference is necessary.
        var=rng.choice([i for i in range(1,n+1) if i!=query])
        clauses.add((var if rng.randrange(2) else -var,))
        count=rng.randint(5,7) if training else rng.randint(7,10)
        while len(clauses)<count:
            length=2 if training else rng.choice((2,3,3))
            xs=sorted(rng.sample(range(1,n+1),length))
            clauses.add(tuple(x if rng.randrange(2) else -x for x in xs))
        cs=tuple(sorted(clauses))
        if len({abs(x) for c in cs for x in c})!=n or (not training and not any(len(c)==3 for c in cs)):continue
        if (cs,query) in seen:continue
        try:y,z=groups(n,cs,query)
        except ValueError:continue
        label=answer(y,z)
        if quota[label]==0:continue
        quota[label]-=1;seen.add((cs,query))
        result.append(Task(f"{'train' if training else 'dev'}-certificate-{len(result)}",symbols,cs,query,
            render(symbols,cs,query,training),label,(len(y),len(z)),(y[0] if y else None,z[0] if z else None)))
    if any(quota.values()) or len(result)!=(24 if training else 16):
        raise RuntimeError("Unable to construct balanced certificate curriculum")
    rng.shuffle(result)
    return tuple(result)

def rationale(task,certificate):
    if type(certificate) is not bool:raise ValueError("Invalid rationale arm")
    if not certificate:
        return {"YES":"Every feasible assignment makes the queried value true.",
            "NO":"Every feasible assignment makes the queried value false.",
            "UNKNOWN":"The constraints permit both truth values of the queried variable."}[task.label]
    lines=[]
    for branch,count,witness in zip(("True","False"),task.counts,task.witnesses,strict=True):
        text="none" if witness is None else ",".join(f"{s}={v}" for s,v in zip(task.symbols,witness,strict=True))
        lines.append(f"{branch} branch: {count} models; witness: {text}.")
    return "\n".join(lines)

def validate_task(task):
    y,z=groups(len(task.symbols),task.clauses,task.query)
    if task.label!=answer(y,z) or task.counts!=(len(y),len(z)):
        raise ValueError("Incorrect teacher label/count")
    for i,(w,ms) in enumerate(zip(task.witnesses,(y,z),strict=True)):
        if (not ms and w is not None) or (ms and w not in ms):
            raise ValueError("Incorrect teacher witness")
    return True

def schedule(tasks):
    return tuple((t,f) for t in tasks for f in (0,1))

def encode_task(tok,task,form,certificate):
    validate_task(task)
    if type(form) is not int or form not in (0,1):raise ValueError("Invalid form")
    p=task.probes()[form]
    prefix=prompt(tok,p)
    head="Reason: "+rationale(task,certificate)+"\nAnswer: "
    suffix=head+p.answer
    enc=tok(suffix,add_special_tokens=False,return_offsets_mapping=True)
    ids=list(enc["input_ids"]);offsets=enc["offset_mapping"]
    if not ids or ids!=tok.encode(suffix,add_special_tokens=False) or len(ids)!=len(offsets) or any(not 0<=a<b<=len(suffix) for a,b in offsets):
        raise ValueError("Invalid target tokenization")
    mask=[int(b>len(head)) for a,b in offsets]+[1]
    ids+=[tok.eos_token_id]
    if not any(mask[:-1]) or all(mask) or len(prefix)+len(ids)>768:raise ValueError("Invalid target")
    return prefix+ids,prefix,mask

def digest(tasks):
    return hashlib.sha256(json.dumps([asdict(t) for t in tasks],sort_keys=True,separators=(",",":")).encode()).hexdigest()

PATTERN=re.compile(r"(?im)^(?:Reason:\s*)?(True|False)\s+branch:\s*(\d{1,3})\s+models?;\s*witness:\s*([A-Z01=, \t]+|none)\s*\.\s*$",re.I|re.M)

def valid_certificate(text,task):
    """Strict certificate grammar, diagnostic only; alternative proofs may be valid."""
    if not isinstance(text,str) or len(text)>16000:return False
    found=PATTERN.findall(text)
    if len(found)!=2 or {a.casefold() for a,_,_ in found}!={"true","false"}:return False
    counts=independent_counts(len(task.symbols),task.clauses,task.query)
    for branch,count,w in found:
        i=0 if branch.casefold()=="true" else 1
        if int(count)!=counts[i]:return False
        w=w.strip()
        if not counts[i]:
            if w.casefold()!="none":return False
            continue
        pieces=[x.strip().split("=") for x in w.split(",")]
        if len(pieces)!=len(task.symbols) or any(len(p)!=2 for p in pieces):return False
        if [p[0].strip().upper() for p in pieces]!=list(task.symbols) or any(p[1].strip() not in ("0","1") for p in pieces):return False
        bits=tuple(int(p[1]) for p in pieces)
        if bits[task.query-1]!=1-i or not satisfies(bits,task.clauses):return False
    return True

def summarize(rows,probes):
    from qwen_cross_domain_transfer import summarize as validate
    base=validate(rows,probes)["all"]
    if any(type(r["certificate_valid"]) is not bool or (r["certificate_valid"] and not r["complete"]) for r in rows):
        raise ValueError("Invalid certificate record")
    labels={a:{"prompts":sum(r["expected"]==a for r in rows),
        "correct":sum(r["expected"]==a and r["correct"] for r in rows),
        "valid_certificates":sum(r["expected"]==a and r["certificate_valid"] for r in rows)} for a in LABELS}
    return dict(all=base,labels=labels,valid_certificates=sum(r["certificate_valid"] for r in rows))
