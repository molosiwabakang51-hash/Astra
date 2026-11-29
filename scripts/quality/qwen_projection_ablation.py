"""Exact rank-8 projection-swap ablation, not factor interpolation."""
import re
KEY=re.compile(r"^base_model\.model\.model\.layers\.(24|25|26|27)\.self_attn\.(q_proj|v_proj)\.lora_([AB])\.weight$")
PROJECTIONS=("q_proj","v_proj")
def validate(source,continued):
    import torch
    if set(source)!=set(continued) or len(source)!=16:raise ValueError("Incomplete matched factors")
    expected={(l,p,h) for l in range(24,28) for p in PROJECTIONS for h in ("A","B")}
    found={}
    for key,a in source.items():
        m=KEY.fullmatch(key)
        if not m:raise ValueError("Unexpected key")
        l,p,h=int(m[1]),m[2],m[3]
        shape=(8,2048) if h=="A" else (2048 if p=="q_proj" else 1024,8)
        b=continued[key]
        for t in (a,b):
            if t.dtype!=torch.float32 or t.device.type!="cpu" or tuple(t.shape)!=shape or not torch.isfinite(t).all().item():raise ValueError("Invalid tensor")
        found[l,p,h]=key
    if set(found)!=expected:raise ValueError("Missing projection")
    return found
def swap(source,continued,projection):
    if projection not in PROJECTIONS:raise ValueError("Invalid projection")
    mapping=validate(source,continued)
    return {k:(continued if p==projection else source)[k].detach().clone() for (_,p,_),k in mapping.items()}
def verify(source,continued,loaded,projection):
    import torch
    mapping=validate(source,continued)
    validate(source,loaded)
    if projection not in PROJECTIONS:raise ValueError("Invalid projection")
    changed=0;preserved=0;elements=0
    for (_,p,_),k in mapping.items():
        want=(continued if p==projection else source)[k]
        if not torch.equal(want,loaded[k]):raise RuntimeError("Projection swap not bitwise exact")
        if p==projection:changed+=int(not torch.equal(source[k],loaded[k]))
        else:preserved+=1
        elements+=loaded[k].numel()
    if not changed or preserved!=8 or elements!=229376:raise RuntimeError("Degenerate swap")
    return dict(projection=projection,changed_factors=changed,preserved_factors=preserved,parameters=elements,bitwise_exact=True)
