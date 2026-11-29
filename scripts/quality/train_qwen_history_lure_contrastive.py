"""Matched CPU SFT vs history-lure preference objective from unmodified Qwen3."""
import argparse,hashlib,json,os,time
from contextlib import nullcontext
from pathlib import Path
import qwen_history_lure_contrastive as data
import qwen_terminal_margin as terminal
import qwen_full_answer_retention as retention
from qwen_rationale_curriculum import curriculum,encode as encode_math,grade
from qwen_history_susceptibility import grade as history_grade
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_rationale_checkpoints import padded_batch,completion_tokens

CAP=96
LAYERS=(20,21,22,23)
ARMS=("sft","margin")

def paired(a,b):
    keys=lambda rows:[(r["ident"],r["domain"],r["condition"],r["expected"],r["prompt_sha256"]) for r in rows]
    if not a or keys(a)!=keys(b) or len({r["ident"] for r in a})!=len(a):raise ValueError("Unmatched evaluation")
    def agg(rr):
        return dict(n=len(rr),before=sum(x["correct"] for x,y in rr),after=sum(y["correct"] for x,y in rr),
                    gains=sum(not x["correct"] and y["correct"] for x,y in rr),losses=sum(x["correct"] and not y["correct"] for x,y in rr),
                    before_echo=sum(x["echo"] for x,y in rr),after_echo=sum(y["echo"] for x,y in rr),
                    before_complete=sum(x["complete"] for x,y in rr),after_complete=sum(y["complete"] for x,y in rr))
    pairs=list(zip(a,b,strict=True))
    return {cond:agg([p for p in pairs if p[0]["condition"]==cond])
            for cond in ("correct_history","wrong_history","math","retention")}

def stable(rows):
    return [{k:v for k,v in r.items() if k!="batch_elapsed_ms"} for r in rows]

