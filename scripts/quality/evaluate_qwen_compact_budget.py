"""Read-only compact-checkpoint budget and answer-instruction isolation.

No retraining; exact #631 checkpoints and transfer prompts. Same-host 256 vs
768 original instruction and 256 answer-only instruction; separate retention.
"""
import argparse,hashlib,json,os,time
from pathlib import Path
from contextlib import nullcontext
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_rationale_checkpoints import padded_batch,completion_tokens
from qwen_rationale_curriculum import grade
import qwen_full_answer_retention as retention

REPORT="352ea700317dc3d644d79f881d3ee2a1f7c1469b18bcf804261048120ea81235"
TRAINING="6904340808310f9bc4c9e50ec3f7f409c79d6d1e9599ffbccba07a9fb97abfaa"
DEV="23a63a3edd91a949828026e0e0057775404db61a039f6cc13c750e69df5dd2ec"
PINS={"answer":("c969863eb29b678f78b5b9520e99f5cd5f06f7ddee4e916ff61ab5eb32af350c","6f3c955e2a2791fa3466899a0b176c7a05287ca25e126615a8793540e2d8f625"),
      "trace":("305f3c9e886c49319afb2097fddbaf0c96b8617b0238f93ff63631e17bfe721e","b1df0fa8d565fb65d3212f2aca4e4a252bbc49811b4cd55685956656c20ab926")}
SYSTEM=("Solve the problem using only the stated information. Keep intermediate calculations compact. "
        "On the final line write Answer: followed by the actual integer result without punctuation or Markdown.")
DIRECT=("Solve using only the stated information. Return only one line: Answer: followed by the actual integer result. "
        "Do not include intermediate steps, punctuation or Markdown.")
POLICIES=(("original256",SYSTEM,256),("original768",SYSTEM,768),("direct256",DIRECT,256))
def digest(x):return hashlib.sha256(json.dumps(x,separators=(",",":")).encode()).hexdigest()
def stable(rows):return [{k:v for k,v in r.items() if k!="batch_elapsed_ms"} for r in rows]
def compare(a,b,same_prompt=True):
    keys=("id","group","expected")+(("prompt_sha256",) if same_prompt else ())
    if not a or len(a)!=len(b) or len({x["id"] for x in a})!=len(a) or any(any(x[k]!=y[k] for k in keys) for x,y in zip(a,b,strict=True)):raise ValueError("unmatched")
    return dict(n=len(a),before=sum(x["correct"] for x in a),after=sum(x["correct"] for x in b),
        gains=sum(not x["correct"] and y["correct"] for x,y in zip(a,b)),losses=sum(x["correct"] and not y["correct"] for x,y in zip(a,b)),
        before_complete=sum(x["complete"] for x in a),after_complete=sum(x["complete"] for x in b),
        before_tokens=sum(x["tokens"] for x in a),after_tokens=sum(x["tokens"] for x in b))
def score(raw,done,expected,case=None):
    complete=bool(done and raw.strip() and not any(t in raw for t in ("<|im_start|>","<|im_end|>","<think>","</think>","<|endoftext|>")))
    correct=retention.grade(raw,case) if case is not None else grade(raw,expected)[0]
    return dict(complete=complete,correct=bool(complete and correct))

