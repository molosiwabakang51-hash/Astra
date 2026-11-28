"""Strict reproducible proof for the recovered Qwen3 1.7B rationale adapter.

Only the pinned, small FP32 GGUF adapter format is accepted; this is not a
general-purpose GGUF parser. No model execution or device acceptance claim.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

MANIFEST_SHA="a73a61c960b71980e580956ce82360ba68f7eeed0945456ea673a26b11d7954d"
STATE_SHA="8397696068670441ddbdc80494875d11ba4a6defe0d6778ea9d2895101953a8f"
GGUF_SHA="9735602e737b5bcd713ca77a848322eb460ff5d1985984e345beed06bb2f337c"
EXPORT_SHA="0d733f9685e348b212e809360b1dbc28eea45da5582a0c6625a2e6b44e82e98b"
PARAMETER_SHA="9f9ad1f59514acbf329b40c68fa1dbb864f8ba12edfc978f04953000a9637e40"
GGUF_BYTES=918848
EXPECTED_METADATA={
    "general.architecture":(8,"qwen3"),
    "general.type":(8,"adapter"),
    "adapter.type":(8,"lora"),
    "general.name":(8,"Peft"),
    "adapter.lora.alpha":(6,16.0),
    "general.quantization_version":(4,2),
}

def expected_tensors():
    result={}
    for layer in range(24,28):
        for gg,pt,dim in (("attn_q","q_proj",2048),("attn_v","v_proj",1024)):
            for half,shape in (("a",(8,2048)),("b",(dim,8))):
                key=f"blk.{layer}.{gg}.weight.lora_{half}"
                source=f"base_model.model.model.layers.{layer}.self_attn.{pt}.lora_{half.upper()}.rationale.weight"
                result[key]=(source,shape)
    return result

def sha(raw):return hashlib.sha256(raw).hexdigest()

def pinned(path,digest,limit):
    if not path.is_file() or not 0<path.stat().st_size<=limit:
        raise ValueError("Missing or oversized input: "+path.name)
    raw=path.read_bytes()
    if sha(raw)!=digest:raise ValueError("Hash mismatch: "+path.name)
    return raw

class Reader:
    def __init__(self,raw):
        if not isinstance(raw,bytes) or not 0<len(raw)<=8*1024*1024:
            raise ValueError("Invalid adapter size")
        self.raw=raw
        self.pos=0
    def take(self,n):
        if type(n) is not int or n<0 or n>len(self.raw)-self.pos:
            raise ValueError("Truncated or invalid GGUF field")
        start=self.pos;self.pos+=n
        return self.raw[start:self.pos]
    def number(self,fmt):
        return struct.unpack("<"+fmt,self.take(struct.calcsize("<"+fmt)))[0]
    def string(self):
        n=self.number("Q")
        if not 0<n<=256:raise ValueError("Unsupported GGUF string length")
        try:return self.take(n).decode("utf-8",errors="strict")
        except UnicodeError as e:raise ValueError("Invalid GGUF UTF-8") from e

def parse(raw):
    rd=Reader(raw)
    if rd.take(4)!=b"GGUF" or rd.number("I")!=3:
        raise ValueError("Wrong GGUF version")
    expected=expected_tensors()
    if rd.number("Q")!=len(expected) or rd.number("Q")!=len(EXPECTED_METADATA):
        raise ValueError("Wrong tensor or metadata count")
    metadata={}
    for _ in EXPECTED_METADATA:
        name=rd.string()
        if name not in EXPECTED_METADATA or name in metadata:
            raise ValueError("Unexpected or duplicate metadata")
        kind=rd.number("I")
        wanted_type,wanted_value=EXPECTED_METADATA[name]
        if kind!=wanted_type:raise ValueError("Wrong metadata type")
        value=rd.string() if kind==8 else rd.number("f" if kind==6 else "I")
        if value!=wanted_value:raise ValueError("Wrong metadata value")
        metadata[name]=value
    descriptors={}
    for _ in expected:
        name=rd.string()
        if name not in expected or name in descriptors:
            raise ValueError("Unexpected or duplicate tensor")
        if rd.number("I")!=2:raise ValueError("Wrong tensor rank")
        dims=(rd.number("Q"),rd.number("Q"))
        shape=expected[name][1]
        if dims!=tuple(reversed(shape)) or rd.number("I")!=0:
            raise ValueError("Wrong tensor shape or dtype")
        offset=rd.number("Q")
        if offset%32:raise ValueError("Unaligned tensor")
        descriptors[name]=(offset,math.prod(shape)*4)
    start=(rd.pos+31)//32*32
    if start>len(raw) or any(raw[rd.pos:start]):
        raise ValueError("Invalid header padding")
    # The pinned converter emits contiguous FP32 tensors, all naturally aligned.
    cursor=0
    tensors={}
    for name,(offset,n) in sorted(descriptors.items(),key=lambda item:item[1][0]):
        if offset!=cursor or start+offset+n>len(raw):
            raise ValueError("Gap, overlap or truncated tensor")
        tensors[name]=raw[start+offset:start+offset+n]
        cursor+=n
    if start+cursor!=len(raw):raise ValueError("Unexpected trailing data")
    return metadata,tensors

def verify_payloads(raw,reference):
    metadata,tensors=parse(raw)
    if set(reference)!=set(tensors):raise ValueError("Reference tensor keys differ")
    rows=[]
    for name in sorted(tensors):
        original=reference[name]
        if not isinstance(original,bytes) or tensors[name]!=original:
            raise ValueError("Neural tensor bytes differ: "+name)
        rows.append(dict(tensor=name,source=expected_tensors()[name][0],
            shape=expected_tensors()[name][1],parameters=len(original)//4,
            sha256=sha(original),bitwise_equal=True))
    if sum(row["parameters"] for row in rows)!=229376:
        raise ValueError("Wrong parameter count")
    return dict(metadata=metadata,tensors=rows,tensor_count=len(rows),
        parameter_count=229376,maximum_absolute_difference=0.0)

def run(checkpoint,export):
    import numpy as np
    from safetensors.numpy import load
    m=json.loads(pinned(checkpoint/"manifest.json",MANIFEST_SHA,65536))
    raw_state=pinned(checkpoint/"state.safetensors",STATE_SHA,64*1024*1024)
    if m["state_sha256"]!=STATE_SHA or m["completed_steps"]!=96 or m["identity"]["arm"]!="rationale":
        raise ValueError("Wrong source checkpoint identity")
    evidence=json.loads(pinned(export/"export.json",EXPORT_SHA,65536))
    if evidence["gguf_sha256"]!=GGUF_SHA or evidence["source_parameter_sha256"]!=PARAMETER_SHA or evidence["source_state_sha256"]!=STATE_SHA or evidence["source_manifest_sha256"]!=MANIFEST_SHA:
        raise ValueError("Wrong export provenance")
    raw=pinned(export/"rationale.f32.gguf",GGUF_SHA,8*1024*1024)
    if len(raw)!=GGUF_BYTES or evidence["gguf_bytes"]!=GGUF_BYTES:
        raise ValueError("Wrong export length")
    names=m["parameter_names"]
    expected=expected_tensors()
    if len(names)!=16 or set(names)!={v[0] for v in expected.values()}:
        raise ValueError("Wrong source parameter names")
    state=load(raw_state)
    reference={}
    canonical={}
    for dest,(source,shape) in expected.items():
        value=state[f"{names.index(source)}.weight"]
        if value.shape!=shape or value.dtype!=np.dtype("float32") or not np.isfinite(value).all():
            raise ValueError("Wrong source shape, dtype or nonfinite tensor")
        data=value.astype("<f4",copy=False).tobytes(order="C")
        reference[dest]=data
        canonical[source.replace(".rationale.weight",".weight")]=data
    h=hashlib.sha256()
    for name in sorted(canonical):
        h.update(name.encode());h.update(canonical[name])
    if h.hexdigest()!=PARAMETER_SHA:raise ValueError("Wrong source neural state")
    report=verify_payloads(raw,reference)
    return dict(status="VERIFIED_BITWISE_NEURAL_EXPORT",source_manifest_sha256=MANIFEST_SHA,
        source_state_sha256=STATE_SHA,parameter_sha256=PARAMETER_SHA,gguf_sha256=GGUF_SHA,
        gguf_bytes=len(raw),official_ai_rating=None,**report)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("checkpoint",type=Path)
    p.add_argument("export",type=Path)
    args=p.parse_args()
    print(json.dumps(run(args.checkpoint,args.export),indent=2,allow_nan=False))
