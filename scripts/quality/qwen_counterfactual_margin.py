"""Counterfactual-paired public neural supervision; no independent acceptance claims."""
from dataclasses import dataclass,asdict
from itertools import product
import hashlib
import json
import random
from qwen_cross_domain_transfer import Probe,prompt,DOMAINS

SEED=791349
MARGIN=0.5
WEIGHT=0.25

@dataclass(frozen=True)
class Pair:
    ident:str
    domain:str
    turns:tuple
    answers:tuple
    traces:tuple
    oracle:tuple
    def probes(self):
        return tuple(Probe(self.ident,self.domain,j,t,self.answers[j]) for j,t in enumerate(self.turns))

def one(s):return (("user",s),)

def agree(values):
    values=set(values)
    return next(iter(values)) if len(values)==1 else "UNKNOWN"

def yn(v):return "YES" if v else "NO"

def suite(training):
    if type(training) is not bool:raise ValueError("Invalid split")
    rng=random.Random(SEED+int(not training))
    count=6 if training else 4
    out=[]
    split="train" if training else "dev"
    for i in range(count):
        # One observed output changes, selecting a different compatible rule.
        # Training uses 2 inputs, development 3; the candidate rules are stated
        # as complete truth tables over the named inputs.
        names=[f"{'X' if training else 'Z'}{i}{j}" for j in range(2 if training else 3)]
        q=names[-1]; observed=names[0]
        bit=rng.randrange(2)
        t0=[bit]+[rng.randrange(2) for _ in names[1:-1]]+[i%2]
        t1=[1-bit]+[rng.randrange(2) for _ in names[1:-1]]+[1-i%2]
        tables=(tuple(t0),tuple(t1))
        rules="; ".join(f"Rule {k+1}: "+", ".join(f"{n} outputs {v}" for n,v in zip(names,t)) for k,t in enumerate(tables))
        obs=(bit,1-bit)
        answers=tuple(agree(yn(t[-1]) for t in tables if t[0]==v) for v in obs)
        turns=tuple(one(f"Exactly one of these rules describes a device: {rules}. Observed output on {observed} is {v}. Must the output on {q} be 1? YES, NO or UNKNOWN.") for v in obs)
        traces=tuple(f"Only rule {next(k+1 for k,t in enumerate(tables) if t[0]==v)} matches the observation." for v in obs)
        out.append(Pair(f"{split}-induction-{i}","induction",turns,answers,traces,(tables,obs)))

        # Abductive evidence: one sensor reading changes. Training one-hot
        # patterns, development two-hot patterns and an additional observation.
        causes=tuple(f"{'Fault' if training else 'Mode'}{i}{j}" for j in range(3))
        patterns=tuple(tuple(int((j==k)==training) for j in range(3)) for k in range(3))
        idx=rng.randrange(3);other=(idx+1)%3;fixed=(idx+2)%3
        obs=(((fixed,int(not training)),(idx,1)),((fixed,int(not training)),(idx,0)))
        answers=tuple(agree(name for name,p in zip(causes,patterns) if all(p[j]==v for j,v in o)) for o in obs)
        listing="; ".join(f"{name} has sensor readings {','.join(map(str,p))}" for name,p in zip(causes,patterns))
        turns=tuple(one(f"Exactly one cause is present. Sensor order is 1,2,3. {listing}. Observed "+", ".join(f"sensor {j+1}={v}" for j,v in o)+". Identify the unique compatible cause or UNKNOWN.") for o in obs)
        traces=tuple("Compatible causes: "+", ".join(name for name,p in zip(causes,patterns) if all(p[j]==v for j,v in o))+"." for o in obs)
        out.append(Pair(f"{split}-abduction-{i}","abduction",turns,answers,traces,(causes,patterns,obs)))

        # Deduction: training two-variable equivalence/negation; development
        # parity of three bits, one fixed additional value.
        a,b,c=(f"{'L' if training else 'D'}{i}{j}" for j in range(3))
        parity=i%2; fixed=rng.randrange(2)
        observed=(0,1)
        worlds=tuple(w for w in product((0,1),repeat=3) if (w[0]^w[2])==parity) if training else tuple(w for w in product((0,1),repeat=3) if (w[0]^w[1]^w[2])==parity and w[1]==fixed)
        answers=tuple(agree(yn(w[2]) for w in worlds if w[0]==v) for v in observed)
        constraint=(f"{c} has {'the same' if parity==0 else 'the opposite'} truth value as {a}." if training else f"The sum of bits {a}, {b}, {c} modulo two is {parity}. {b}={fixed}.")
        turns=tuple(one(f"{constraint} {a}={v}. Is {c} necessarily 1? YES for forced 1, NO for forced 0, UNKNOWN otherwise.") for v in observed)
        traces=tuple("All compatible assignments give query value "+str(next(w[2] for w in worlds if w[0]==v))+"." for v in observed)
        out.append(Pair(f"{split}-deduction-{i}","deduction",turns,answers,traces,(parity,fixed,observed,training)))

        # Multi-turn state. A decisive entity or withdrawal changes. The
        # development pair changes which entry is updated, not its value.
        x,y=(f"{'Crate' if training else 'Account'}{i}{j}" for j in range(2))
        old,new,other=rng.sample(range(12,99) if training else range(210,480),3)
        initial=((x,str(old)),(y,str(other)))
        events=(((x,str(new)),),((x,None),)) if training else (((x,str(new)),),((y,str(new)),))
        def latest(ev):
            state=dict(initial)
            for key,val in ev:
                if val is None:state.pop(key,None)
                else:state[key]=val
            return state.get(x,"UNKNOWN")
        answers=tuple(latest(ev) for ev in events)
        turns=tuple((("user",f"Keep distinct records: {x} has value {old}; {y} has value {other}."),("assistant","Recorded separately."),
            ("user",("Withdraw the entry for "+ev[0][0]+" without replacement." if ev[0][1] is None else f"The latest confirmed value for {ev[0][0]} is {ev[0][1]}.")+f" What is the current confirmed value of {x}, or UNKNOWN?")) for ev in events)
        traces=tuple(f"The latest confirmed entry for {x} is {ans}." for ans in answers)
        out.append(Pair(f"{split}-multiturn-{i}","multiturn",turns,answers,traces,(initial,events,x)))
    rng.shuffle(out)
    if len(out)!=4*count or any(p.answers[0]==p.answers[1] or p.turns[0]==p.turns[1] for p in out):
        raise RuntimeError("Counterfactual pairs must change the oracle answer")
    return tuple(out)

