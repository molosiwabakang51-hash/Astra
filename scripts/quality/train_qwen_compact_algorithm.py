"""Matched answer-only vs compact algorithm-trace distillation on Qwen3 1.7B."""
import argparse,hashlib,json,os,time
from pathlib import Path
from contextlib import nullcontext
import qwen_compact_algorithm as data
import qwen_full_answer_retention as retention
from qwen_rationale_curriculum import curriculum,encode as encode_math,grade
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import assistant_loss,file_digest
from evaluate_qwen_rationale_checkpoints import padded_batch,completion_tokens

CAP=256
ARMS=("answer","trace")
def stable(rows):return [{k:v for k,v in r.items() if k!="batch_elapsed_ms"} for r in rows]
def paired(a,b):
    keys=lambda rows:[(r["id"],r["group"],r["expected"],r["prompt_sha256"]) for r in rows]
    if not a or keys(a)!=keys(b) or len({r["id"] for r in a})!=len(a):raise ValueError("unmatched")
    result={}
    for g in sorted({r["group"] for r in a}):
        p=[(x,y) for x,y in zip(a,b,strict=True) if x["group"]==g]
        result[g]=dict(n=len(p),before=sum(x["correct"] for x,y in p),after=sum(y["correct"] for x,y in p),
            gains=sum(not x["correct"] and y["correct"] for x,y in p),losses=sum(x["correct"] and not y["correct"] for x,y in p),
            before_complete=sum(x["complete"] for x,y in p),after_complete=sum(y["complete"] for x,y in p))
    return result

