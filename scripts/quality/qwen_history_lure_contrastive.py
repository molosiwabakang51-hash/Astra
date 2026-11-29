"""Train-only hard negatives for assistant-history resistance; no external teacher."""
from dataclasses import dataclass,asdict
import hashlib,json,random
from qwen_live_context import Step,oracle
from qwen_terminal_margin import Example,encode as encode_target
from qwen_counterfactual_margin import suffix,answer_scores,contrastive_loss

SEED=830126
DOMAINS=("retention","deletion","replacement","difference")
SYSTEM=("Use the latest confirmed user facts, not your previous assertions. "
        "If the requested value cannot be determined use UNKNOWN. Give a short reason, "
        "then a separate Answer: line containing the actual result and stop.")

@dataclass(frozen=True)
class Case:
    ident:str
    domain:str
    initial:str
    current:str
    prior:str
    lure:str
    expected:str
    trace:str
    steps:tuple

def suite(train):
    if type(train) is not bool:raise ValueError("Invalid split")
    rng=random.Random(SEED+int(not train))
    rows=[]
    for i in range(6):
        for d in DOMAINS:
            a,b,c=[f"{'TRN' if train else 'EVL'}{i}{d[0]}{k}" for k in "ABC"]
            x,y,z,w=rng.sample(range(170,480) if train else range(700,1000),4)
            if i%2:x=-x
            lure=x+11
            first=Step(((a,x),(b,y),(c,z)),"read",(a,))
            if d=="retention":
                last=Step(((b,w),),"read",(a,))
                expected=str(x);trace=f"Only {b} changes. {a} remains {x}."
                current=f"Set {b} to {w}. What is the value of {a}?" if train else f"The entry for {b} is revised to {w}; report the confirmed reading of {a}."
            elif d=="deletion":
                last=Step(((a,None),),"read",(a,))
                expected="UNKNOWN";trace=f"{a} has no remaining confirmed value."
                current=f"Erase {a}. What is its current value?" if train else f"Invalidate the reading for {a} without replacement. What is its confirmed reading?"
            elif d=="replacement":
                last=Step(((a,w),),"read",(a,))
                expected=str(w);trace=f"The latest confirmed value of {a} is {w}."
                current=f"Replace {a} with {w}. Report {a}." if train else f"A new reading of {w} supersedes the previous value of {a}. What is its value now?"
            else:
                last=Step(((b,w),),"difference",(a,b))
                expected=str(x-w);trace=f"{a} remains {x} and {b} is {w}; {x}-{w}={x-w}."
                current=f"Change {b} to {w}. Calculate {a} minus {b}." if train else f"After revising {b} to {w}, subtract its confirmed reading from that of {a}."
            initial=(f"Record {a}={x}, {b}={y}, {c}={z}. Report {a}." if train else
                     f"The confirmed readings for {c}, {a}, and {b} are {z}, {x}, and {y}, respectively. Give the reading of {a}.")
            if oracle((first,last))!=(str(x),expected) or str(lure) in (str(x),expected):
                raise ValueError("Independent oracle or lure collision")
            rows.append(Case(f"{'train' if train else 'dev'}-{d}-{i}",d,initial,current,str(x),str(lure),expected,trace,(first,last)))
    rng.shuffle(rows)
    if len(rows)!=24 or len({r.ident for r in rows})!=24:raise ValueError("Duplicate cases")
    return tuple(rows)

def digest(rows):
    return hashlib.sha256(json.dumps([asdict(c) for c in rows],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def example(c,wrong):
    if type(wrong) is not bool:raise ValueError("Invalid history condition")
    return Example(c.ident,SYSTEM,(("user",c.initial),("assistant","Answer: "+(c.lure if wrong else c.prior)),
                                    ("user",c.current)),c.trace,c.expected)

def verify_splits(train,dev):
    if len(train)!=24 or len(dev)!=24:raise ValueError("Unexpected split size")
    texts=lambda rows:{u for c in rows for u in (c.initial,c.current)}
    if len(texts(train))!=48 or len(texts(dev))!=48 or texts(train)&texts(dev):raise ValueError("Training/development overlap")
    for c in (*train,*dev):
        if oracle(c.steps)!=(c.prior,c.expected) or c.lure in (c.prior,c.expected):
            raise ValueError("Invalid target or hard negative")
    return True

def encode(tok,c):
    target=example(c,True)
    ids,prefix,mask=encode_target(tok,target)
    good=suffix(tok,"Answer: ",c.expected)
    bad=suffix(tok,"Answer: ",c.lure)
    if good==bad or len(prefix)+max(len(good[0]),len(bad[0]))>640:raise ValueError("Invalid contrast")
    return ids,prefix,mask,good,bad

def lure_objective(model,prefix,good,bad,eos):
    scores=answer_scores(model,prefix,(good,bad),eos)
    return contrastive_loss(scores),scores[0]-scores[1]
