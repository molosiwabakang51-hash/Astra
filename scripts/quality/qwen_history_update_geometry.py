"""Pinned low-rank update geometry for trained history adapters (not an accuracy score)."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import numpy as np

PINS = {
    "parent": ("terminal/trained/with_margin", "7809c7f80fc51c899b05dc66c4447907c6a756fdb45c00a4ebac6012ad5df9ed"),
    "clean": ("noisy/trained/clean_history", "fcbb533fbb8da04302eabefbf8a52fcacc53bb503ad8da1e555b6b668fa791b6"),
    "noisy": ("noisy/trained/noisy_history", "649b1599f798421f7f1c31f315a694a8accc5fefd3d85f15a79861b9fed67bf1"),
}
SCALE = 2.0  # alpha 16 / rank 8, identical export configuration

def inner(left, right):
    """Frobenius inner product of sums of low-rank products, no dense weights."""
    return math.fsum(float(np.sum((b.T @ d) * (a @ c.T))) * s * t
                     for s,b,a in left for t,d,c in right)

def factors(tensors, layer, projection):
    prefix = f"base_model.model.model.layers.{layer}.self_attn.{projection}.lora_"
    a,b = (tensors[prefix + k + ".weight"] for k in ("A","B"))
    if a.ndim != 2 or b.ndim != 2 or a.shape[0] != 8 or b.shape[1] != 8:
        raise ValueError("Unexpected adapter shape")
    return b.astype(np.float64), a.astype(np.float64)

def norm2(parts):
    # Near-zero cancellation is possible for equivalent factors; reject large negative error.
    value=inner(parts,parts)
    scale=math.fsum(abs(inner([p],[q])) for p in parts for q in parts)
    if value < -1e-12 * scale:
        raise ValueError("Negative squared norm")
    return 0.0 if abs(value) <= 1e-12 * scale else max(0.0,value)

def compare(parent, clean, noisy):
    expected={f"base_model.model.model.layers.{l}.self_attn.{p}.lora_{k}.weight"
              for l in range(20,28) for p in ("q_proj","v_proj") for k in ("A","B")}
    if any(set(x)!=expected for x in (parent,clean,noisy)):
        raise ValueError("Unexpected tensor names")
    for k in expected:
        a,b,c=(x[k] for x in (parent,clean,noisy))
        if any(v.dtype != np.float32 or v.shape != a.shape or not np.isfinite(v).all()
               for v in (a,b,c)):
            raise ValueError("Invalid tensor identity")
        if any(f"layers.{i}." in k for i in range(24,28)) and (a.tobytes()!=b.tobytes() or a.tobytes()!=c.tobytes()):
            raise ValueError("Frozen factors changed")
    rows=[]
    for l in range(20,28):
        for p in ("q_proj","v_proj"):
            a,b,c=(factors(x,l,p) for x in (parent,clean,noisy))
            pa=[(SCALE,*a)]
            cb=[(SCALE,*b),(-SCALE,*a)]
            nc=[(SCALE,*c),(-SCALE,*a)]
            x,y=norm2(cb),norm2(nc)
            dot=inner(cb,nc) if x and y else 0.0
            cosine=max(-1.,min(1.,dot/math.sqrt(x*y))) if x and y else None
            rows.append(dict(layer=l,projection=p,parent_norm=math.sqrt(norm2(pa)),
                             clean_delta_norm=math.sqrt(x),noisy_delta_norm=math.sqrt(y),
                             clean_noisy_cosine=cosine,clean_noisy_distance=math.sqrt(norm2([(SCALE,*b),(-SCALE,*c)]))))
    if not any(r["clean_delta_norm"]>0 for r in rows) or not any(r["noisy_delta_norm"]>0 for r in rows):
        raise ValueError("No effective learned update in one arm")
    return rows

def run(root):
    from safetensors.numpy import load_file
    tensors={}
    for name,(rel,pin) in PINS.items():
        path=root/rel/"adapter_model.safetensors"
        if hashlib.sha256(path.read_bytes()).hexdigest()!=pin:
            raise ValueError("Wrong adapter bytes: "+name)
        tensors[name]=load_file(str(path))
    rows=compare(**tensors)
    return dict(status="PUBLIC_NEURAL_GEOMETRY_DIAGNOSTIC",scale=SCALE,
                adapter_sha256={k:v[1] for k,v in PINS.items()},rows=rows,
                official_ai_rating=None,production_approved=False,
                scope="Effective B@A weight changes relative to the shared parent; cosine is not gradient conflict, causal attribution, accuracy, or promotion evidence.")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    report=run(args.root)
    with args.output.open("x") as f:
        json.dump(report,f,indent=2,allow_nan=False)
        f.write("\n")
