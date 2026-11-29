"""Selective neural optimization, based on actual query/value ablation evidence."""
import re
KEY=re.compile(r"^base_model\.model\.model\.layers\.(2[4-7])\.self_attn\.(q_proj|v_proj)\.lora_([AB])\.weight$")

def validate(state):
    import torch
    expected={(l,p,h) for l in range(24,28) for p in ("q_proj","v_proj") for h in ("A","B")}
    got=set()
    for k,v in state.items():
        m=KEY.fullmatch(k)
        if not m:raise ValueError("Unexpected factor")
        l,p,h=int(m[1]),m[2],m[3]
        shape=(8,2048) if h=="A" else (2048 if p=="q_proj" else 1024,8)
        if tuple(v.shape)!=shape or v.dtype!=torch.float32 or not torch.isfinite(v).all().item():raise ValueError("Invalid factor")
        got.add((l,p,h))
    if got!=expected:raise ValueError("Missing factors")
    return True

def select(model,adapter,source,query_only):
    if type(query_only) is not bool:raise ValueError("Invalid arm")
    suffix=f".{adapter}.weight";current={};params=[]
    for n,p in model.named_parameters():
        p.requires_grad_(False)
        if not n.endswith(suffix) or "lora_" not in n:continue
        key=n[:-len(suffix)]+".weight";m=KEY.fullmatch(key)
        if not m or key in current:raise ValueError("Wrong active adapter")
        current[key]=p
        if not query_only or m[2]=="q_proj":
            p.requires_grad_(True);params.append((n,p))
    validate(current);validate(source)
    if any(not __import__("torch").equal(current[k],source[k]) for k in source):raise ValueError("Different initialization")
    if len(params)!=(8 if query_only else 16) or sum(p.numel() for _,p in params)!=(131072 if query_only else 229376):
        raise RuntimeError("Incorrect parameter count")
    return params

def preserve(source,current):
    import torch
    validate(source);validate(current)
    if any(not torch.equal(v,current[k]) for k,v in source.items() if ".v_proj." in k):
        raise RuntimeError("Frozen value factors changed")
    return True
