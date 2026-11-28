"""Re-evaluate actual continued #560 weights against prior reasoning and retention suites."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from train_qwen_rationale_transfer import MODEL, REVISION, BASE_HASHES, LAYERS, SEED, ARMS, state_digest, visible, summarize as reasoning_summary
from qwen_rationale_curriculum import curriculum, controls, digest, encode, grade
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_rationale_checkpoints import PINS, recover, padded_batch, completion_tokens
from evaluate_qwen_full_answer_retention import reference_nll
import qwen_full_answer_retention as suite
from qwen_rationale_retention import score, summarize as knowledge_summary
from qwen_weighted_budget import pinned_json
from qwen_continued_retention_gate import evaluate_gate

TRAIN_SHA="22160ef7401726f46ba1a8d15ec47a17ddad7d6c2e5787c36b4f1862bfd7b8c5"
REPORT_SHA="0c79a73d4208580c38c83f4400e450b3300568a608ecd786a509c20a881c05e1"
MATH_SHA="5e000e58a4e95f373a336085f2e062bb08f8631ce0a1e31dd592b779c77fd162"
KNOW_SHA="d5c06cf0f84152d792084ad25aece5b471fc8c937f5fcdbfd58bb31e0c813cb5"
CANDIDATES={
    "canonical_only":("3277ccd1696869150e6dd570128075940ad4c0a8d573f251160977e5b51a6a7e","2652f132656f0e912a2aaaa2abf34f429349a504d0278d308dabe46bcaadfe54"),
    "paraphrase_mix":("418a07b57ab8c92cc01a8aee54c9857186251ae2e179c5cf9bb5a6dc0171c6ae","a88125c7efb85df5c7e0584f5b4823158c769a682c00a5e809f05ab3f6b076f3"),
}
BATCH=4

def run(out,checkpoints,trained,archive,math_archive,knowledge_archive):
    import torch
    import transformers
    import peft
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    torch.manual_seed(SEED)
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    out.mkdir(parents=True,exist_ok=False)
    train=curriculum(True,16)
    dev=curriculum(False,8)+controls()
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,
        allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    hashes={p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}
    if root.name!=REVISION or hashes!=BASE_HASHES:
        raise RuntimeError("Unexpected base checkpoint")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,
        local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type!="qwen3" or base.config.num_hidden_layers!=28
        or base.config.hidden_size!=2048 or tok.eos_token_id!=151645):
        raise RuntimeError("Unexpected architecture/tokenizer")
    def config():
        return LoraConfig(task_type="CAUSAL_LM",r=8,lora_alpha=16,lora_dropout=0.0,bias="none",
            target_modules=["q_proj","v_proj"],layers_to_transform=LAYERS,layers_pattern="layers")
    model=get_peft_model(base,config(),adapter_name="answer_only")
    model.add_adapter("rationale",config())
    initial={k:v.detach().clone() for k,v in get_peft_model_state_dict(model,adapter_name="answer_only").items()}
    initial_hash=state_digest(initial)
    sources={name:file_digest(Path(__file__).resolve().parent/name) for name in (
        "train_qwen_rationale_transfer.py","qwen_rationale_curriculum.py",
        "qwen_neural_curriculum.py","train_qwen_neural_pilot.py","qwen_neural_resume.py")}
    manifests={}
    for arm,flag in ARMS.items():
        ordered=hashlib.sha256(json.dumps([encode(tok,e,flag) for e in train],
                                         separators=(",",":")).encode()).hexdigest()
        identity=dict(model=MODEL,revision=REVISION,base_weight_sha256=hashes,dtype="float32",
            arm=arm,train_sha256=digest(train),development_sha256=digest(dev),
            ordered_tokens_sha256=ordered,initial_adapter_sha256=initial_hash,source_sha256=sources,
            seed=SEED,versions=dict(transformers=transformers.__version__,peft=peft.__version__))
        state,manifest=recover(checkpoints/arm/"step-096",arm,identity,initial)
        set_peft_model_state_dict(model,state,adapter_name=arm)
        if state_digest(get_peft_model_state_dict(model,adapter_name=arm))!=PINS[arm][1]:
            raise RuntimeError("Loaded weights do not match saved weights")
        manifests[arm]=manifest

    from safetensors.torch import load_file
    meta=pinned_json(trained/"training.json",TRAIN_SHA)
    previous=pinned_json(archive/"report.json",REPORT_SHA)
    math_old=pinned_json(math_archive/"report.json",MATH_SHA)
    knowledge_old=pinned_json(knowledge_archive/"report.json",KNOW_SHA)
    if meta["status"]!="TRAINED_UNEVALUATED" or previous["status"]!="COMPLETE_NEURAL_PARAPHRASE_SUPERVISION" or not previous["source_reproduced"] or previous["source_parameter_sha256"]!=PINS["rationale"][1]:
        raise RuntimeError("Invalid source experiment")
    for record in (previous,math_old,knowledge_old):
        if (record["model"],record["revision"],record["base_weight_sha256"])!=(MODEL,REVISION,BASE_HASHES):
            raise RuntimeError("Source model identity changed")
    for name,(param_hash,raw_hash) in CANDIDATES.items():
        rec=meta["training"][name]
        identity=rec["identity"]
        if rec["steps"]!=64 or rec["final_parameter_sha256"]!=param_hash or rec["adapter_file_sha256"]!=raw_hash or previous["adapters"][name]["training"]!=rec:
            raise RuntimeError("Training record mismatch")
        if identity["arm"]!=name or identity["model"]!=MODEL or identity["revision"]!=REVISION or identity["base_weight_sha256"]!=BASE_HASHES or identity["source_parameter_sha256"]!=PINS["rationale"][1] or identity["train_sha256"]!=previous["training_suite_sha256"] or identity["development_sha256"]!=previous["development_suite_sha256"]:
            raise RuntimeError("Training provenance changed")
        if any(file_digest(Path(__file__).resolve().parent/n)!=h for n,h in identity["source_sha256"].items()):
            raise RuntimeError("Training source drift")
        model.add_adapter(name,config())
        path=trained/"trained"/name/"adapter_model.safetensors"
        if not 0<path.stat().st_size<=2*1024*1024 or file_digest(path)!=raw_hash:
            raise RuntimeError("Raw candidate hash changed")
        state=load_file(str(path),device="cpu")
        expected=get_peft_model_state_dict(model,adapter_name=name)
        if set(state)!=set(expected) or len(state)!=16 or sum(t.numel() for t in state.values())!=229376 or any(t.shape!=expected[k].shape or t.dtype!=torch.float32 or not torch.isfinite(t).all().item() for k,t in state.items()) or state_digest(state)!=param_hash:
            raise RuntimeError("Invalid candidate tensors")
        set_peft_model_state_dict(model,state,adapter_name=name)
        if state_digest(get_peft_model_state_dict(model,adapter_name=name))!=param_hash:
            raise RuntimeError("Loaded candidate hash changed")
    chosen=[(i,e) for i,e in enumerate(dev) if e.domain in ("quantity","abstraction","control")]
    math_prompts=[encode(tok,e,False)[2] for _,e in chosen]
    cases=suite.cases()
    knowledge_prompts=[suite.prefix(tok,c) for c in cases]
    refs=[tok.encode(c.aliases[0],add_special_tokens=False)+[tok.eos_token_id] for c in cases]
    if len(chosen)!=20 or len(cases)!=32 or any(not 2<=len(s)<=32 for s in refs):
        raise RuntimeError("Invalid retention suite")
    def prompt_hash(pr):
        return hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()
    archived_math=math_old["adapters"]["rationale"]["long"]
    archived_knowledge=knowledge_old["adapters"]["rationale"]["rows"]
    if [prompt_hash(p) for p in math_prompts]!=[r["prompt_sha256"] for r in archived_math] or [prompt_hash(p) for p in knowledge_prompts]!=[r["prompt_sha256"] for r in archived_knowledge]:
        raise RuntimeError("Archived prompt identities not reproduced")
    def generate(prompts,cap,make_row):
        rows=[]
        model.eval()
        with torch.inference_mode():
            for start in range(0,len(prompts),BATCH):
                p=prompts[start:start+BATCH]
                ids,mask=padded_batch(p,tok.eos_token_id)
                x=torch.tensor(ids,dtype=torch.long)
                before=time.monotonic()
                outputs=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),
                    do_sample=False,temperature=None,top_p=None,top_k=None,max_new_tokens=cap,
                    pad_token_id=tok.eos_token_id,eos_token_id=tok.eos_token_id,use_cache=True)
                elapsed=round((time.monotonic()-before)*1000)
                for j,pr in enumerate(p):
                    tokens,done=completion_tokens(outputs[j,x.shape[1]:].tolist(),tok.eos_token_id,cap)
                    rows.append(dict(make_row(start+j,pr,tokens,done),batch_elapsed_ms=elapsed))
                print(f"evaluated {len(rows)}/{len(prompts)} cap={cap}",flush=True)
        return rows
    def math_row(i,pr,tokens,done):
        ident,e=chosen[i]
        text=visible(tok.decode(tokens,skip_special_tokens=True))
        ok,terminal=grade(text,e.answer)
        return dict(ident=str(ident),domain=e.domain,expected=e.answer,complete=done,correct=done and ok,
            terminal_format=done and terminal,tokens=len(tokens),visible_output=text[:4000],
            output_sha256=hashlib.sha256(text.encode()).hexdigest(),prompt_sha256=prompt_hash(pr))
    def knowledge_row(i,pr,tokens,done):
        c=cases[i]
        raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
        strict,content=score(raw,c,done)
        return dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),complete=done,correct=strict,
            content_correct=content,tokens=len(tokens),visible_output=raw[:4000],reference_nll=reference_nll(model,pr,refs[i]),
            prompt_sha256=prompt_hash(pr))
    def evaluate():
        reasoning=generate(math_prompts,256,math_row)
        knowledge=generate(knowledge_prompts,96,knowledge_row)
        return dict(reasoning=reasoning,knowledge=knowledge,reasoning_summary=reasoning_summary(reasoning),
                    knowledge_summary=knowledge_summary(knowledge))
    def stable(rows):
        return [{k:v for k,v in r.items() if k!="batch_elapsed_ms"} for r in rows]
    model.set_adapter("rationale")
    source=evaluate()
    # Require case-level archived correctness reproduction before judging losses.
    source_archive_gate=evaluate_gate(archived_math,source["reasoning"],archived_knowledge,source["knowledge"])
    archive_reproduced=(source_archive_gate["reasoning"]["improved"]==0 and source_archive_gate["reasoning"]["regressed"]==0 and
        all(v["gained"]==0 and v["lost"]==0 for v in source_archive_gate["knowledge"].values()) and
        all(a["complete"]==b["complete"] for a,b in zip(archived_math,source["reasoning"])) and
        all(a["complete"]==b["complete"] for a,b in zip(archived_knowledge,source["knowledge"])))
    results={}
    for name,(param_hash,_) in CANDIDATES.items():
        model.set_adapter(name)
        result=evaluate()
        result["retention"]=evaluate_gate(source["reasoning"],result["reasoning"],source["knowledge"],result["knowledge"])
        if not archive_reproduced:
            result["retention"]["development_retention_pass"]=False
            result["retention"]["failed_conditions"].append("archived_source_correctness_not_reproduced")
        result["parameter_sha256"]=param_hash
        results[name]=result
        if state_digest(get_peft_model_state_dict(model,adapter_name=name))!=param_hash:
            raise RuntimeError("Candidate modified by evaluation")
    model.set_adapter("rationale")
    repeat=evaluate()
    if stable(source["reasoning"])!=stable(repeat["reasoning"]) or stable(source["knowledge"])!=stable(repeat["knowledge"]) or state_digest(get_peft_model_state_dict(model,adapter_name="rationale"))!=PINS["rationale"][1]:
        raise RuntimeError("Source not reproducible")
    report=dict(status="COMPLETE_CONTINUED_NEURAL_RETENTION",model=MODEL,revision=REVISION,
        base_weight_sha256=hashes,source_parameter_sha256=PINS["rationale"][1],
        archived_source_correctness_reproduced=archive_reproduced,source_archive_comparison=source_archive_gate,
        source=source,adapters=results,source_reproduced=True,official_ai_rating=None,
        scope="Actual 52 reused public retention prompts, source plus both trained candidates. Identical prompt hashes and caps as #549/#554, current repeated source. Zero individual regressions required; no independent assessment, production approval or Android validation.")
    (out/"report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("output","checkpoints","trained","archive","math_archive","knowledge_archive"):p.add_argument(name,type=Path)
    a=p.parse_args()
    run(a.output,a.checkpoints,a.trained,a.archive,a.math_archive,a.knowledge_archive)
