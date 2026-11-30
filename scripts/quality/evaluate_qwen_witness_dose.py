"""Read-only #624 LoRA dose diagnostic: forced label likelihood, not accuracy.

Frozen exact trained checkpoints; no retraining or production activation.
Distinguish near-zero update effects from incorrect decision direction.
"""
import argparse,hashlib,json,math,os,statistics,time
from pathlib import Path
from contextlib import nullcontext
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_full_answer_retention import reference_nll
import qwen_symbolic_entailment as logic
import qwen_full_answer_retention as retention

REPORT="3ea3f934a2f2f14ee368119c4ae18c40e269fbd0f5df05f94c74c14a24865300"
TRAINING="864feea52ee7868ac389eecdd255c9ae50d20218c3cf8abbc749c83ae98ebb7a"
CURRICULUM="625948540a248e9a386ff679f934f6700fc3e1db6b0b1ea4176464a6e23fe55b"
PINS={"answer":("5449f0e9f67423587d64d7f286e7be26a0e303f089c2938cc77c5e0a259dce35","3228984c9a3a29c5c113202d99572ed05c3410723b27d9a3e2fcfec4226073b1"),
      "witness":("dbd82f402b53907707a2063c92aefaf5836c01b74247606381975fb7815d6784","ff6fa141ed73e88577df7e93b1ac06cf4d83cbab6def467d2b04d84830866973")}
LABELS=("YES","NO","UNKNOWN")
SCALES=(1.,4.,8.)
SYSTEM=("Use only the given facts. You may give a brief derivation. On the final line write Answer: followed by the actual result without punctuation or Markdown. If insufficient information, use UNKNOWN.")
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def label_stats(logp,expected):
    if set(logp)!=set(LABELS) or expected not in LABELS or any(type(v) not in (float,int) or not math.isfinite(v) or v>0 for v in logp.values()):raise ValueError("label scores")
    others=[v for k,v in logp.items() if k!=expected]
    best=max(logp.values())
    return dict(margin=logp[expected]-max(others),unique_best=sum(v==best for v in logp.values())==1 and logp[expected]==best)
def compare(a,b):
    if len(a)!=len(b) or not a or len({x["id"] for x in a})!=len(a):raise ValueError("unmatched rows")
    keys=("id","group","prompt_sha256","expected")
    if any(any(x[k]!=y[k] for k in keys) for x,y in zip(a,b,strict=True)):raise ValueError("unmatched identity")
    out={}
    for g in sorted({x["group"] for x in a}):
        pairs=[(x,y) for x,y in zip(a,b,strict=True) if x["group"]==g]
        if g.startswith("retention_"):
            delta=[y["nll"]-x["nll"] for x,y in pairs]
            out[g]=dict(n=len(delta),mean_nll_change=statistics.mean(delta),max_nll_increase=max(delta))
        else:
            delta=[y["margin"]-x["margin"] for x,y in pairs]
            out[g]=dict(n=len(delta),base_best=sum(x["unique_best"] for x,y in pairs),
                candidate_best=sum(y["unique_best"] for x,y in pairs),gains=sum(not x["unique_best"] and y["unique_best"] for x,y in pairs),
                losses=sum(x["unique_best"] and not y["unique_best"] for x,y in pairs),mean_margin_change=statistics.mean(delta))
    return out
