"""Matched noisy assistant-history neural recovery training."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,LAYERS,SEED,ARMS,state_digest,visible
from qwen_rationale_curriculum import curriculum,controls,digest,encode,grade
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_rationale_checkpoints import PINS,recover,padded_batch,completion_tokens
from qwen_answer_weighted import assistant_loss
import qwen_cross_domain_transfer as probe
import qwen_paraphrase_supervision as data
import qwen_neural_resume as resume
import qwen_neural_rehearsal as rehearsal
import qwen_frozen_layer_residual as residual
import qwen_terminal_margin as terminal
import qwen_noisy_history as noisy
import qwen_noisy_recovery_artifact as recovery
import qwen_live_context as live
from qwen_weighted_budget import pinned_json
RESIDUAL_RAW="7809c7f80fc51c899b05dc66c4447907c6a756fdb45c00a4ebac6012ad5df9ed"
RESIDUAL_PARAMS="afcafc7fb86c4e3aaaff56e186b0961a55565783774b3065a5c3e55250671283"
RESIDUAL_REPORT="7db2fe89c3bd93bad702c228411957b30ffc1856e7dd76bef81d928b7f883d0b"
import qwen_full_answer_retention as knowledge
from qwen_rationale_retention import score as knowledge_score, summarize as knowledge_summary
from qwen_continued_retention_gate import evaluate_gate
from evaluate_qwen_full_answer_retention import reference_nll
from train_qwen_rationale_transfer import summarize as math_summary

CAP=256
BATCH=4
CANDIDATES={"clean_history":False,"noisy_history":True}

def run(out,checkpoints,trained,archive,recovered_training=None):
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
    def config(layers=LAYERS):
        return LoraConfig(task_type="CAUSAL_LM",r=8,lora_alpha=16,lora_dropout=0.0,bias="none",
            target_modules=["q_proj","v_proj"],layers_to_transform=list(layers),layers_pattern="layers")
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
    source={k:v.detach().clone() for k,v in get_peft_model_state_dict(model,adapter_name="rationale").items()}
    source_hash=state_digest(source)
    if source_hash!=PINS["rationale"][1]:
        raise RuntimeError("Unexpected initial reasoning adapter")
    from safetensors.torch import load_file
    path=trained/"trained"/"with_margin"/"adapter_model.safetensors"
    if file_digest(path)!=RESIDUAL_RAW:raise RuntimeError("Wrong learned residual file")
    recovered=load_file(str(path),device="cpu")
    residual.verify_preserved(source,recovered)
    if state_digest(recovered)!=RESIDUAL_PARAMS:raise RuntimeError("Wrong learned residual tensors")
    old=pinned_json(archive/"report.json",RESIDUAL_REPORT)
    if not old["source_reproduced"] or old["adapters"]["with_margin"]["training"]["final_parameter_sha256"]!=RESIDUAL_PARAMS:
        raise RuntimeError("Wrong archived candidate")
    train_tasks=noisy.training();dev_tasks=data.suite(False)
    probes=tuple(p for t in dev_tasks for p in t.probes())
    encoded_by={name:[terminal.encode(tok,pair[int(flag)]) for pair in train_tasks] for name,flag in CANDIDATES.items()}
    encoded=encoded_by["clean_history"]
    if len(encoded)!=48 or len(encoded_by["noisy_history"])!=48:raise RuntimeError("Unexpected training count")
    if any(a[0][len(a[1]):]!=b[0][len(b[1]):] or a[2]!=b[2] for a,b in zip(encoded,encoded_by["noisy_history"],strict=True)):raise RuntimeError("Target token drift")
    initial_hashes={}
    for name in ("learned_source",*CANDIDATES):
        model.add_adapter(name,config(residual.NEW+residual.OLD))
        set_peft_model_state_dict(model,recovered,adapter_name=name)
        state=get_peft_model_state_dict(model,adapter_name=name)
        residual.verify_preserved(source,state)
        initial_hashes[name]=state_digest(state)
        if initial_hashes[name]!=RESIDUAL_PARAMS:raise RuntimeError("Unequal initialization")
    def logits(name):
        model.set_adapter(name);model.eval()
        with torch.no_grad():
            return [model(input_ids=torch.tensor([p],dtype=torch.long),use_cache=False,logits_to_keep=1).logits.detach().clone()
                for p in [encoded[0][1],encoded[12][1],encoded[24][1],encoded[36][1]]]
    ref=logits("learned_source")
    for name in CANDIDATES:
        for expected,actual in zip(ref,logits(name),strict=True):
            torch.testing.assert_close(actual,expected,rtol=0.,atol=0.)
    del ref
    training={}
    for name in CANDIDATES:
        model.set_adapter(name)
        encoded=encoded_by[name]
        params=residual.select_trainable(model,name,source,True)
        if sum(p.numel() for _,p in params)!=229376 or any(f".{name}." not in n or "lora_" not in n for n,p in params):
            raise RuntimeError("Unexpected trainable parameters")
        optimizer=torch.optim.AdamW([p for _,p in params],lr=5e-5,weight_decay=0.,foreach=False)
        torch.manual_seed(noisy.SEED)
        model.train()
        losses=[];aux_losses=[];margins=[]
        started=time.monotonic()
        identity=dict(model=MODEL,revision=REVISION,base_weight_sha256=hashes,
            source_parameter_sha256=RESIDUAL_PARAMS,train_sha256=noisy.digest(train_tasks),
            development_sha256=data.digest(dev_tasks),arm=name,
            ordered_tokens_sha256=rehearsal.digest_schedule(encoded),initial_parameter_sha256=initial_hashes[name],
            trainable_layers=list(residual.NEW),margin_weight=terminal.WEIGHT,corrupted_history=CANDIDATES[name],
            seed=noisy.SEED,answer_weight=4.,learning_rate=5e-5,
            versions=dict(transformers=transformers.__version__,peft=peft.__version__),
            source_sha256={n:file_digest(Path(__file__).resolve().parent/n) for n in
                ("train_qwen_noisy_history.py","qwen_paraphrase_supervision.py","qwen_neural_rehearsal.py","qwen_frozen_layer_residual.py","qwen_terminal_margin.py","qwen_noisy_history.py","qwen_live_context.py","qwen_counterfactual_margin.py",
                 "qwen_cross_domain_transfer.py","qwen_answer_weighted.py","qwen_neural_resume.py")})
        if recovered_training is not None:
            path,record=recovery.recover(recovered_training,name,identity)
            restored=load_file(str(path),device="cpu")
            residual.verify_preserved(source,restored)
            if state_digest(restored)!=record["final_parameter_sha256"]:
                raise RuntimeError("Recovered tensor digest mismatch")
            set_peft_model_state_dict(model,restored,adapter_name=name)
            if state_digest(get_peft_model_state_dict(model,adapter_name=name))!=record["final_parameter_sha256"]:
                raise RuntimeError("Recovered tensors changed on load")
            training[name]=record
            optimizer.zero_grad(set_to_none=True)
            del optimizer
            continue
        for step,(ids,prefix,mask) in enumerate(encoded,1):
            optimizer.zero_grad(set_to_none=True)
            loss,sft_value,aux,margin=terminal.objective(model,ids,prefix,mask,tok.eos_token_id,True)
            loss.backward();aux_losses.append(aux);margins.append(margin)
            del loss
            if any(p.grad is not None for n,p in model.named_parameters() if not p.requires_grad):
                raise RuntimeError("Frozen parameter received gradient")
            norm=torch.nn.utils.clip_grad_norm_([p for _,p in params],1.)
            if not torch.isfinite(norm).item(): raise RuntimeError("Nonfinite gradient")
            optimizer.step()
            losses.append(sft_value)
            residual.verify_preserved(source,get_peft_model_state_dict(model,adapter_name=name))
            if any(not torch.isfinite(p).all().item() for _,p in params): raise RuntimeError("Nonfinite weights")
            if step%16==0:
                if state_digest(get_peft_model_state_dict(model,adapter_name="rationale"))!=source_hash:
                    raise RuntimeError("Teacher changed during training")
                resume.save(out/"resume"/name/f"step-{step:03d}",params,optimizer,identity,step,losses)
                print(f"{name}: {step}/48",flush=True)
        final=state_digest(get_peft_model_state_dict(model,adapter_name=name))
        if final==initial_hashes[name]: raise RuntimeError("No neural update")
        model.save_pretrained(out/"trained",selected_adapters=[name],safe_serialization=True)
        path=out/"trained"/name/"adapter_model.safetensors"
        from safetensors.torch import load_file
        if state_digest(load_file(str(path),device="cpu"))!=final: raise RuntimeError("Export mismatch")
        training[name]=dict(steps=len(losses),losses=losses,training_ms=round((time.monotonic()-started)*1000),
            source_tokens=sum(len(pr) for _,pr,_ in encoded),
            supervised_tokens=sum(len(m) for _,_,m in encoded),
            original_factors_preserved=True,trainable_parameters=229376,total_adapter_parameters=458752,
            terminal_auxiliary_losses=aux_losses,terminal_margins=margins,
            final_parameter_sha256=final,adapter_file_sha256=file_digest(path),identity=identity)
        optimizer.zero_grad(set_to_none=True)
        del optimizer
    if state_digest(get_peft_model_state_dict(model,adapter_name="rationale"))!=source_hash:
        raise RuntimeError("Starting adapter changed")
    (out/"training.json").write_text(json.dumps(dict(status="TRAINED_UNEVALUATED",training=training),indent=2,allow_nan=False)+"\n")
    prefixes=[probe.prompt(tok,p) for p in probes]
    if len(set(map(tuple,prefixes)))!=len(prefixes): raise RuntimeError("Duplicate encoded prompts")
    def evaluate():
        rows=[]
        model.eval()
        for start in range(0,len(probes),BATCH):
            prs=prefixes[start:start+BATCH]
            ids,mask=padded_batch(prs,tok.eos_token_id)
            x=torch.tensor(ids,dtype=torch.long)
            before=time.monotonic()
            with torch.inference_mode():
                output=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),
                    do_sample=False,temperature=None,top_p=None,top_k=None,max_new_tokens=CAP,
                    pad_token_id=tok.eos_token_id,eos_token_id=tok.eos_token_id,use_cache=True)
            elapsed=round((time.monotonic()-before)*1000)
            for j,pr in enumerate(prs):
                p=probes[start+j]
                tokens,done=completion_tokens(output[j,x.shape[1]:].tolist(),tok.eos_token_id,CAP)
                raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                text=visible(raw)
                if "<|im_start|>" in text or "<|im_end|>" in text:text=""
                correct,terminal=grade(text,p.answer)
                rows.append(dict(ident=p.ident,domain=p.domain,form=p.form,expected=p.answer,
                    complete=done,correct=done and correct,terminal_format=done and terminal,
                    tokens=len(tokens),batch_elapsed_ms=elapsed,visible_output=text[:3000],
                    output_sha256=hashlib.sha256(text.encode()).hexdigest(),
                    prompt_sha256=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()))
        print(f"evaluated {len(rows)}",flush=True)
        return rows
    chosen=[(i,e) for i,e in enumerate(dev) if e.domain in ("quantity","abstraction","control")]
    math_prompts=[encode(tok,e,False)[2] for _,e in chosen]
    if len(chosen)!=20:raise RuntimeError("Wrong math retention suite")
    def evaluate_math():
        rows=[]
        model.eval()
        for start in range(0,len(chosen),BATCH):
            prs=math_prompts[start:start+BATCH]
            ids,mask=padded_batch(prs,tok.eos_token_id)
            x=torch.tensor(ids,dtype=torch.long)
            before=time.monotonic()
            with torch.inference_mode():
                output=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),
                    do_sample=False,temperature=None,top_p=None,top_k=None,max_new_tokens=CAP,
                    pad_token_id=tok.eos_token_id,eos_token_id=tok.eos_token_id,use_cache=True)
            elapsed=round((time.monotonic()-before)*1000)
            for j,pr in enumerate(prs):
                ident,e=chosen[start+j]
                tokens,done=completion_tokens(output[j,x.shape[1]:].tolist(),tok.eos_token_id,CAP)
                text=visible(tok.decode(tokens,skip_special_tokens=True))
                correct,terminal=grade(text,e.answer)
                rows.append(dict(ident=str(ident),domain=e.domain,expected=e.answer,complete=done,correct=done and correct,
                    terminal_format=done and terminal,tokens=len(tokens),batch_elapsed_ms=elapsed,visible_output=text[:3000],
                    output_sha256=hashlib.sha256(text.encode()).hexdigest(),
                    prompt_sha256=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()))
            print(f"math retention {len(rows)}/20",flush=True)
        return rows
    cases=knowledge.cases()
    knowledge_prompts=[knowledge.prefix(tok,c) for c in cases]
    refs=[tok.encode(c.aliases[0],add_special_tokens=False)+[tok.eos_token_id] for c in cases]
    if len(cases)!=32 or any(not 2<=len(s)<=32 for s in refs):
        raise RuntimeError("Invalid retention cases")
    def evaluate_knowledge():
        rows=[]
        model.eval()
        with torch.inference_mode():
            for start in range(0,len(cases),BATCH):
                prs=knowledge_prompts[start:start+BATCH]
                ids,mask=padded_batch(prs,tok.eos_token_id)
                x=torch.tensor(ids,dtype=torch.long)
                before=time.monotonic()
                output=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),
                    do_sample=False,temperature=None,top_p=None,top_k=None,max_new_tokens=96,
                    pad_token_id=tok.eos_token_id,eos_token_id=tok.eos_token_id,use_cache=True)
                elapsed=round((time.monotonic()-before)*1000)
                for j,pr in enumerate(prs):
                    i=start+j;c=cases[i]
                    tokens,done=completion_tokens(output[j,x.shape[1]:].tolist(),tok.eos_token_id,96)
                    raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                    strict,content=knowledge_score(raw,c,done)
                    rows.append(dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),complete=done,
                        correct=strict,content_correct=content,tokens=len(tokens),batch_elapsed_ms=elapsed,
                        visible_output=raw[:4000],reference_nll=reference_nll(model,pr,refs[i]),
                        prompt_sha256=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()))
                print(f"knowledge retention {len(rows)}/32",flush=True)
        return rows
    # Original adapted model is the matched starting point, not the unadapted base.
    def evaluate_live(dialogues):
        rows=[]
        model.eval()
        for case in dialogues:
            outputs=[];turns=[];failed=False
            for i in range(len(case.users)):
                if failed:
                    turns.append(dict(turn=i,attempted=False,complete=False,text="",tokens=0,input_tokens=0,elapsed_ms=0,stop="not_attempted"))
                    continue
                messages=live.history(case.users[:i+1],outputs,"live")
                pr=tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
                if not pr or len(pr)+live.CAP>live.CONTEXT:raise RuntimeError("Live context budget")
                x=torch.tensor([pr],dtype=torch.long)
                before=time.monotonic()
                with torch.inference_mode():
                    output=model.generate(input_ids=x,attention_mask=torch.ones_like(x),do_sample=False,
                        temperature=None,top_p=None,top_k=None,max_new_tokens=live.CAP,
                        pad_token_id=tok.eos_token_id,eos_token_id=tok.eos_token_id,use_cache=True)
                elapsed=round((time.monotonic()-before)*1000)
                tokens,done=completion_tokens(output[0,x.shape[1]:].tolist(),tok.eos_token_id,live.CAP)
                text=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                complete=done and live.safe(text)
                turns.append(dict(turn=i,attempted=True,complete=complete,text=text,tokens=len(tokens),input_tokens=len(pr),
                    elapsed_ms=elapsed,stop="eos" if done else "limit",prompt_sha256=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()))
                if complete:outputs.append(text)
                else:failed=True
            rows.append(live.score(turns,case))
        return rows
    def all_evals(name):
        model.set_adapter(name)
        return dict(semantic=evaluate(),math=evaluate_math(),knowledge=evaluate_knowledge(),live=evaluate_live(live.suite()),fresh=evaluate_live(noisy.fresh_suite()))
    original=all_evals("learned_source")
    (out/"source.partial.json").write_text(json.dumps(original,indent=2,allow_nan=False)+"\n")
    stable=lambda rows:[{k:v for k,v in r.items() if k!="batch_elapsed_ms"} for r in rows]
    archived=old["adapters"]["with_margin"]
    archive_replay={}
    for k,ref in (("semantic",archived["rows"]),("math",archived["math_rows"]),("knowledge",archived["knowledge_rows"])):
        keys=("ident","domain","expected","prompt_sha256")+(("form",) if k=="semantic" else ())
        archive_replay[k]=recovery.compare_rows(original[k],ref,keys=keys,timing=("batch_elapsed_ms",))
    stable_live=lambda rows:[dict(r,turns=[{k:v for k,v in t.items() if k!="elapsed_ms"} for t in r["turns"]]) for r in rows]
    archive_replay["live"]=recovery.compare_rows(stable_live(original["live"]),stable_live(archived["live_rows"]),
        keys=("ident","form","domain"),timing=())
    archived_exact=all(v["exact"] for v in archive_replay.values())
    (out/"archive-replay.json").write_text(json.dumps(archive_replay,indent=2,allow_nan=False)+"\n")
    if not archived_exact and recovered_training is None:
        raise RuntimeError("Archived learned residual not reproduced; exact drift retained")
    results={}
    for name in CANDIDATES:
        rr=all_evals(name)
        (out/(name+".partial.json")).write_text(json.dumps(rr,indent=2,allow_nan=False)+"\n")
        results[name]=dict(rows=rr["semantic"],summary=probe.summarize(rr["semantic"],probes),
            paired_vs_source=probe.paired(original["semantic"],rr["semantic"]),training=training[name],
            math_rows=rr["math"],math_summary=math_summary(rr["math"]),
            knowledge_rows=rr["knowledge"],knowledge_summary=knowledge_summary(rr["knowledge"]),
            live_rows=rr["live"],live_summary=live.summary(rr["live"]),live_paired=live.paired(original["live"],rr["live"]),
            fresh_rows=rr["fresh"],fresh_summary=live.summary(rr["fresh"]),fresh_paired=live.paired(original["fresh"],rr["fresh"]),
            retention=evaluate_gate(original["math"],rr["math"],original["knowledge"],rr["knowledge"]))
        if state_digest(get_peft_model_state_dict(model,adapter_name=name))!=training[name]["final_parameter_sha256"]:
            raise RuntimeError("Evaluation changed weights")
    repeat=all_evals("learned_source")
    (out/"repeat-source.partial.json").write_text(json.dumps(repeat,indent=2,allow_nan=False)+"\n")
    stable_live=lambda rows:[dict(r,turns=[{k:v for k,v in t.items() if k!="elapsed_ms"} for t in r["turns"]]) for r in rows]
    if any(stable(original[k])!=stable(repeat[k]) for k in ("semantic","math","knowledge")) or any(stable_live(original[k])!=stable_live(repeat[k]) for k in ("live","fresh")) or state_digest(get_peft_model_state_dict(model,adapter_name="learned_source"))!=RESIDUAL_PARAMS:
        raise RuntimeError("Learned starting adapter changed")
    report=dict(status="COMPLETE_NOISY_HISTORY_RECOVERY" if archived_exact else "BLOCKED_ARCHIVE_REPLAY_DRIFT",
        model=MODEL,revision=REVISION,base_weight_sha256=hashes,
        recovered_training=recovered_training is not None,archive_replay=archive_replay,
        source_parameter_sha256=RESIDUAL_PARAMS,source_reproduced=True,archived_source_reproduced=archived_exact,initial_logits_exact=True,
        training_suite_sha256=noisy.digest(train_tasks),development_suite_sha256=data.digest(dev_tasks),live_suite_sha256=live.digest(live.suite()),
        source=original["semantic"],source_summary=probe.summarize(original["semantic"],probes),
        source_math=original["math"],source_math_summary=math_summary(original["math"]),
        source_knowledge=original["knowledge"],source_knowledge_summary=knowledge_summary(original["knowledge"]),
        source_live=original["live"],source_live_summary=live.summary(original["live"]),source_fresh=original["fresh"],source_fresh_summary=live.summary(original["fresh"]),fresh_suite_sha256=live.digest(noisy.fresh_suite()),adapters=results,
        paired_noisy_vs_clean=probe.paired(results["clean_history"]["rows"],results["noisy_history"]["rows"]),
        live_noisy_vs_clean=live.paired(results["clean_history"]["live_rows"],results["noisy_history"]["live_rows"]),
        fresh_noisy_vs_clean=live.paired(results["clean_history"]["fresh_rows"],results["noisy_history"]["fresh_rows"]),
        official_ai_rating=None,production_approved=False,
        scope="Exact learned #592 margin adapter start, original layers24–27 immutable. 48 matched examples and optimizer updates, same current user facts, target traces and tokens; only prior assistant replies differ (correct vs deterministic erroneous), equal objective with EOS margin in both arms, different input token lengths measured. Actual FP32 84 retained prompts and two 64-turn public live suites per arm; archived #592 reference and same-run repeat. No teacher replies in live evaluation, no independent score or deployment.")
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("checkpoints",type=Path)
    p.add_argument("trained",type=Path)
    p.add_argument("archive",type=Path)
    p.add_argument("--recovered-training",type=Path)
    a=p.parse_args()
    run(a.output,a.checkpoints,a.trained,a.archive,a.recovered_training)
    # Preserve the archive replay gate even when the diagnostic report is saved.
    if not json.loads((a.output/"report.json").read_text())["archived_source_reproduced"]:
        raise SystemExit("Archived replay drift: diagnostic results only; gate failed")
