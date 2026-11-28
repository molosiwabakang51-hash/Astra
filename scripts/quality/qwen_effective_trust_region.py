"""Constrain effective LoRA update drift, not arbitrary factor-space distance.

All calculations use small FP64 rank Gram matrices. Retraction is a checked
backtracking line in factor space; every accepted point is verified against
the original effective B@A update. No claim that the path is monotonic.
"""
import math

LIMIT=.08
MAX_HALVINGS=24

def groups(state):
    if not isinstance(state,dict) or not state:raise ValueError("Empty adapter")
    akeys=sorted(k for k in state if k.endswith(".lora_A.weight"))
    bkeys=[k.replace(".lora_A.weight",".lora_B.weight") for k in akeys]
    if not akeys or set(state)!=set(akeys+bkeys):raise ValueError("Unpaired factors")
    return list(zip(akeys,bkeys))

def relative_drift(a,b,c,d):
    import torch
    if any(t.ndim!=2 or t.dtype!=torch.float32 or t.device.type!="cpu" or not t.numel() or not torch.isfinite(t).all().item() for t in (a,b,c,d)):
        raise ValueError("Invalid FP32 CPU factors")
    if a.shape!=c.shape or b.shape!=d.shape or a.shape[0]!=b.shape[1]:
        raise ValueError("Incompatible factors")
    with torch.no_grad():
        a,b,c,d=(t.detach().double() for t in (a,b,c,d))
        ss=(b.T@b*(a@a.T)).sum().item()
        cc=(d.T@d*(c@c.T)).sum().item()
        sc=(b.T@d*(a@c.T)).sum().item()
        if not all(math.isfinite(v) for v in (ss,cc,sc)) or ss<=1e-24:
            raise ValueError("Invalid source norm")
        error=ss+cc-2*sc
        if error < -1e-12*max(ss,cc):raise RuntimeError("Invalid Gram distance")
        return math.sqrt(max(0.,error)/ss)

def drift_report(source,current):
    if set(source)!=set(current):raise ValueError("Adapter keys differ")
    return {a:relative_drift(source[a],source[b],current[a],current[b]) for a,b in groups(source)}

def retract(source,params,limit=LIMIT):
    import torch
    if type(limit) not in (float,int) or not math.isfinite(limit) or not 0<limit<1 or set(source)!=set(params):
        raise ValueError("Invalid trust region")
    before=drift_report(source,params)
    fractions={}
    with torch.no_grad():
        for a,b in groups(source):
            if before[a]<=limit:
                fractions[a]=1.
                continue
            start_a,start_b=source[a],source[b]
            da=params[a].detach().clone()-start_a
            db=params[b].detach().clone()-start_b
            for i in range(1,MAX_HALVINGS+1):
                fraction=2.**(-i)
                na=start_a+fraction*da;nb=start_b+fraction*db
                if relative_drift(start_a,start_b,na,nb)<=limit:
                    params[a].copy_(na);params[b].copy_(nb)
                    fractions[a]=fraction
                    break
            else:
                # Exactly the source is always feasible; explicit rollback.
                params[a].copy_(start_a);params[b].copy_(start_b)
                fractions[a]=0.
    after=drift_report(source,params)
    if any(v>limit for v in after.values()):raise RuntimeError("Trust region violated")
    return dict(before=before,after=after,fractions=fractions,
        retracted_projections=sum(v<1. for v in fractions.values()),
        maximum_before=max(before.values()),maximum_after=max(after.values()))

def adapter_params(named,adapter,source):
    suffix=f".{adapter}.weight"
    result={}
    for n,p in named:
        if not n.endswith(suffix) or "lora_" not in n:raise ValueError("Unexpected trainable factor")
        key=n[:-len(suffix)]+".weight"
        if key in result:raise ValueError("Duplicate trainable factor")
        result[key]=p
    if set(result)!=set(source):raise ValueError("Source/trainable key mismatch")
    return result
