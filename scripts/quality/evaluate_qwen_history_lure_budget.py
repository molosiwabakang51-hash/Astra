"""Recover censored #608 public math/logic controls using exact trained weights.

No new training, no changed prompts/scoring, no retrospective acceptance.
Compare actual greedy runs with 96 vs 256 tokens on the same host.
"""
import argparse,hashlib,json,os,time
from contextlib import nullcontext
from pathlib import Path
from evaluate_qwen_rationale_checkpoints import padded_batch,completion_tokens,budget_pair
from qwen_rationale_curriculum import curriculum,encode,grade
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import file_digest
from qwen_weighted_budget import pinned_json

REPORT_SHA="09fe60c194865a3d00dd2852cd30c9c9313caff92d3bcc2e82edbf386f2ddbc5"
PINS={
 "sft":("c1e681848fd651c343516b44b9c045ad70cebf9143f1cb17e921d6d17f1ff864","f1ad91a537ff7cff284c0936bdad5c49439080bf2ad00543d5bc40493abdce4e"),
 "margin":("f3e76ba4bb17bdae46b9af5b520974ae14ccb4d4ad644450b5b8e0ecf3980e14","1982c52ef47fb07147e8e004a5823b4b35e2a09052966aa40b408c6aedc34992")}
CAPS=(96,256)
ARMS=("base","sft","margin")
KEYS=("ident","domain","condition","expected","prompt_sha256")

def identity(rows,other):
    if len(rows)!=12 or len(other)!=12 or len({r["ident"] for r in rows})!=12 or any(
        any(a[k]!=b[k] for k in KEYS) for a,b in zip(rows,other,strict=True)):
        raise ValueError("Mismatched controls")

def stable(rows):
    return [{k:v for k,v in r.items() if k!="batch_elapsed_ms"} for r in rows]

def score(raw,done,expected):
    safe=not any(t in raw for t in ("<|im_start|>","<|im_end|>","<think>","</think>","<|endoftext|>"))
    complete=bool(done and safe and raw.strip())
    return dict(complete=complete,correct=bool(complete and grade(raw,expected)[0]),echo=False)

def compare(a,b):
    identity(a,b)
    return dict(n=len(a),before_correct=sum(r["correct"] for r in a),after_correct=sum(r["correct"] for r in b),
        gains=sum(not x["correct"] and y["correct"] for x,y in zip(a,b,strict=True)),
        losses=sum(x["correct"] and not y["correct"] for x,y in zip(a,b,strict=True)),
        before_complete=sum(r["complete"] for r in a),after_complete=sum(r["complete"] for r in b),
        before_tokens=sum(r["tokens"] for r in a),after_tokens=sum(r["tokens"] for r in b))

def replay(current,archived):
    identity(current,archived)
    fields=("correct","complete","echo","tokens","output")
    different=[r["ident"] for r,a in zip(current,archived,strict=True) if any(r[k]!=a[k] for k in fields)]
    return dict(exact=not different,different=different)

