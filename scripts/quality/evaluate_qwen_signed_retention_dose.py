"""Read-only dose isolation for #637 SFT; preserve free generation and uncertainty."""
import argparse,hashlib,json,math,os,time
from contextlib import nullcontext
from pathlib import Path
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_rationale_checkpoints import padded_batch,completion_tokens
from qwen_rationale_curriculum import grade
import qwen_full_answer_retention as retention
import qwen_symbolic_entailment as logic

REPORT="3ea3f934a2f2f14ee368119c4ae18c40e269fbd0f5df05f94c74c14a24865300"
TRAINING="864feea52ee7868ac389eecdd255c9ae50d20218c3cf8abbc749c83ae98ebb7a"
CURRICULUM="625948540a248e9a386ff679f934f6700fc3e1db6b0b1ea4176464a6e23fe55b"
RAW="5449f0e9f67423587d64d7f286e7be26a0e303f089c2938cc77c5e0a259dce35"
STATE="3228984c9a3a29c5c113202d99572ed05c3410723b27d9a3e2fcfec4226073b1"
SYSTEM=("Use only the given facts. You may give a brief derivation. On the final line write Answer: followed by the actual result without punctuation or Markdown. If insufficient information, use UNKNOWN.")
LABELS=("YES","NO","UNKNOWN")
SEED=8137201
CAP=256
SCALES=(0.25,0.5,0.75,1.0)
NEW_REPORT="c81b3f863341b28161de203807ba13c19aaa58aef6dff2f56f8aee3291a6c130"
NEW_RAW="b5a255d37221d6bb4810738c28f16778003bff06cbf2ab9f9040b64d2388607c"
NEW_STATE="cdbb2364e48d5ce036dd755b10548ce558bdcc0d402aad85d6bc485aa89a6b9b"

