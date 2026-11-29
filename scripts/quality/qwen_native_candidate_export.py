"""Bitwise verified conversion of actual retained neural candidates."""
import hashlib,json,math,subprocess,sys,shutil
from verify_qwen_gguf_tensor_export import Reader,EXPECTED_METADATA,parse as original_parse
from evaluate_qwen_rationale_gguf import MODEL
from train_qwen_neural_pilot import file_digest
PINS={
 "residual":("residual/trained/frozen_residual","f540177f8d708cd015298df2c4d237ed6ff26d4a9d1f93de2ea8294bd2188cbe","1eeb5c3d12ee892cbfbf74123a7a096c5e61db7c21f14aab7bb16298d7253794",tuple(range(20,28))),
 "trust":("trust/trained/with_trust_region","616265d68227f5275162924faf909992a8a1118d82384380a5e07584fbf0db09","e53e2e520a1c962fc77cc5412555f6e9928c37b82902e63e2e89d819f4d673c0",tuple(range(24,28))),
 "query":("projection/candidate/q_proj_continued","3c3c117d52a98f3aa9cfef8226e7e959d9e44f6f38e8e320f7b5e3eac4096815","2a46edd21c3671125c170ede2d5fe865b5251c95d99bf766e331bd252655e494",tuple(range(24,28))),
}
def expected_tensors(layers):
    if tuple(layers) not in (tuple(range(20,28)),tuple(range(24,28))):raise ValueError("Unsupported layers")
    return {f"blk.{l}.{gg}.weight.lora_{h}":(f"base_model.model.model.layers.{l}.self_attn.{pt}.lora_{h.upper()}.weight",shape)
        for l in layers for gg,pt,dim in (("attn_q","q_proj",2048),("attn_v","v_proj",1024))
        for h,shape in (("a",(8,2048)),("b",(dim,8)))}
def parse(raw,expected):
    rd=Reader(raw)
    if rd.take(4)!=b"GGUF" or rd.number("I")!=3:
        raise ValueError("Wrong GGUF version")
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


def validate_bytes(raw,expected,reference,source=None,preserve=None):
    _,actual=parse(raw,expected)
    if set(actual)!=set(reference) or any(actual[k]!=reference[k] for k in actual):
        raise ValueError("Converted factor differs")
    if preserve is not None:
        keys={k for k in source if preserve(k)}
        if not keys or not keys<=set(actual) or any(actual[k]!=source[k] for k in keys):
            raise ValueError("Frozen original factor changed")
    return dict(tensor_count=len(actual),parameter_count=sum(len(x)//4 for x in actual.values()),
        bitwise_equal=True,gguf_sha256=hashlib.sha256(raw).hexdigest(),gguf_bytes=len(raw))

def convert(name,root,out,local,upstream,original,*,pins=None,preserve_original=False):
    import numpy as np
    from safetensors.numpy import load_file
    rel,raw_sha,param_sha,layers=(PINS if pins is None else pins)[name]
    weights=root/rel/"adapter_model.safetensors"
    if not weights.is_file() or weights.stat().st_size>8*1024*1024 or file_digest(weights)!=raw_sha:raise ValueError("Unpinned weights")
    state=load_file(str(weights));expected=expected_tensors(layers)
    if set(state)!={v[0] for v in expected.values()}:raise ValueError("Wrong parameter set")
    ref={};canonical={}
    for key,(pt,shape) in expected.items():
        a=state[pt]
        if a.shape!=shape or a.dtype!=np.dtype("float32") or not np.isfinite(a).all():raise ValueError("Bad factor")
        canonical[pt]=ref[key]=a.astype("<f4",copy=False).tobytes(order="C")
    h=hashlib.sha256()
    for k in sorted(canonical):h.update(k.encode());h.update(canonical[k])
    if h.hexdigest()!=param_sha:raise ValueError("Wrong parameter digest")
    # Pinned llama.cpp converter derives general.name from the leaf directory.
    # Keep the original verified metadata value Peft for every candidate.
    peft=out/name/"peft";peft.mkdir(parents=True)
    shutil.copyfile(weights,peft/"adapter_model.safetensors")
    (peft/"adapter_config.json").write_text(json.dumps(dict(peft_type="LORA",task_type="CAUSAL_LM",
        base_model_name_or_path=MODEL,r=8,lora_alpha=16,lora_dropout=0.,bias="none",
        target_modules=["q_proj","v_proj"],layers_to_transform=list(layers),layers_pattern="layers",
        fan_in_fan_out=False,use_dora=False,use_rslora=False,rank_pattern={},alpha_pattern={})))
    gguf=out/(name+".f32.gguf")
    subprocess.run([sys.executable,str(upstream/"convert_lora_to_gguf.py"),"--base",str(local),
        "--outfile",str(gguf),"--outtype","f32",str(peft)],check=True,timeout=300)
    _,orig=original_parse(original.read_bytes())
    preserve=(lambda k:True) if name=="residual" or preserve_original else (lambda k:".attn_v." in k) if name=="query" else None
    evidence=validate_bytes(gguf.read_bytes(),expected,ref,orig,preserve)
    return gguf,dict(evidence,source_parameter_sha256=param_sha,source_file_sha256=raw_sha,layers=list(layers))