def run(out,checkpoint,source_report):
    import torch,transformers,peft
    from safetensors.torch import load_file
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import PeftModel,get_peft_model_state_dict
    if file_digest(source_report)!=REPORT or file_digest(checkpoint/"training.json")!=TRAINING:raise ValueError("source digest")
    report=json.loads(source_report.read_text());training=json.loads((checkpoint/"training.json").read_text())
    train=json.loads((checkpoint/"curriculum.json").read_text())
    if digest(train)!=CURRICULUM or training["train_sha256"]!=CURRICULUM or training["training"]!=report["training"] or not report["base_reproduced"]:raise ValueError("source lineage")
    if training["revision"]!=REVISION or training["base_weight_sha256"]!=BASE_HASHES:raise ValueError("base lineage")
    for n,(raw,state) in PINS.items():
        p=checkpoint/"trained"/n
        cfg=json.loads((p/"adapter_config.json").read_text())
        if (cfg["r"],cfg["lora_alpha"],cfg["layers_to_transform"],cfg["target_modules"],cfg["bias"],cfg["lora_dropout"])!=(8,16,[24,25,26,27],["q_proj"],"none",0.):raise ValueError("adapter scope")
        if any(cfg.get(k) for k in ("use_rslora","use_dora","rank_pattern","alpha_pattern","modules_to_save","fan_in_fan_out")):raise ValueError("adapter extras")
        w=p/"adapter_model.safetensors";factors=load_file(str(w),device="cpu")
        if file_digest(w)!=raw or state_digest(factors)!=state or len(factors)!=8 or sum(v.numel() for v in factors.values())!=131072 or any(v.dtype!=torch.float32 or not torch.isfinite(v).all() for v in factors.values()):raise ValueError("adapter identity")
    out.mkdir(parents=True,exist_ok=False)
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    if root.name!=REVISION or {p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}!=BASE_HASHES:raise ValueError("base hash")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):raise ValueError("architecture")
    model=PeftModel.from_pretrained(base,checkpoint/"trained"/"answer",adapter_name="answer",is_trainable=False)
    model.load_adapter(checkpoint/"trained"/"witness",adapter_name="witness",is_trainable=False)
    def verify():
        for n,(_,state) in PINS.items():
            if state_digest(get_peft_model_state_dict(model,adapter_name=n))!=state:raise ValueError("loaded factors")
    verify();model.eval()
    labels={n:tok.encode(" "+n,add_special_tokens=False) for n in LABELS}
    if any(not s or len(s)>8 for s in labels.values()) or len({tuple(s) for s in labels.values()})!=3:raise ValueError("label tokenization")
    def prefix(q):
        return tok.apply_chat_template([dict(role="system",content=SYSTEM),dict(role="user",content=q)],tokenize=True,add_generation_prompt=True,enable_thinking=False)+tok.encode("Answer:",add_special_tokens=False)
    cases=[(dict(id=x["id"],group="train",expected=x["answer"]),prefix(x["question"]),None) for x in train]
    for x in logic.suite():
        for i,q in enumerate(x.forms):cases.append((dict(id=x.ident+"-"+str(i),group="transfer",expected=logic.reference_answer(x)),prefix(q),None))
    for x in retention.cases():cases.append((dict(id=x.ident,group="retention_"+x.domain,expected=x.aliases[0]),retention.prefix(tok,x),tok.encode(x.aliases[0],add_special_tokens=False)+[tok.eos_token_id]))
    if len(cases)!=80 or len({tuple(pr) for _,pr,_ in cases})!=80:raise ValueError("case identity")
    for i,pr,_ in cases:i["prompt_sha256"]=digest(pr)
    def eval_arm(name,scale=None):
        if name!="base":
            model.set_adapter(name);layers=[m for m in model.modules() if hasattr(m,"lora_A") and name in m.lora_A]
            if len(layers)!=4:raise ValueError("scale scope")
            for m in layers:
                m.set_scale(name,scale)
                if m.scaling[name]!=2.*scale:raise ValueError("scale mismatch")
        t=time.monotonic();rows=[]
        with (model.disable_adapter() if name=="base" else nullcontext()),torch.inference_mode():
            for ident,pr,ref in cases:
                if ref is not None:rows.append(dict(ident,nll=reference_nll(model,pr,ref)))
                else:
                    lp={n:-reference_nll(model,pr,s)*len(s) for n,s in labels.items()}
                    rows.append(dict(ident,logp=lp,**label_stats(lp,ident["expected"])))
        return dict(rows=rows,elapsed_ms=round((time.monotonic()-t)*1000))
    results={"base":eval_arm("base")}
    for n in PINS:
        for scale in SCALES:
            key=n+"-"+str(int(scale));results[key]=eval_arm(n,scale)
            (out/(key+".json")).write_text(json.dumps(results[key],indent=2,allow_nan=False)+"\n")
    results["repeat_base"]=eval_arm("base")
    verify()
    exact=results["base"]["rows"]==results["repeat_base"]["rows"]
    result=dict(status="COMPLETE_PUBLIC_LABEL_DOSE_DIAGNOSTIC" if exact else "BLOCKED_REPEAT_DRIFT",
        base_repeat_exact=exact,scales=SCALES,labels=labels,results=results,
        comparisons={n:compare(results["base"]["rows"],v["rows"]) for n,v in results.items()},
        source_report_sha256=REPORT,checkpoint_pins=PINS,versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__),
        official_ai_rating=None,production_approved=False,
        scope="Teacher-forced Answer: prefix, 24 training/24 transfer label likelihoods, 32 independent-of-training public reference NLL controls per arm. Forced-label ranking is not free generation; dose changes not production candidates.")
    (out/"report.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("repeat drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","checkpoint","source_report"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.checkpoint,a.source_report)
