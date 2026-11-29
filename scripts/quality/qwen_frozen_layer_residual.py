"""Frozen original LoRA layers plus a zero-initialized disjoint residual."""
import re
OLD=(24,25,26,27)
NEW=(20,21,22,23)
KEY=re.compile(r"^base_model\.model\.model\.layers\.(\d+)\.self_attn\.(q_proj|v_proj)\.lora_([AB])\.weight$")
def partition(state,layers):
    import torch
    result={}
    for k,v in state.items():
        m=KEY.fullmatch(k)
        if not m or int(m[1]) not in layers or v.dtype!=torch.float32 or not torch.isfinite(v).all().item():
            raise ValueError("Unexpected adapter tensor")
        layer,proj,half=int(m[1]),m[2],m[3]
        shape=(8,2048) if half=="A" else (2048 if proj=="q_proj" else 1024,8)
        if tuple(v.shape)!=shape:raise ValueError("Unexpected factor shape")
        result[layer,proj,half]=k
    expected={(l,p,h) for l in layers for p in ("q_proj","v_proj") for h in ("A","B")}
    if set(result)!=expected:raise ValueError("Incomplete factor set")
    return result

def initialize(source,expanded):
    import torch
    partition(source,OLD);mapping=partition(expanded,NEW+OLD)
    if not set(source)<set(expanded):raise ValueError("Missing source factors")
    result={k:v.detach().clone() for k,v in expanded.items()}
    for k,v in source.items():result[k]=v.detach().clone()
    for (l,p,h),k in mapping.items():
        if l in NEW and h=="B":
            if torch.count_nonzero(result[k]).item():raise ValueError("Residual is not zero initialized")
        if l in NEW and h=="A" and not torch.count_nonzero(result[k]).item():
            raise ValueError("Degenerate zero A factor")
    return result

def verify_preserved(source,expanded):
    import torch
    partition(source,OLD);partition(expanded,NEW+OLD)
    if any(not torch.equal(v,expanded[k]) for k,v in source.items()):
        raise RuntimeError("Original trained factors changed")
    return True

def select_trainable(model,name,source,residual):
    suffix=f".{name}.weight"
    selected=[]
    layers=NEW if residual else OLD
    found={}
    for n,p in model.named_parameters():
        if not n.endswith(suffix) or "lora_" not in n:
            p.requires_grad_(False);continue
        key=n[:-len(suffix)]+".weight"
        m=KEY.fullmatch(key)
        if not m or int(m[1]) not in (NEW+OLD if residual else OLD):
            raise ValueError("Unexpected candidate parameter")
        if key in found:raise ValueError("Duplicate parameter")
        found[key]=p
        enabled=int(m[1]) in layers
        p.requires_grad_(enabled)
        if enabled:selected.append((n,p))
    partition(found,NEW+OLD if residual else OLD)
    if residual:verify_preserved(source,found)
    if len(selected)!=16 or sum(p.numel() for _,p in selected)!=229376:
        raise RuntimeError("Unmatched trainable parameter count")
    return selected