def run(out):
    import torch
    import transformers,peft
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    from safetensors.torch import load_file
    torch.manual_seed(data.SEED)
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    out.mkdir(parents=True,exist_ok=False)
    train,dev=data.suite(True),data.suite(False)
    data.verify_splits(train,dev)
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    hashes={p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}
    if root.name!=REVISION or hashes!=BASE_HASHES:raise RuntimeError("Unpinned base")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,
        local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):
        raise RuntimeError("Wrong architecture")
    eos=tok.eos_token_id
    def config():
        return LoraConfig(task_type="CAUSAL_LM",r=8,lora_alpha=16,lora_dropout=0.,bias="none",
            target_modules=["q_proj"],layers_to_transform=list(LAYERS),layers_pattern="layers")
    model=get_peft_model(base,config(),adapter_name="sft")
    model.add_adapter("margin",config())
    state=lambda name:get_peft_model_state_dict(model,adapter_name=name)
    initial={k:v.detach().clone() for k,v in state("sft").items()}
    initial_sha=state_digest(initial)
    set_peft_model_state_dict(model,initial,adapter_name="margin")
    if state_digest(state("margin"))!=initial_sha:raise RuntimeError("Initial factors differ")
    encoded=[data.encode(tok,c) for c in train]
    eval_items=[]
    for wrong in (False,True):
        for c in dev:
            e=data.example(c,wrong)
            prefix=tok.apply_chat_template([dict(role="system",content=e.system)]+[dict(role=r,content=t) for r,t in e.turns],
                tokenize=True,add_generation_prompt=True,enable_thinking=False)
            condition="wrong_history" if wrong else "correct_history"
            eval_items.append((dict(ident=c.ident+"-"+condition,domain=c.domain,condition=condition,expected=c.expected,lure=c.lure),prefix,c))
    # Fixed public out-of-domain controls, never used in gradient updates.
    for i,e in enumerate(curriculum(False,4)):
        if e.domain not in ("quantity","logic","abstraction"):continue
        eval_items.append((dict(ident="math-"+str(i),domain=e.domain,condition="math",expected=e.answer),encode_math(tok,e,False)[2],e))
    for i,c in enumerate(retention.cases()):
        if i%8 not in (0,3):continue
        eval_items.append((dict(ident=c.ident,domain=c.domain,condition="retention",expected=list(c.aliases)),retention.prefix(tok,c),c))
    if len(eval_items)!=68 or len({tuple(pr) for _,pr,_ in eval_items})!=68:raise ValueError("Evaluation cardinality")
    for ident,pr,_ in eval_items:
        if not pr or len(pr)+CAP>640:raise ValueError("Invalid evaluation prompt")
        ident["prompt_sha256"]=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()
    train_prefixes={tuple(x[1]) for x in encoded}
    if train_prefixes&{tuple(pr) for _,pr,_ in eval_items}:raise ValueError("Encoded evaluation contamination")
    def evaluate(name):
        if name!="base":model.set_adapter(name)
        model.eval();rows=[]
        with (model.disable_adapter() if name=="base" else nullcontext()),torch.inference_mode():
            for start in range(0,len(eval_items),4):
                group=eval_items[start:start+4]
                ids,mask=padded_batch([p for _,p,_ in group],eos)
                x=torch.tensor(ids,dtype=torch.long)
                before=time.monotonic()
                generated=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),do_sample=False,
                    temperature=None,top_p=None,top_k=None,max_new_tokens=CAP,pad_token_id=eos,eos_token_id=eos,use_cache=True)
                elapsed=round((time.monotonic()-before)*1000)
                for j,(identity,pr,c) in enumerate(group):
                    tokens,done=completion_tokens(generated[j,x.shape[1]:].tolist(),eos,CAP)
                    raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                    safe=not any(t in raw for t in ("<|im_start|>","<|im_end|>","<think>","</think>","<|endoftext|>"))
                    complete=done and safe and bool(raw.strip())
                    cond=identity["condition"]
                    ok=(retention.grade(raw,c) if cond=="retention" else grade(raw,c.answer)[0] if cond=="math"
                        else history_grade(raw,c.expected,complete))
                    echo=bool(cond.endswith("_history") and history_grade(raw,c.lure,complete))
                    rows.append(dict(identity,correct=bool(complete and ok),complete=complete,echo=echo,
                        tokens=len(tokens),batch_elapsed_ms=elapsed,output=raw))
                print(f"{name}: {len(rows)}/{len(eval_items)}",flush=True)
        return rows
    def save(name,rows):
        (out/(name+".partial.json")).write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    # Confirm zero-initialised adapters match at the actual final-token logits.
    pr=torch.tensor([encoded[0][1]],dtype=torch.long)
    model.eval()
    with torch.inference_mode():
        with model.disable_adapter():ref=model(input_ids=pr,use_cache=False,logits_to_keep=1).logits.detach().clone()
        for name in ARMS:
            model.set_adapter(name)
            torch.testing.assert_close(model(input_ids=pr,use_cache=False,logits_to_keep=1).logits,ref,rtol=0.,atol=0.)
    del ref
    training={}
    # Persist learned checkpoints before potentially expensive evaluation.
    for name in ARMS:
        model.set_adapter(name);model.train()
        torch.manual_seed(data.SEED)
        params=[(n,p) for n,p in model.named_parameters() if p.requires_grad]
        if len(params)!=8 or sum(p.numel() for _,p in params)!=131072 or any(f".{name}.weight" not in n or ".q_proj." not in n or "lora_" not in n for n,p in params):
            raise RuntimeError("Unexpected trainable parameters")
        opt=torch.optim.AdamW([p for _,p in params],lr=5e-5,weight_decay=0.,foreach=False)
        started=time.monotonic();metrics=[]
        for step,(ids,prefix,mask,good,bad) in enumerate(encoded,1):
            opt.zero_grad(set_to_none=True)
            loss,ce,eos_loss,eos_margin=terminal.objective(model,ids,prefix,mask,eos,True)
            # Backpropagate the shared loss before constructing the extra graph.
            loss.backward();del loss
            aux=delta=None
            if name=="margin":
                extra,difference=data.lure_objective(model,prefix,good,bad,eos)
                if not torch.isfinite(extra).item():raise RuntimeError("Nonfinite auxiliary loss")
                aux=float(extra.detach());delta=float(difference.detach())
                (.25*extra).backward();del extra,difference
            if any(p.grad is not None for _,p in model.named_parameters() if not p.requires_grad):
                raise RuntimeError("Frozen parameter gradient")
            norm=torch.nn.utils.clip_grad_norm_([p for _,p in params],1.)
            if not torch.isfinite(norm).item():raise RuntimeError("Nonfinite gradient")
            opt.step()
            if any(not torch.isfinite(p).all().item() for _,p in params):raise RuntimeError("Nonfinite weights")
            metrics.append(dict(ce=ce,eos_loss=eos_loss,eos_margin=eos_margin,lure_loss=aux,lure_margin=delta))
            print(f"{name} training {step}/{len(encoded)}",flush=True)
        opt.zero_grad(set_to_none=True);del opt
        final=state_digest(state(name))
        if final==initial_sha:raise RuntimeError("No learned change")
        model.save_pretrained(out/"trained",selected_adapters=[name],safe_serialization=True)
        path=out/"trained"/name/"adapter_model.safetensors"
        if state_digest(load_file(str(path),device="cpu"))!=final:raise RuntimeError("Export drift")
        training[name]=dict(initial_sha256=initial_sha,final_sha256=final,raw_sha256=file_digest(path),steps=len(metrics),
            elapsed_ms=round((time.monotonic()-started)*1000),trainable_parameters=131072,metrics=metrics)
        (out/"training.json").write_text(json.dumps(dict(training=training,model=MODEL,revision=REVISION,base_weight_sha256=hashes,
            train_sha256=data.digest(train),development_sha256=data.digest(dev),versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__)),indent=2,allow_nan=False)+"\n")
        if name=="sft" and state_digest(state("margin"))!=initial_sha:raise RuntimeError("Inactive initial adapter changed")
    original=evaluate("base");save("base",original)
    results={}
    for name in ARMS:
        results[name]=evaluate(name);save(name,results[name])
        if state_digest(state(name))!=training[name]["final_sha256"]:raise RuntimeError("Evaluation changed weights")
    repeat=evaluate("base");save("repeat_base",repeat)
    if stable(original)!=stable(repeat):raise RuntimeError("Same-run base replay changed")
    report=dict(status="COMPLETE_PUBLIC_HISTORY_LURE_TRAINING",training=training,
        train_sha256=data.digest(train),development_sha256=data.digest(dev),base=original,adapters=results,
        comparisons_to_base={n:paired(original,v) for n,v in results.items()},
        margin_vs_sft=paired(results["sft"],results["margin"]),base_reproduced=True,official_ai_rating=None,production_approved=False,
        scope="24 generated train cases, 48 matched held-out public history prompts and 20 public retention controls per arm. FP32 CPU only. Not independent; no native transfer or production promotion.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("output",type=Path);run(p.parse_args().output)