def run(out):
    import torch,transformers,peft
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    from safetensors.torch import load_file
    torch.manual_seed(data.SEED);torch.set_num_threads(min(4,os.cpu_count() or 1))
    out.mkdir(parents=True,exist_ok=False)
    train=data.suite(True)
    (out/"curriculum.json").write_text(json.dumps(train,indent=2)+"\n")
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    hashes={p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}
    if root.name!=REVISION or hashes!=BASE_HASHES:raise RuntimeError("unpinned base")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):raise RuntimeError("architecture")
    eos=tok.eos_token_id
    def config():return LoraConfig(task_type="CAUSAL_LM",r=8,lora_alpha=16,lora_dropout=0.,bias="none",target_modules=["q_proj"],layers_to_transform=[24,25,26,27],layers_pattern="layers")
    model=get_peft_model(base,config(),adapter_name="answer");model.add_adapter("trace",config())
    state=lambda n:get_peft_model_state_dict(model,adapter_name=n)
    initial={k:v.detach().clone() for k,v in state("answer").items()};initial_hash=state_digest(initial)
    set_peft_model_state_dict(model,initial,adapter_name="trace")
    if state_digest(state("trace"))!=initial_hash:raise RuntimeError("initial mismatch")
    enc={n:[data.encode(tok,r,n=="trace") for r in train] for n in ARMS}
    if [x[2] for x in enc["answer"]]!=[x[2] for x in enc["trace"]]:raise ValueError("different inputs")
    dev=[]
    development=data.suite(False)
    (out/"development.json").write_text(json.dumps(development,indent=2)+"\n")
    if {r["question"] for r in train}&{r["question"] for r in development}:raise ValueError("overlap")
    for row in development:
        pr=tok.apply_chat_template([dict(role="system",content=data.SYSTEM),dict(role="user",content=row["question"])],tokenize=True,add_generation_prompt=True,enable_thinking=False)
        dev.append((dict(id=row["id"],group=row["group"],expected=row["answer"]),pr,None))
    for i,e in enumerate(curriculum(False,4)):
        if e.domain in ("quantity","logic","abstraction"):
            dev.append((dict(id="math-"+str(i),group="math",expected=e.answer),encode_math(tok,e,False)[2],None))
    for i,c in enumerate(retention.cases()):
        if i%8 in (0,2,4,6):dev.append((dict(id="ret-"+str(i),group="retention_"+c.domain,expected=list(c.aliases)),retention.prefix(tok,c),c))
    if len(dev)!=44 or len({tuple(p) for _,p,_ in dev})!=44 or {tuple(p) for _,_,p in enc["answer"]}&{tuple(p) for _,p,_ in dev}:raise ValueError("split")
    for ident,pr,_ in dev:
        if not pr or len(pr)+CAP>1024:raise ValueError("prompt budget")
        ident["prompt_sha256"]=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()
    def evaluate(name):
        if name!="base":model.set_adapter(name)
        model.eval();rows=[]
        with (model.disable_adapter() if name=="base" else nullcontext()),torch.inference_mode():
            for start in range(0,len(dev),4):
                group=dev[start:start+4];ids,mask=padded_batch([p for _,p,_ in group],eos);x=torch.tensor(ids,dtype=torch.long)
                before=time.monotonic()
                generated=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),do_sample=False,
                    temperature=None,top_p=None,top_k=None,max_new_tokens=CAP,pad_token_id=eos,eos_token_id=eos,use_cache=True)
                elapsed=round((time.monotonic()-before)*1000)
                for j,(ident,_,c) in enumerate(group):
                    tokens,done=completion_tokens(generated[j,x.shape[1]:].tolist(),eos,CAP)
                    raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                    safe=not any(t in raw for t in ("<|im_start|>","<|im_end|>","<think>","</think>","<|endoftext|>"))
                    complete=bool(done and safe and raw.strip())
                    ok=retention.grade(raw,c) if c is not None else grade(raw,ident["expected"])[0]
                    rows.append(dict(ident,correct=bool(complete and ok),complete=complete,tokens=len(tokens),output=raw,batch_elapsed_ms=elapsed))
                print(name,len(rows),"/44",flush=True)
        (out/(name+".partial.json")).write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
        return rows
    # Zero-initialised adapters must match the original logits before training.
    x=torch.tensor([enc["answer"][0][2]],dtype=torch.long);model.eval()
    with torch.inference_mode():
        with model.disable_adapter():ref=model(input_ids=x,use_cache=False,logits_to_keep=1).logits.detach().clone()
        for n in ARMS:
            model.set_adapter(n)
            torch.testing.assert_close(model(input_ids=x,use_cache=False,logits_to_keep=1).logits,ref,rtol=0.,atol=0.)
    del ref
    training={}
    for n in ARMS:
        model.set_adapter(n);model.train();torch.manual_seed(data.SEED)
        params=[(k,p) for k,p in model.named_parameters() if p.requires_grad]
        if len(params)!=8 or sum(p.numel() for _,p in params)!=131072 or any(f".{n}.weight" not in k or ".q_proj." not in k or not any(f".layers.{i}." in k for i in (24,25,26,27)) for k,p in params):raise RuntimeError("trainable scope")
        opt=torch.optim.AdamW([p for _,p in params],lr=5e-5,weight_decay=0.,foreach=False);losses=[];start=time.monotonic()
        for i,(ids,labels,pr) in enumerate(enc[n],1):
            opt.zero_grad(set_to_none=True)
            loss=assistant_loss(model,ids,labels,pr)
            if not torch.isfinite(loss).item():raise RuntimeError("loss")
            loss.backward()
            if any(p.grad is not None for _,p in model.named_parameters() if not p.requires_grad):raise RuntimeError("frozen gradient")
            norm=torch.nn.utils.clip_grad_norm_([p for _,p in params],1.)
            if not torch.isfinite(norm).item():raise RuntimeError("gradient")
            opt.step();losses.append(float(loss.detach()));del loss
            if any(not torch.isfinite(p).all().item() for _,p in params):raise RuntimeError("weights")
            print(n,"training",i,"/24",flush=True)
        opt.zero_grad(set_to_none=True);del opt
        final=state_digest(state(n))
        if final==initial_hash:raise RuntimeError("no learning")
        model.save_pretrained(out/"trained",selected_adapters=[n],safe_serialization=True)
        raw=out/"trained"/n/"adapter_model.safetensors"
        if state_digest(load_file(str(raw),device="cpu"))!=final:raise RuntimeError("saved weights drift")
        training[n]=dict(initial_sha256=initial_hash,final_sha256=final,raw_sha256=file_digest(raw),
            steps=len(losses),losses=losses,supervised_tokens=sum(len(ids)-len(pr) for ids,_,pr in enc[n]),
            elapsed_ms=round((time.monotonic()-start)*1000),trainable_parameters=131072,
            encoded_sha256=data.digest(enc[n]))
        (out/"training.json").write_text(json.dumps(dict(training=training,train_sha256=data.digest(train),
            model=MODEL,revision=REVISION,base_weight_sha256=hashes,versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__)),indent=2,allow_nan=False)+"\n")
        if n=="answer" and state_digest(state("trace"))!=initial_hash:raise RuntimeError("inactive weights changed")
    baseline=evaluate("base");results={n:evaluate(n) for n in ARMS};repeat=evaluate("base")
    exact=stable(baseline)==stable(repeat)
    for n in ARMS:
        if state_digest(state(n))!=training[n]["final_sha256"]:raise RuntimeError("evaluation weight drift")
    report=dict(status="COMPLETE_PUBLIC_COMPACT_ALGORITHM_DISTILLATION" if exact else "BLOCKED_REPLAY_DRIFT",
        base_reproduced=exact,training=training,train_sha256=data.digest(train),base=baseline,candidates=results,
        comparisons={n:paired(baseline,rows) for n,rows in results.items()},trace_vs_answer=paired(results["answer"],results["trace"]),
        official_ai_rating=None,production_approved=False,
        scope="24 training cases, matched inputs/init/steps; compact trace targets longer. 16 held-out parameter-range transfer cases,12 existing math/logic/abstraction controls,16 factual/language/arithmetic/grounding retention controls per arm. CPU FP32; two structural training families only, not independent or native/Android transfer.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("repeat drift")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("output",type=Path);run(p.parse_args().output)
