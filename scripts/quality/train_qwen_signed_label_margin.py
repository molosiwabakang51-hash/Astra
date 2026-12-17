"""Matched continuation of exact #624 answer adapter using a three-label objective.

Full vocabulary CE is retained in both arms; auxiliary conditional CE on the
answer label is the sole intervention. Public development only.
"""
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
STEPS=48
LR=2e-4

def digest(obj,sort=False):
    return hashlib.sha256(json.dumps(obj,sort_keys=sort,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def objective(logits,targets,label_index,label_ids,auxiliary):
    import torch
    import torch.nn.functional as F
    if logits.ndim!=2 or targets.ndim!=1 or logits.shape[0]!=len(targets) or not 0<=label_index<len(targets) or len(set(label_ids))!=3 or int(targets[label_index]) not in label_ids or auxiliary not in (0.,1.):raise ValueError("label objective contract")
    full=F.cross_entropy(logits.float(),targets)
    restricted=F.cross_entropy(logits[label_index,list(label_ids)].float()[None,:],
        torch.tensor([label_ids.index(int(targets[label_index]))],device=logits.device))
    return full+auxiliary*restricted,full,restricted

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

def run(out,checkpoint,source):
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
    out.mkdir(parents=True,exist_ok=False)
    torch.manual_seed(SEED);torch.set_num_threads(min(4,os.cpu_count() or 1))
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    if root.name!=REVISION or {p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}!=BASE_HASHES:raise ValueError("base hash")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):raise ValueError("architecture")
    eos=tok.eos_token_id
    model=PeftModel.from_pretrained(base,path,adapter_name="initial",is_trainable=False)
    for name in ("sft","contrastive"):model.load_adapter(path,adapter_name=name,is_trainable=True)
    state=lambda n:state_digest(get_peft_model_state_dict(model,adapter_name=n))
    if any(state(n)!=STATE for n in ("initial","sft","contrastive")):raise ValueError("initial mismatch")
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
    training={}
    for n,weight in (("sft",0.),("contrastive",1.)):
        model.set_adapter(n);model.train();torch.manual_seed(SEED)
        params=[(k,p) for k,p in model.named_parameters() if p.requires_grad]
        if len(params)!=8 or sum(p.numel() for _,p in params)!=131072 or any(f".{n}.weight" not in k or ".q_proj." not in k for k,p in params):raise ValueError("trainable scope")
        opt=torch.optim.AdamW([p for _,p in params],lr=LR,weight_decay=0.,foreach=False)
        losses=[];t=time.monotonic()
        for i in range(STEPS):
            pr,suffix=encoded[i%len(encoded)];x=torch.tensor([pr+suffix],dtype=torch.long)
            opt.zero_grad(set_to_none=True)
            logits=model(input_ids=x,attention_mask=torch.ones_like(x),use_cache=False,logits_to_keep=len(suffix)+1).logits[0,:-1]
            loss,full,aux=objective(logits,torch.tensor(suffix),len(answer_prefix),label_ids,weight)
            if not torch.isfinite(loss):raise ValueError("nonfinite loss")
            loss.backward()
            if any(p.grad is not None for _,p in model.named_parameters() if not p.requires_grad):raise ValueError("frozen gradient")
            if not torch.isfinite(torch.nn.utils.clip_grad_norm_([p for _,p in params],1.)):raise ValueError("gradient")
            opt.step();losses.append([float(v.detach()) for v in (loss,full,aux)])
            del logits,loss,full,aux
            if any(not torch.isfinite(p).all() for _,p in params):raise ValueError("nonfinite weights")
            print(n,i+1,STEPS,flush=True)
        opt.zero_grad(set_to_none=True);del opt
        final=state(n)
        if final==STATE or state("initial")!=STATE or (n=="sft" and state("contrastive")!=STATE):raise ValueError("weight drift")
        model.save_pretrained(out/"trained",selected_adapters=[n],safe_serialization=True)
        w=out/"trained"/n/"adapter_model.safetensors"
        if state_digest(load_file(str(w),device="cpu"))!=final:raise ValueError("saved weights")
        training[n]=dict(initial_sha256=STATE,final_sha256=final,raw_sha256=file_digest(w),steps=STEPS,learning_rate=LR,auxiliary=weight,losses=losses,elapsed_ms=round((time.monotonic()-t)*1000))
        (out/"training.json").write_text(json.dumps(training,indent=2,allow_nan=False)+"\n")
    def evaluate(name):
        if name!="base":model.set_adapter(name)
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
    for n in ("base","initial","sft","contrastive","repeat_base"):
        results[n]=evaluate("base" if n=="repeat_base" else n)
        (out/(n+".json")).write_text(json.dumps(results[n],indent=2,allow_nan=False)+"\n")
        print(n,sum(x["correct"] for x in results[n]),"/32",flush=True)
    exact=stable(results["base"])==stable(results["repeat_base"])
    if state("initial")!=STATE or any(state(n)!=training[n]["final_sha256"] for n in training):raise ValueError("evaluation weight drift")
    (out/"report.json").write_text(json.dumps(dict(status="COMPLETE_PUBLIC_SIGNED_LABEL_MARGIN" if exact else "BLOCKED_REPEAT_DRIFT",
        base_repeat_exact=exact,source_report_sha256=REPORT,source_weight_sha256=RAW,training=training,labels=label_tokens,results=results,
        versus_initial={n:compare(results["initial"],results[n]) for n in training},contrastive_vs_sft=compare(results["sft"],results["contrastive"]),
        versus_base={n:compare(results["base"],results[n]) for n in results if n!="base"},
        versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__),official_ai_rating=None,production_approved=False,
        scope="Same exact #624 answer checkpoint, 24 balanced public training cases repeated twice, ordinary CE vs CE plus conditional three-label CE, 24 reused public transfer and8 retention prompts, 160 free-generation attempts plus120 forced label comparisons. No new independent material or native transfer."),indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("repeat drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","checkpoint","source"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.checkpoint,a.source)
