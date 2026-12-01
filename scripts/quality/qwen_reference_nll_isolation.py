"""Isolate archived FP32 reference-loss drift without changing the replay gate."""
import argparse,hashlib,json,math,os,platform,statistics,time
from pathlib import Path
import qwen_full_answer_retention as suite
from qwen_weighted_budget import pinned_json
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_full_answer_retention import reference_nll

OLD_SHA="7db2fe89c3bd93bad702c228411957b30ffc1856e7dd76bef81d928b7f883d0b"
NEW_SHA="2a411a44131f731b8e561e44d86dbe8ca059ec8e155c6c29cf718a5650555d90"
WEIGHT_SHA="7809c7f80fc51c899b05dc66c4447907c6a756fdb45c00a4ebac6012ad5df9ed"
PARAM_SHA="afcafc7fb86c4e3aaaff56e186b0961a55565783774b3065a5c3e55250671283"
KEYS=("ident","domain","expected","prompt_sha256")

def compare(a,b,*,archived=False):
    if len(a)!=32 or len(b)!=32 or len({r["ident"] for r in a})!=32:
        raise ValueError("Wrong case count")
    deltas=[]
    for x,y in zip(a,b,strict=True):
        if any(k not in x or k not in y or x[k]!=y[k] for k in KEYS):
            raise ValueError("Unmatched prompt")
        if archived and {k:v for k,v in x.items() if k not in ("reference_nll","batch_elapsed_ms")}!={k:v for k,v in y.items() if k not in ("reference_nll","batch_elapsed_ms")}:
            raise ValueError("Non-NLL archive drift")
        for row in (x,y):
            v=row["reference_nll"]
            if type(v) not in (float,int) or not math.isfinite(v) or v<0:raise ValueError("Invalid loss")
        deltas.append(y["reference_nll"]-x["reference_nll"])
    return dict(exact=all(d==0 for d in deltas),different=sum(d!=0 for d in deltas),
                mean_absolute=statistics.mean(map(abs,deltas)),max_absolute=max(map(abs,deltas)),
                mean_signed=statistics.mean(deltas),deltas=deltas)

def archives(old_path,new_path):
    old=pinned_json(old_path,OLD_SHA)
    new=pinned_json(new_path,NEW_SHA)
    for doc in (old,new):
        if (doc["model"],doc["revision"],doc["base_weight_sha256"])!=(MODEL,REVISION,BASE_HASHES):
            raise ValueError("Archive model mismatch")
    if old["adapters"]["with_margin"]["training"]["final_parameter_sha256"]!=PARAM_SHA or new["source_parameter_sha256"]!=PARAM_SHA:
        raise ValueError("Archive adapter mismatch")
    if new["archived_source_reproduced"] is not False:raise ValueError("Missing failed gate")
    a=old["adapters"]["with_margin"]["knowledge_rows"]
    b=new["source_knowledge"]
    return a,b,compare(a,b,archived=True)

def run(out,old_path,new_path,adapter):
    import torch,transformers,peft
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import PeftModel,get_peft_model_state_dict
    from safetensors.torch import load_file
    from qwen_frozen_layer_residual import partition
    out.mkdir(parents=True,exist_ok=False)
    a,b,drift=archives(old_path,new_path)
    weight=adapter/"adapter_model.safetensors"
    if not weight.is_file() or not 0<weight.stat().st_size<=4*1024*1024 or file_digest(weight)!=WEIGHT_SHA:
        raise ValueError("Wrong learned weights")
    cfg=json.loads((adapter/"adapter_config.json").read_text())
    if cfg["r"]!=8 or cfg["lora_alpha"]!=16 or sorted(cfg["target_modules"])!=["q_proj","v_proj"] or sorted(cfg["layers_to_transform"])!=list(range(20,28)) or cfg["bias"]!="none" or cfg["peft_type"]!="LORA" or cfg["task_type"]!="CAUSAL_LM" or cfg.get("use_rslora",False) or cfg.get("use_dora",False) or cfg.get("rank_pattern") or cfg.get("alpha_pattern") or cfg.get("fan_in_fan_out",False) or cfg.get("modules_to_save") or cfg.get("lora_dropout")!=0:
        raise ValueError("Wrong adapter config")
    state=load_file(str(weight),device="cpu")
    partition(state,tuple(range(20,28)))
    if state_digest(state)!=PARAM_SHA:raise ValueError("Wrong learned factors")
    torch.set_num_threads(4)
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    if root.name!=REVISION or {p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}!=BASE_HASHES:raise ValueError("Wrong base")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,
        local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):
        raise ValueError("Wrong architecture")
    model=PeftModel.from_pretrained(base,adapter,is_trainable=False)
    if state_digest(get_peft_model_state_dict(model))!=PARAM_SHA:raise ValueError("Load changed factors")
    model.eval()
    prompts=[]
    for c,x,y in zip(suite.cases(),a,b,strict=True):
        pr=suite.prefix(tok,c);ref=tok.encode(c.aliases[0],add_special_tokens=False)+[tok.eos_token_id]
        identity=dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),prompt_sha256=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest())
        if any(identity[k]!=x[k] or identity[k]!=y[k] for k in KEYS) or not 2<=len(ref)<=32:
            raise ValueError("Reference identity mismatch")
        prompts.append((identity,pr,ref))
    # Same model and token sequence; vary only intra-op thread count.
    results={}
    for name,threads in (("four",4),("one",1),("two",2),("repeat_four",4)):
        torch.set_num_threads(threads)
        if torch.get_num_threads()!=threads:raise RuntimeError("Thread setting failed")
        started=time.monotonic();rows=[]
        with torch.inference_mode():
            for identity,pr,ref in prompts:
                rows.append(dict(identity,reference_nll=reference_nll(model,pr,ref)))
        results[name]=dict(threads=threads,elapsed_ms=round((time.monotonic()-started)*1000),rows=rows)
        (out/(name+".partial.json")).write_text(json.dumps(results[name],indent=2,allow_nan=False)+"\n")
    if state_digest(get_peft_model_state_dict(model))!=PARAM_SHA or file_digest(weight)!=WEIGHT_SHA:
        raise RuntimeError("Adapter changed")
    cpu=Path("/proc/cpuinfo")
    model_names=sorted({line.split(":",1)[1].strip() for line in cpu.read_text().splitlines() if line.startswith("model name")}) if cpu.exists() else []
    baseline=results["four"]["rows"]
    comparisons={name:compare(baseline,v["rows"]) for name,v in results.items()}
    report=dict(status="PUBLIC_NLL_THREAD_DIAGNOSTIC",archive_drift=drift,archived_gate_passed=False,
        environment=dict(cpu=model_names,platform=platform.platform(),cpu_count=os.cpu_count(),
            torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__,
            torch_config=torch.__config__.show(),interop_threads=torch.get_num_interop_threads()),
        results=results,same_host=comparisons,against_original={n:compare(a,v["rows"]) for n,v in results.items()},
        against_recovery={n:compare(b,v["rows"]) for n,v in results.items()},
        official_ai_rating=None,production_approved=False,
        scope="Teacher-forced reference NLL only; not generated accuracy. Same-host threads do not establish historical CPU causality. Exact historical failure preserved; no tolerance or promotion change.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("output","original","recovery","adapter"):p.add_argument(name,type=Path)
    a=p.parse_args();run(a.output,a.original,a.recovery,a.adapter)