def digest(rows):
    return hashlib.sha256(json.dumps([asdict(x) for x in rows],sort_keys=True,separators=(",",":")).encode()).hexdigest()

def suffix(tok,head,value):
    text=head+value
    enc=tok(text,add_special_tokens=False,return_offsets_mapping=True)
    ids=list(enc["input_ids"]); offsets=enc["offset_mapping"]
    if not ids or ids!=tok.encode(text,add_special_tokens=False) or len(ids)!=len(offsets) or any(not 0<=a<b<=len(text) for a,b in offsets):
        raise ValueError("Invalid suffix tokenization")
    mask=[int(b>len(head)) for a,b in offsets]+[1]
    if not any(mask[:-1]) or all(mask):raise ValueError("Invalid target boundary")
    return ids+[tok.eos_token_id],mask

def encode_task(tok,pair,form):
    p=pair.probes()[form]
    prefix=prompt(tok,p)
    train,mask=suffix(tok,"Reason: "+pair.traces[form]+"\nAnswer: ",p.answer)
    good=suffix(tok,"Answer: ",p.answer)
    bad=suffix(tok,"Answer: ",pair.answers[1-form])
    if good==bad or len(prefix)+max(len(train),len(good[0]),len(bad[0]))>640:
        raise ValueError("Invalid or unbounded contrast")
    return prefix+train,prefix,mask,good,bad

def answer_scores(model,prefix,choices,pad):
    import torch
    import torch.nn.functional as F
    if not prefix or len(choices)!=2 or choices[0]==choices[1]:
        raise ValueError("Invalid answer choices")
    for ids,mask in choices:
        if not ids or len(ids)!=len(mask) or any(v not in (0,1) for v in mask) or not any(mask):
            raise ValueError("Invalid answer mask")
    n=max(len(x[0]) for x in choices)
    seq=[prefix+ids for ids,_ in choices]
    width=max(map(len,seq))
    padded=[[pad]*(width-len(s))+s for s in seq]
    attention=[[0]*(width-len(s))+[1]*len(s) for s in seq]
    output=model(input_ids=torch.tensor(padded,dtype=torch.long),
        attention_mask=torch.tensor(attention,dtype=torch.long),use_cache=False,logits_to_keep=n+1)
    if output.logits.shape[:2]!=(2,n+1):raise RuntimeError("Unexpected projection shape")
    result=[]
    for i,(ids,mask) in enumerate(choices):
        k=len(ids)
        logits=output.logits[i,-k-1:-1].float()
        targets=torch.tensor(ids,dtype=torch.long)
        m=torch.tensor(mask,dtype=torch.bool)
        # Include only answer value tokens and EOS, not the common label.
        losses=F.cross_entropy(logits,targets,reduction="none")
        result.append(-losses[m].mean())
    return torch.stack(result)

def contrastive_loss(scores):
    import torch
    import torch.nn.functional as F
    if scores.shape!=(2,) or not torch.isfinite(scores).all().item():
        raise ValueError("Invalid contrastive scores")
    return F.softplus(MARGIN-(scores[0]-scores[1]))

def summarize(rows,probes):
    from qwen_cross_domain_transfer import summarize as base
    result=base(rows,probes)
    for d in ("all",*DOMAINS):
        rr=[r for r in rows if d=="all" or r["domain"]==d]
        ids={r["ident"] for r in rr}
        result[d]["both_counterfactuals_correct"]=result[d].pop("both_correct")
        result[d]["changed_answer_correctly"]=sum(all(r["correct"] for r in rr if r["ident"]==i) for i in ids)
    return result