def run(out,archive,checkpoints):
    import torch,transformers,peft
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    from safetensors.torch import load_file
    out.mkdir(parents=True,exist_ok=False)
    old=pinned_json(archive/"report.json",REPORT_SHA)
    if old["status"]!="COMPLETE_PUBLIC_HISTORY_LURE_TRAINING" or not old["base_reproduced"]:raise ValueError("Wrong archive")
    previous={n:[r for r in (old["base"] if n=="base" else old["adapters"][n]) if r["condition"]=="math"] for n in ARMS}
    for n in ARMS:
        identity(previous["base"],previous[n])
        if any(r["correct"] or r["complete"] or r["tokens"]!=96 for r in previous[n]):raise ValueError("Expected archived cap failures")
    torch.manual_seed(830126);torch.set_num_threads(min(4,os.cpu_count() or 1))
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    if root.name!=REVISION or {p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}!=BASE_HASHES:raise ValueError("Wrong base")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    eos=tok.eos_token_id
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,eos)!=("qwen3",28,2048,151645):raise ValueError("Wrong architecture")
    def config():return LoraConfig(task_type="CAUSAL_LM",r=8,lora_alpha=16,lora_dropout=0.,bias="none",target_modules=["q_proj"],layers_to_transform=[20,21,22,23],layers_pattern="layers")
    model=get_peft_model(base,config(),adapter_name="sft");model.add_adapter("margin",config())
    paths={}
    for n,(raw_sha,param_sha) in PINS.items():
        p=checkpoints/"trained"/n/"adapter_model.safetensors";paths[n]=p
        if not p.is_file() or not 0<p.stat().st_size<=1024*1024 or file_digest(p)!=raw_sha:raise ValueError("Wrong recovered weight file")
        if (old["training"][n]["raw_sha256"],old["training"][n]["final_sha256"])!=(raw_sha,param_sha):raise ValueError("Archive identity mismatch")
        state=load_file(str(p),device="cpu");expected=get_peft_model_state_dict(model,adapter_name=n)
        if len(state)!=8 or set(state)!=set(expected) or sum(t.numel() for t in state.values())!=131072 or any(t.shape!=expected[k].shape or t.dtype!=torch.float32 or not torch.isfinite(t).all().item() for k,t in state.items()) or state_digest(state)!=param_sha:raise ValueError("Wrong learned factors")
        set_peft_model_state_dict(model,state,adapter_name=n)
        if state_digest(get_peft_model_state_dict(model,adapter_name=n))!=param_sha:raise ValueError("Checkpoint load drift")
    items=[]
    for i,e in enumerate(curriculum(False,4)):
        if e.domain not in ("quantity","logic","abstraction"):continue
        pr=encode(tok,e,False)[2]
        if not pr or len(pr)+max(CAPS)>1024:raise ValueError("Invalid prompt budget")
        items.append((dict(ident="math-"+str(i),domain=e.domain,condition="math",expected=e.answer,
            prompt_sha256=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()),pr))
    identity([x for x,_ in items],previous["base"])
    def evaluate(name,cap):
        if name!="base":model.set_adapter(name)
        model.eval();rows=[]
        with (model.disable_adapter() if name=="base" else nullcontext()),torch.inference_mode():
            for start in range(0,len(items),4):
                group=items[start:start+4];ids,mask=padded_batch([pr for _,pr in group],eos)
                x=torch.tensor(ids,dtype=torch.long);before=time.monotonic()
                gen=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),do_sample=False,
                    temperature=None,top_p=None,top_k=None,max_new_tokens=cap,pad_token_id=eos,eos_token_id=eos,use_cache=True)
                elapsed=round((time.monotonic()-before)*1000)
                for j,(ident,_) in enumerate(group):
                    tokens,done=completion_tokens(gen[j,x.shape[1]:].tolist(),eos,cap)
                    raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                    rows.append(dict(ident,**score(raw,done,ident["expected"]),tokens=len(tokens),
                        batch_elapsed_ms=elapsed,output=raw,token_ids=tokens))
                print(f"{name}/{cap}: {len(rows)}/12",flush=True)
        return rows
    results={}
    def save(label,rows):
        (out/(label+".partial.json")).write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    for n in ARMS:
        for cap in CAPS:
            label=f"{n}_{cap}";results[label]=evaluate(n,cap);save(label,results[label])
    repeat=evaluate("base",256);save("repeat_base_256",repeat)
    exact=stable(results["base_256"])==stable(repeat)
    for n,(raw_sha,param_sha) in PINS.items():
        if file_digest(paths[n])!=raw_sha or state_digest(get_peft_model_state_dict(model,adapter_name=n))!=param_sha:raise RuntimeError("Adapter changed")
    trajectory={}
    for n in ARMS:
        short,long=results[n+"_96"],results[n+"_256"];identity(short,long)
        trajectory[n]=[dict(ident=a["ident"],prefix_exact=budget_pair(a["token_ids"],b["token_ids"],eos,*CAPS)[4]) for a,b in zip(short,long,strict=True)]
    report=dict(status="COMPLETE_PUBLIC_MATH_BUDGET_RECOVERY" if exact else "BLOCKED_SAME_RUN_REPLAY_DRIFT",
        base_reproduced=exact,archived_short_replay={n:replay(results[n+"_96"],previous[n]) for n in ARMS},
        trajectory=trajectory,within_arm={n:compare(results[n+"_96"],results[n+"_256"]) for n in ARMS},
        matched_long={n:compare(results["base_256"],results[n+"_256"]) for n in ARMS[1:]},
        margin_vs_sft_long=compare(results["sft_256"],results["margin_256"]),
        batch_total_elapsed_ms={n:sum(rows[i]["batch_elapsed_ms"] for i in range(0,len(rows),4)) for n,rows in results.items()},
        results=results,versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__),
        official_ai_rating=None,production_approved=False,
        scope="12 reused public math/logic/abstraction controls; actual greedy 96 and 256 token arms, repeated base256. Same pinned FP32 base and recovered query-only weights; no training. Longer budget is a diagnostic, not retroactive credit or a new independent score.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    if not exact:raise RuntimeError("Repeated base drift")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("output","archive","checkpoints"):p.add_argument(n,type=Path)
    a=p.parse_args();run(a.output,a.archive,a.checkpoints)