def run(out,checkpoint,source):
    import torch,transformers,peft
    from safetensors.torch import load_file
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import PeftModel,get_peft_model_state_dict
    for path,h in ((source,REPORT),(checkpoint/"training.json",TRAINING),(checkpoint/"development.json",DEV)):
        if file_digest(path)!=h:raise ValueError("archive identity")
    archived=json.loads(source.read_text());training=json.loads((checkpoint/"training.json").read_text())
    if not archived["base_reproduced"] or training["training"]!=archived["training"] or training["revision"]!=REVISION or training["base_weight_sha256"]!=BASE_HASHES:raise ValueError("lineage")
    development=json.loads((checkpoint/"development.json").read_text())
    if len(development)!=16 or len({r["id"] for r in development})!=16:raise ValueError("development")
    for n,(raw,state) in PINS.items():
        p=checkpoint/"trained"/n;cfg=json.loads((p/"adapter_config.json").read_text())
        if (cfg["r"],cfg["lora_alpha"],cfg["layers_to_transform"],cfg["target_modules"],cfg["bias"],cfg["lora_dropout"])!=(8,16,[24,25,26,27],["q_proj"],"none",0.):raise ValueError("adapter scope")
        if any(cfg.get(k) for k in ("use_rslora","use_dora","rank_pattern","alpha_pattern","modules_to_save","fan_in_fan_out")):raise ValueError("adapter extras")
        w=p/"adapter_model.safetensors";factors=load_file(str(w),device="cpu")
        if file_digest(w)!=raw or state_digest(factors)!=state or len(factors)!=8 or sum(v.numel() for v in factors.values())!=131072 or any(v.dtype!=torch.float32 or not torch.isfinite(v).all() for v in factors.values()):raise ValueError("weights")
    out.mkdir(parents=True,exist_ok=False)
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    if root.name!=REVISION or {p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}!=BASE_HASHES:raise ValueError("base hash")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):raise ValueError("architecture")
    model=PeftModel.from_pretrained(base,checkpoint/"trained"/"answer",adapter_name="answer",is_trainable=False)
    model.load_adapter(checkpoint/"trained"/"trace",adapter_name="trace",is_trainable=False)
    def verify():
        for n,(_,state) in PINS.items():
            if state_digest(get_peft_model_state_dict(model,adapter_name=n))!=state:raise ValueError("loaded weights")
    verify();model.eval();eos=tok.eos_token_id
    old={r["id"]:r for r in archived["base"]}
    suites={}
    for policy,system,cap in POLICIES:
        cases=[]
        for r in development:
            pr=tok.apply_chat_template([dict(role="system",content=system),dict(role="user",content=r["question"])],tokenize=True,add_generation_prompt=True,enable_thinking=False)
            ident=dict(id=r["id"],group=r["group"],expected=r["answer"],prompt_sha256=digest(pr))
            if policy.startswith("original") and any(ident[k]!=old[r["id"]][k] for k in ident):raise ValueError("historical prompt changed")
            cases.append((ident,pr,None))
        suites[policy]=(cap,cases)
    cases=[]
    for i,c in enumerate(retention.cases()):
        if i%8 in (0,4):
            pr=retention.prefix(tok,c);ident=dict(id="ret-"+str(i),group="retention_"+c.domain,expected=list(c.aliases),prompt_sha256=digest(pr))
            if any(ident[k]!=old[ident["id"]][k] for k in ident):raise ValueError("retention prompt changed")
            cases.append((ident,pr,c))
    if len(cases)!=8:raise ValueError("retention count")
    suites["retention256"]=(256,cases)
    def evaluate(name,policy):
        if name!="base":model.set_adapter(name)
        cap,cases=suites[policy];rows=[]
        with (model.disable_adapter() if name=="base" else nullcontext()),torch.inference_mode():
            for start in range(0,len(cases),4):
                group=cases[start:start+4];prs=[p for _,p,_ in group]
                if any(not p or len(p)+cap>2048 for p in prs):raise ValueError("prompt budget")
                ids,mask=padded_batch(prs,eos);x=torch.tensor(ids,dtype=torch.long);t=time.monotonic()
                output=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),do_sample=False,
                    temperature=None,top_p=None,top_k=None,max_new_tokens=cap,pad_token_id=eos,eos_token_id=eos,use_cache=True)
                elapsed=round((time.monotonic()-t)*1000)
                for j,(ident,_,case) in enumerate(group):
                    tokens,done=completion_tokens(output[j,x.shape[1]:].tolist(),eos,cap)
                    raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                    rows.append(dict(ident,**score(raw,done,ident["expected"],case),tokens=len(tokens),output=raw,batch_elapsed_ms=elapsed))
        return rows
    results={}
    for name in ("base","answer","trace","repeat_base"):
        results[name]={}
        for policy in suites:
            rows=evaluate("base" if name=="repeat_base" else name,policy)
            results[name][policy]=rows
            (out/(name+"-"+policy+".json")).write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
            print(name,policy,sum(x["correct"] for x in rows),"/",len(rows),flush=True)
    verify()
    exact=all(stable(results["base"][p])==stable(results["repeat_base"][p]) for p in suites)
    matched={n:{p:compare(results["base"][p],results[n][p]) for p in suites} for n in PINS}
    intervention={n:{"budget":compare(v["original256"],v["original768"]),"instruction":compare(v["original256"],v["direct256"],False)} for n,v in results.items()}
    (out/"report.json").write_text(json.dumps(dict(status="COMPLETE_PUBLIC_COMPACT_BUDGET" if exact else "BLOCKED_REPEAT_DRIFT",repeat_exact=exact,
        source_report_sha256=REPORT,checkpoint_pins=PINS,policies=[(n,c) for n,_,c in POLICIES],results=results,matched=matched,intervention=intervention,
        versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__),official_ai_rating=None,production_approved=False,
        scope="16 archived transfer prompts per policy, 8 archived retention prompts per model, 224 attempts including repeat base. CPU FP32, public diagnostic only. No training, native transfer, or independent acceptance."),indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("repeat drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","checkpoint","source"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.checkpoint,a.source)