def digest(obj,sort=False):
    return hashlib.sha256(json.dumps(obj,sort_keys=sort,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def compare(a,b):
    keys=("id","group","expected","prompt_sha256")
    if not a or len(a)!=len(b) or len({x["id"] for x in a})!=len(a) or any(any(x[k]!=y[k] for k in keys) for x,y in zip(a,b,strict=True)):raise ValueError("case alignment")
    out={}
    for g in sorted({x["group"] for x in a}):
        pairs=[(x,y) for x,y in zip(a,b) if x["group"]==g]
        out[g]=dict(n=len(pairs),before=sum(x["correct"] for x,y in pairs),after=sum(y["correct"] for x,y in pairs),
            gains=sum(not x["correct"] and y["correct"] for x,y in pairs),losses=sum(x["correct"] and not y["correct"] for x,y in pairs),
            before_complete=sum(x["complete"] for x,y in pairs),after_complete=sum(y["complete"] for x,y in pairs))
        if g.startswith("logic_"):
            out[g].update(label_before=sum(x["label_best"]==x["expected"] for x,y in pairs),label_after=sum(y["label_best"]==y["expected"] for x,y in pairs),
                label_gains=sum(x["label_best"]!=x["expected"] and y["label_best"]==y["expected"] for x,y in pairs),
                label_losses=sum(x["label_best"]==x["expected"] and y["label_best"]!=y["expected"] for x,y in pairs))
    return out

def stable(rows):return [{k:v for k,v in x.items() if k!="batch_elapsed_ms"} for x in rows]

def run(out,checkpoint,source,recovered):
    import torch,transformers,peft
    from safetensors.torch import load_file
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import PeftModel,get_peft_model_state_dict
    if file_digest(source)!=REPORT or file_digest(checkpoint/"training.json")!=TRAINING:raise ValueError("source hash")
    report=json.loads(source.read_text());meta=json.loads((checkpoint/"training.json").read_text())
    train=json.loads((checkpoint/"curriculum.json").read_text())
    if digest(train,True)!=CURRICULUM or meta["train_sha256"]!=CURRICULUM or meta["training"]!=report["training"] or not report["base_reproduced"] or meta["revision"]!=REVISION or meta["base_weight_sha256"]!=BASE_HASHES:raise ValueError("source lineage")
    if len(train)!=24 or any(sum(x["answer"]==n for x in train)!=8 for n in LABELS):raise ValueError("unbalanced training")
    path=checkpoint/"trained"/"answer";cfg=json.loads((path/"adapter_config.json").read_text())
    if (cfg["r"],cfg["lora_alpha"],cfg["layers_to_transform"],cfg["target_modules"],cfg["bias"],cfg["lora_dropout"])!=(8,16,[24,25,26,27],["q_proj"],"none",0.):raise ValueError("scope")
    if any(cfg.get(k) for k in ("use_rslora","use_dora","rank_pattern","alpha_pattern","modules_to_save","fan_in_fan_out")):raise ValueError("extras")
    raw=path/"adapter_model.safetensors";factors=load_file(str(raw),device="cpu")
    if file_digest(raw)!=RAW or state_digest(factors)!=STATE or len(factors)!=8 or sum(v.numel() for v in factors.values())!=131072 or any(v.dtype!=torch.float32 or not torch.isfinite(v).all() for v in factors.values()):raise ValueError("checkpoint")
    if file_digest(recovered/"report.json")!=NEW_REPORT:raise ValueError("continuation report")
    prior=json.loads((recovered/"report.json").read_text())
    if not prior["base_repeat_exact"] or prior["source_weight_sha256"]!=RAW or prior["training"]["sft"]["final_sha256"]!=NEW_STATE:raise ValueError("continuation lineage")
    new_path=recovered/"trained"/"sft"
    new_raw=new_path/"adapter_model.safetensors"
    new_factors=load_file(str(new_raw),device="cpu")
    new_cfg=json.loads((new_path/"adapter_config.json").read_text())
    if {k:v for k,v in new_cfg.items() if k!="inference_mode"}!={k:v for k,v in cfg.items() if k!="inference_mode"} or file_digest(new_raw)!=NEW_RAW or state_digest(new_factors)!=NEW_STATE or len(new_factors)!=8 or sum(v.numel() for v in new_factors.values())!=131072 or any(v.dtype!=torch.float32 or not torch.isfinite(v).all() for v in new_factors.values()):raise ValueError("continuation weights or configuration")
    out.mkdir(parents=True,exist_ok=False)
    torch.manual_seed(SEED);torch.set_num_threads(min(4,os.cpu_count() or 1))
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    if root.name!=REVISION or {p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}!=BASE_HASHES:raise ValueError("base hash")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):raise ValueError("architecture")
    eos=tok.eos_token_id
    model=PeftModel.from_pretrained(base,path,adapter_name="initial",is_trainable=False)
    model.load_adapter(new_path,adapter_name="sft",is_trainable=False)
    state=lambda n:state_digest(get_peft_model_state_dict(model,adapter_name=n))
    if state("initial")!=STATE or state("sft")!=NEW_STATE:raise ValueError("initial mismatch")
    label_tokens={n:tok.encode(" "+n,add_special_tokens=False) for n in LABELS}
    if any(len(v)!=1 for v in label_tokens.values()):raise ValueError("label tokenisation")
    label_ids=tuple(v[0] for v in label_tokens.values())
    if len(set(label_ids))!=3:raise ValueError("label IDs")
    answer_prefix=tok.encode("Answer:",add_special_tokens=False)
    def prefix(q):return tok.apply_chat_template([dict(role="system",content=SYSTEM),dict(role="user",content=q)],tokenize=True,add_generation_prompt=True,enable_thinking=False)
    encoded=[]
    for row in train:
        pr=prefix(row["question"]);suffix=tok.encode("Answer: "+row["answer"],add_special_tokens=False)+[eos]
        if suffix!=answer_prefix+label_tokens[row["answer"]]+[eos] or len(pr)+len(suffix)>512:raise ValueError("answer boundary")
        encoded.append((pr,suffix))
    dev=[]
    for c in logic.suite():
        for i,q in enumerate(c.forms):
            expected=logic.reference_answer(c)
            dev.append((dict(id=c.ident+"-"+str(i),group="logic_"+expected,expected=expected),prefix(q),None))
    for i,c in enumerate(retention.cases()):
        if i%8 in (0,3):dev.append((dict(id="ret-"+str(i),group="retention_"+c.domain,expected=list(c.aliases)),retention.prefix(tok,c),c))
    if len(dev)!=32 or len({tuple(p) for _,p,_ in dev})!=32 or {tuple(p) for p,_ in encoded}&{tuple(p) for _,p,_ in dev}:raise ValueError("split")
    for ident,pr,_ in dev:ident["prompt_sha256"]=digest(pr)
    old=prior["results"]["base"]
    if [(a["id"],a["group"],a["expected"],a["prompt_sha256"]) for a,_,_ in dev]!=[(a["id"],a["group"],a["expected"],a["prompt_sha256"]) for a in old]:raise ValueError("archived case identity")
    def evaluate(name,scale=1.):
        if name!="base":
            model.set_adapter(name)
            layers=[m for m in model.modules() if hasattr(m,"lora_A") and name in m.lora_A]
            if len(layers)!=4:raise ValueError("scale scope")
            for m in layers:
                m.set_scale(name,scale)
                if m.scaling[name]!=2.*scale:raise ValueError("scale mismatch")
        model.eval();rows=[]
        with (model.disable_adapter() if name=="base" else nullcontext()),torch.inference_mode():
            for start in range(0,len(dev),4):
                group=dev[start:start+4];ids,mask=padded_batch([p for _,p,_ in group],eos);x=torch.tensor(ids,dtype=torch.long);t=time.monotonic()
                result=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),do_sample=False,
                    temperature=None,top_p=None,top_k=None,max_new_tokens=CAP,pad_token_id=eos,eos_token_id=eos,use_cache=True)
                elapsed=round((time.monotonic()-t)*1000)
                for j,(ident,pr,c) in enumerate(group):
                    tokens,done=completion_tokens(result[j,x.shape[1]:].tolist(),eos,CAP)
                    raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                    complete=bool(done and raw.strip() and not any(t in raw for t in ("<|im_start|>","<|im_end|>","<think>","</think>","<|endoftext|>")))
                    ok=retention.grade(raw,c) if c is not None else grade(raw,ident["expected"])[0]
                    row=dict(ident,correct=bool(complete and ok),complete=complete,tokens=len(tokens),output=raw,batch_elapsed_ms=elapsed)
                    if c is None:
                        p=torch.tensor([pr+answer_prefix],dtype=torch.long)
                        logits=model(input_ids=p,attention_mask=torch.ones_like(p),use_cache=False,logits_to_keep=1).logits[0,-1].float()
                        lp=torch.log_softmax(logits,dim=-1)
                        scores={n:float(lp[label_tokens[n][0]]) for n in LABELS}
                        if any(not math.isfinite(v) for v in scores.values()):raise ValueError("scores")
                        best=max(scores.values())
                        row.update(label_logp=scores,label_best=next((n for n,v in scores.items() if v==best),None) if sum(v==best for v in scores.values())==1 else None)
                    rows.append(row)
        return rows
    results={}
    arms=[("base","base",1.),("initial","initial",1.)]+[("sft-"+str(s),"sft",s) for s in SCALES]+[("repeat_base","base",1.)]
    for key,n,scale in arms:
        results[key]=evaluate(n,scale)
        (out/(key+".json")).write_text(json.dumps(results[key],indent=2,allow_nan=False)+"\n")
        print(key,sum(x["correct"] for x in results[key]),"/32",flush=True)
    exact=stable(results["base"])==stable(results["repeat_base"])
    if state("initial")!=STATE or state("sft")!=NEW_STATE:raise ValueError("evaluation weight drift")
    comparisons={n:compare(results["base"],rows) for n,rows in results.items() if n!="base"}
    (out/"report.json").write_text(json.dumps(dict(status="COMPLETE_PUBLIC_SIGNED_RETENTION_DOSE" if exact else "BLOCKED_REPEAT_DRIFT",
        base_repeat_exact=exact,source_report_sha256=NEW_REPORT,source_weight_sha256=NEW_RAW,scales=SCALES,labels=label_tokens,results=results,
        versus_base=comparisons,versus_initial={n:compare(results["initial"],rows) for n,rows in results.items() if n.startswith("sft-")},
        archive_replay={n:stable(results[k])==stable(prior["results"][n]) for n,k in (("base","base"),("initial","initial"),("sft","sft-1.0"))},
        versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__),official_ai_rating=None,production_approved=False,
        scope="Exact #637 SFT checkpoint at four scales, original parent and repeated base; 24 reused transfer and8 retention prompts, 224 free-generation attempts plus168 label comparisons. Scale affects whole adapter, not continuation delta alone. No training, independent material or native transfer."),indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("repeat drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","checkpoint","source","recovered"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.checkpoint,a.source,a.recovered)
