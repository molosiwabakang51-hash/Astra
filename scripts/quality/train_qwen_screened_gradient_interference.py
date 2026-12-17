"""Prospectively screened Qwen3 rehearsal, projection, and bounded balancing.
Public developer-authored diagnostics only; no production promotion.
"""
import argparse,hashlib,json,math,os,time
from contextlib import nullcontext
from pathlib import Path
import qwen_history_lure_contrastive as data
import qwen_terminal_margin as terminal
import qwen_full_answer_retention as retention
import qwen_live_context as live
import qwen_retention_curriculum as retention_train
from qwen_rationale_curriculum import curriculum,encode as encode_math,grade
from qwen_history_susceptibility import grade as history_grade
from train_qwen_rationale_transfer import MODEL,REVISION,BASE_HASHES,state_digest
from train_qwen_neural_pilot import file_digest
from evaluate_qwen_rationale_checkpoints import padded_batch,completion_tokens
from train_qwen_history_lure_contrastive import paired,stable

CAP=192
LAYERS=(20,21,22,23)
ARMS=("rehearsal","projection","ratio_capped")
SEED=830126
RETENTION_SCREEN_SEED=830127
LR=1e-4
SCREEN_COSINE=-0.05
MIN_SCREENED=8
MIN_EXPOSED=4
SCREEN_REPRODUCTION_ATOL=5e-5
MAX_TARGET_ANCHOR_NORM_RATIO=4.0
MIN_BALANCED_EXPOSURE=4
RETENTION_SCREEN_REFERENCE_SHA256="33b4b6a6c8c6a6f4bb10df631fad5bda8a1c55e067c745274bb31e4a43714c04"
RETENTION_SCREEN_REFERENCE=dict(
    matrix_sha256="7dc38da1d580ffecb7c21ce3326e4cd6a409c3cc1f1ab461c148eb5f66f5d7d3",
    initial_adapter_sha256="2e6fddbc76d4dfdbcfb98e5f45648b6351b7f441a199bd6349d4be4dacc63d10",
    target_curriculum_sha256="4b5de64e87d41d7408f05199d82706c9966a4bf9d9af97d9cafd0f5a8480c63a",
    retention_curriculum_sha256="9c0b0658418f20a90a670334f1917e52f5a844585c1804c7956d55402b49cbe1",
    screened_conflicts=13,
)

def select_pairs(cosines):
    """Deterministic maximum-cardinality matching of conflicting train-only pairs.
    Each target and anchor occurs exactly once, preserving the training curriculum.
    """
    n=len(cosines)
    if n==0 or any(len(row)!=n for row in cosines):
        raise ValueError("Expected nonempty square cosine matrix")
    if any(not math.isfinite(v) or abs(v)>1.000001 for row in cosines for v in row):
        raise ValueError("Invalid cosine")
    edges=[sorted((j for j,v in enumerate(row) if v<=SCREEN_COSINE),
                  key=lambda j:(row[j],j)) for row in cosines]
    owner={}
    def augment(i,seen):
        for j in edges[i]:
            if j in seen:continue
            seen.add(j)
            if j not in owner or augment(owner[j],seen):
                owner[j]=i
                return True
        return False
    for i in range(n):augment(i,set())
    matched={i:j for j,i in owner.items()}
    count=len(matched)
    remaining=iter(j for j in range(n) if j not in owner)
    pairs=[matched[i] if i in matched else next(remaining) for i in range(n)]
    return pairs,count

def should_project(arm, initial_cosine):
    if arm not in ARMS or not math.isfinite(initial_cosine) or abs(initial_cosine)>1.000001:
        raise ValueError("Invalid screened projection decision")
    return arm=="projection" and initial_cosine<=SCREEN_COSINE

def anchor_examples(name):
    if name=="math":
        return curriculum(True,4)
    if name=="retention":
        return retention_train.curriculum()
    raise ValueError("Unknown anchor curriculum")

def screening_seed(anchor_curriculum):
    if anchor_curriculum=="math":
        return SEED
    if anchor_curriculum=="retention":
        return RETENTION_SCREEN_SEED
    raise ValueError("Unknown anchor curriculum")

def load_retention_screen_reference():
    path=Path(__file__).with_name("qwen_retention_gradient_reference.json")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=RETENTION_SCREEN_REFERENCE_SHA256:
        raise RuntimeError("Retention screen reference digest mismatch")
    return json.loads(raw)

def compare_retention_screen(matrix, reference):
    expected=reference.get("matrix")
    if not expected or any(len(row)!=len(expected) for row in expected):
        raise ValueError("Invalid retention screen reference matrix")
    if reference.get("threshold")!=SCREEN_COSINE:
        raise ValueError("Retention screen reference threshold mismatch")
    if len(matrix)!=len(expected) or any(len(row)!=len(expected) for row in matrix):
        raise ValueError("Retention screen matrix shape mismatch")
    if any(not math.isfinite(value) for row in matrix for value in row):
        raise ValueError("Nonfinite retention screen matrix")
    threshold=reference["threshold"]
    expected_pairs=reference["matching"]
    expected_count=reference["conflict_count"]
    pairs,count=select_pairs(matrix)
    graph=lambda values:[[value<=threshold for value in row] for row in values]
    reference_graph,observed_graph=graph(expected),graph(matrix)
    graph_digest=lambda values:hashlib.sha256(
        json.dumps(values,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    observed_flat=[value for row in matrix for value in row]
    expected_flat=[value for row in expected for value in row]
    max_deviation=max(abs(a-b) for a,b in zip(observed_flat,expected_flat,strict=True))
    min_margin=min(abs(value-threshold) for value in (*observed_flat,*expected_flat))
    observed_digest=hashlib.sha256(
        json.dumps(matrix,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    reference_digest=hashlib.sha256(
        json.dumps(expected,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    if reference_digest!=RETENTION_SCREEN_REFERENCE["matrix_sha256"]:
        raise RuntimeError("Retention screen matrix reference digest mismatch")
    graph_matches=observed_graph==reference_graph
    matching_matches=pairs==expected_pairs and count==expected_count
    numerically_close=max_deviation<=SCREEN_REPRODUCTION_ATOL
    margin_safe=min_margin>SCREEN_REPRODUCTION_ATOL
    return dict(pass_gate=graph_matches and matching_matches and numerically_close and margin_safe,
        reference_matrix_sha256=reference_digest,observed_matrix_sha256=observed_digest,
        reference_conflict_graph_sha256=graph_digest(reference_graph),
        observed_conflict_graph_sha256=graph_digest(observed_graph),
        max_abs_deviation=max_deviation,absolute_tolerance=SCREEN_REPRODUCTION_ATOL,
        min_threshold_margin=min_margin,matching_matches=matching_matches,
        conflict_graph_matches=graph_matches)

def exposure_gate(training, divergence):
    """Gate on realised exposure, not just the initial screening matrix."""
    m=training["projection"]["metrics"]
    if not math.isfinite(divergence) or divergence<0:
        raise ValueError("Invalid parameter divergence")
    exposed=sum(x["projected"] and x["cosine"]<=SCREEN_COSINE for x in m)
    distinct=training["projection"]["final_sha256"]!=training["rehearsal"]["final_sha256"]
    return dict(exposed=exposed,distinct=distinct,parameter_l2=divergence,
                pass_gate=exposed>=MIN_EXPOSED and distinct and divergence>1e-8)


def balance_exposure_gate(training, divergence):
    metrics=training["ratio_capped"]["metrics"]
    if not math.isfinite(divergence) or divergence<0:
        raise ValueError("Invalid parameter divergence")
    exposed=sum(x["balanced"] for x in metrics)
    distinct=training["ratio_capped"]["final_sha256"]!=training["rehearsal"]["final_sha256"]
    return dict(exposed=exposed,distinct=distinct,parameter_l2=divergence,
                pass_gate=exposed>=MIN_BALANCED_EXPOSURE and distinct and divergence>1e-8)


def combine(target,anchor,project,max_target_anchor_ratio=None):
    """Remove the target-gradient component opposing the anchor, before averaging.
    This is a local Euclidean gradient operation, not a retention guarantee
    after AdamW preconditioning or a finite parameter update. An optional ratio
    cap scales only the target gradient and is a separate, non-projected policy.
    """
    import torch
    if type(project) is not bool or not target or len(target)!=len(anchor):
        raise ValueError("Gradient contract")
    if max_target_anchor_ratio is not None and (
        isinstance(max_target_anchor_ratio,bool)
        or not isinstance(max_target_anchor_ratio,(int,float))
        or not math.isfinite(max_target_anchor_ratio)
        or max_target_anchor_ratio<=0
        or project
    ):
        raise ValueError("Invalid target-to-anchor norm cap")
    if any(x.shape!=y.shape or x.dtype!=y.dtype or not torch.isfinite(x).all() or not torch.isfinite(y).all()
           for x,y in zip(target,anchor,strict=True)):
        raise ValueError("Nonfinite or incompatible gradient")
    dot=sum(torch.sum(x.double()*y.double()) for x,y in zip(target,anchor,strict=True))
    norm=sum(torch.sum(y.double().square()) for y in anchor)
    target_norm=sum(torch.sum(x.double().square()) for x in target)
    conflict=bool(dot<0 and norm>0)
    coefficient=float(dot/norm) if project and conflict else 0.
    ratio=math.sqrt(float(target_norm/norm)) if target_norm>0 and norm>0 else None
    target_scale=1.
    if max_target_anchor_ratio is not None and ratio is not None and ratio>max_target_anchor_ratio:
        target_scale=max_target_anchor_ratio/ratio
    adjusted=[x*target_scale-coefficient*y for x,y in zip(target,anchor,strict=True)]
    after=sum(torch.sum(x.double()*y.double()) for x,y in zip(adjusted,anchor,strict=True))
    result=[(x+y)*.5 for x,y in zip(adjusted,anchor,strict=True)]
    if not all(torch.isfinite(x).all() for x in result):
        raise RuntimeError("Gradient combination failed")
    return result,dict(dot=float(dot),anchor_norm_sq=float(norm),target_norm_sq=float(target_norm),
        conflict=conflict,projected=project and conflict,coefficient=coefficient,adjusted_dot=float(after),
        cosine=float(dot/(norm*target_norm).sqrt()) if norm>0 and target_norm>0 else 0.,
        target_anchor_norm_ratio=ratio,target_scale=target_scale,
        scaled_target_norm_sq=float(target_norm*target_scale**2),balanced=target_scale<1.)

def fresh_dialogues():
    """Eight fresh public four-turn families; train only uses two-turn
    record queries, not these simultaneous corrections or comparison chains.
    The oracle is cross-checked against explicit independent answers.
    """
    S=live.Step
    rows=[]
    for i in range(8):
        a,b,c=(f"FRESH{i}{k}" for k in "ABC")
        x,y,z,w=19+3*i,37+4*i,8+i,61+5*i
        if i%2:
            steps=(S(((a,x),(b,y),(c,z)),"sum",(a,b,c)),
                S(((a,None),(b,w)),"higher",(a,b)),
                S(((a,w),),"higher",(a,b)),
                S(((c,None),),"difference",(b,a)))
            expected=(str(x+y+z),"UNKNOWN","TIE","0")
        else:
            steps=(S(((a,x),(b,y),(c,z)),"higher",(a,b)),
                S(((a,w),(c,None)),"sum",(a,b,c)),
                S(((c,z+2),),"sum",(a,b,c)),
                S(((b,None),),"read",(a,)))
            expected=(b,"UNKNOWN",str(w+y+z+2),str(w))
        if live.oracle(steps)!=expected:
            raise ValueError("Fresh dialogue oracle disagreement")
        users=tuple(live.render(s,"inventory balances",i%2,j==0) for j,s in enumerate(steps))
        rows.append(live.Scenario(f"fresh-{i}","state",i%2,users,expected))
    if len({x.users for x in rows})!=8:
        raise ValueError("Duplicate dialogue")
    return tuple(rows)

def dialogue_summary(rows):
    if len(rows)!=8 or len({r["ident"] for r in rows})!=8 or any(len(r["turns"])!=4 for r in rows):
        raise ValueError("Incomplete fixed dialogue denominator")
    turns=[t for r in rows for t in r["turns"]]
    return dict(planned=len(turns),attempted=sum(t["attempted"] for t in turns),
        complete=sum(t["complete"] for t in turns),correct=sum(t["correct"] for t in turns),
        whole_dialogues=sum(all(t["correct"] for t in r["turns"]) for r in rows),
        unknown_correct=sum(t["correct"] and t["expected"]=="UNKNOWN" for t in turns),
        unknown_total=sum(t["expected"]=="UNKNOWN" for t in turns),
        tokens=sum(t["tokens"] for t in turns),elapsed_ms=sum(t["elapsed_ms"] for t in turns))

def dialogue_pair(a,b):
    key=lambda r:(r["ident"],[t["expected"] for t in r["turns"]])
    if [key(r) for r in a]!=[key(r) for r in b]:
        raise ValueError("Unmatched dialogues")
    p=[(x["correct"],y["correct"]) for l,r in zip(a,b,strict=True) for x,y in zip(l["turns"],r["turns"],strict=True)]
    return dict(n=len(p),gains=sum(not x and y for x,y in p),losses=sum(x and not y for x,y in p),
        both_correct=sum(x and y for x,y in p),neither=sum(not x and not y for x,y in p))

def run(out, anchor_curriculum="math"):
    import torch,transformers,peft
    import torch.nn.functional as F
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer,AutoModelForCausalLM
    from peft import LoraConfig,get_peft_model,get_peft_model_state_dict,set_peft_model_state_dict
    from safetensors.torch import load_file
    if anchor_curriculum not in ("math","retention"):
        raise ValueError("Unknown anchor curriculum")
    out.mkdir(parents=True,exist_ok=False)
    screen_seed=screening_seed(anchor_curriculum)
    torch.manual_seed(screen_seed);torch.set_num_threads(min(4,os.cpu_count() or 1))
    train,dev=data.suite(True),data.suite(False)
    data.verify_splits(train,dev)
    anchors=anchor_examples(anchor_curriculum)
    holdouts=curriculum(False,4)
    dialogues=fresh_dialogues()
    train_users={u for c in train for u in (c.initial,c.current)}|{e.question for e in anchors}
    test_users={u for c in dev for u in (c.initial,c.current)}|{e.question for e in holdouts}|{u for c in dialogues for u in c.users}|{c.question for c in retention.cases()}
    if len(anchors)!=24 or len(train)!=24 or train_users&test_users:
        raise ValueError("Train/held-out overlap")
    root=Path(snapshot_download(repo_id=MODEL,revision=REVISION,allow_patterns=["*.json","*.safetensors","*.txt","*.model"]))
    hashes={p.name:file_digest(p) for p in sorted(root.glob("*.safetensors"))}
    if root.name!=REVISION or hashes!=BASE_HASHES:
        raise RuntimeError("Unpinned base")
    tok=AutoTokenizer.from_pretrained(root,trust_remote_code=False,local_files_only=True)
    base=AutoModelForCausalLM.from_pretrained(root,torch_dtype=torch.float32,trust_remote_code=False,local_files_only=True,low_cpu_mem_usage=True,attn_implementation="sdpa")
    if (base.config.model_type,base.config.num_hidden_layers,base.config.hidden_size,tok.eos_token_id)!=("qwen3",28,2048,151645):
        raise RuntimeError("Wrong architecture")
    eos=tok.eos_token_id
    def config():
        return LoraConfig(task_type="CAUSAL_LM",r=8,lora_alpha=16,lora_dropout=0.,bias="none",
            target_modules=["q_proj"],layers_to_transform=list(LAYERS),layers_pattern="layers")
    model=get_peft_model(base,config(),adapter_name=ARMS[0])
    for name in ARMS[1:]:
        model.add_adapter(name,config())
    state=lambda n:get_peft_model_state_dict(model,adapter_name=n)
    initial={k:v.detach().clone() for k,v in state(ARMS[0]).items()}
    initial_sha=state_digest(initial)
    for name in ARMS[1:]:
        set_peft_model_state_dict(model,initial,adapter_name=name)
        if state_digest(state(name))!=initial_sha:raise RuntimeError("Initialization mismatch")
    encoded=[data.encode(tok,c)[:3] for c in train]
    rehearsal=(
        [encode_math(tok,e,True) for e in anchors]
        if anchor_curriculum=="math"
        else [retention_train.encode(tok,e) for e in anchors]
    )
    eval_items=[]
    for wrong in (False,True):
        for c in dev:
            e=data.example(c,wrong)
            prefix=tok.apply_chat_template([dict(role="system",content=e.system)]+[dict(role=r,content=t) for r,t in e.turns],
                tokenize=True,add_generation_prompt=True,enable_thinking=False)
            condition="wrong_history" if wrong else "correct_history"
            eval_items.append((dict(ident=c.ident+"-"+condition,domain=c.domain,condition=condition,expected=c.expected,lure=c.lure),prefix,c))
    for i,e in enumerate(holdouts):
        if e.domain not in ("quantity","logic","abstraction"):continue
        eval_items.append((dict(ident="math-"+str(i),domain=e.domain,condition="math",expected=e.answer),encode_math(tok,e,False)[2],e))
    # All 32 retention controls, not the eight historically selected controls.
    for c in retention.cases():
        eval_items.append((dict(ident=c.ident,domain=c.domain,condition="retention",expected=list(c.aliases)),retention.prefix(tok,c),c))
    if len(eval_items)!=92 or len({tuple(pr) for _,pr,_ in eval_items})!=92:
        raise ValueError("Fixed evaluation denominator")
    for ident,pr,_ in eval_items:
        if not pr or len(pr)+CAP>1024:raise ValueError("Context limit")
        ident["prompt_sha256"]=hashlib.sha256(json.dumps(pr,separators=(",",":")).encode()).hexdigest()
    if ({tuple(x[1]) for x in encoded}|{tuple(x[2]) for x in rehearsal})&{tuple(pr) for _,pr,_ in eval_items}:
        raise ValueError("Encoded train/held-out overlap")
    def save(name,value):
        (out/(name+".json")).write_text(json.dumps(value,indent=2,allow_nan=False)+"\n")
    # Preflight only on the two disjoint training curricula, with identical
    # initial adapter weights and exactly the objectives used during training.
    model.set_adapter(ARMS[0]);model.train()
    torch.manual_seed(screen_seed)
    screen_params=[p for p in model.parameters() if p.requires_grad]
    def flat_gradient(loss):
        model.zero_grad(set_to_none=True)
        loss.backward()
        if any(p.grad is None or not torch.isfinite(p.grad).all() for p in screen_params):
            raise RuntimeError("Missing or nonfinite screening gradient")
        v=torch.cat([p.grad.detach().flatten().double() for p in screen_params])
        model.zero_grad(set_to_none=True)
        norm=v.norm()
        return v/norm if norm>0 else v
    target_vectors=[]
    for ids,prefix,mask in encoded:
        loss,*_=terminal.objective(model,ids,prefix,mask,eos,True)
        target_vectors.append(flat_gradient(loss));del loss
    anchor_vectors=[]
    for aids,labels,aprefix in rehearsal:
        suffix=aids[len(aprefix):]
        if not suffix or labels!=[-100]*len(aprefix)+suffix:
            raise ValueError("Anchor label contract")
        x=torch.tensor([aids],dtype=torch.long)
        logits=model(input_ids=x,attention_mask=torch.ones_like(x),use_cache=False,logits_to_keep=len(suffix)+1).logits[0,:-1]
        loss=F.cross_entropy(logits.float(),torch.tensor(suffix,dtype=torch.long))
        anchor_vectors.append(flat_gradient(loss));del logits,loss
    matrix=(torch.stack(target_vectors)@torch.stack(anchor_vectors).T).clamp(-1,1).tolist()
    del target_vectors,anchor_vectors
    if any(state_digest(state(n))!=initial_sha for n in ARMS):
        raise RuntimeError("Screening changed initial weights")
    permutation,count=select_pairs(matrix)
    screen_comparison=None
    matrix_sha=hashlib.sha256(json.dumps(matrix,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    graph=[[value<=SCREEN_COSINE for value in row] for row in matrix]
    graph_sha=hashlib.sha256(json.dumps(graph,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    min_margin=min(abs(value-SCREEN_COSINE) for row in matrix for value in row)
    anchors_sha=(retention_train.digest(anchors) if anchor_curriculum=="retention"
        else hashlib.sha256(json.dumps([e.__dict__ for e in anchors],sort_keys=True).encode()).hexdigest())
    manifest=dict(anchor_curriculum=anchor_curriculum,cosines=matrix,anchor_order=permutation,screened_conflicts=count,
        threshold=SCREEN_COSINE,min_screened=MIN_SCREENED,min_exposed=MIN_EXPOSED,
        base_revision=REVISION,screen_seed=screen_seed,initial_sha256=initial_sha,matrix_sha256=matrix_sha,
        conflict_graph_sha256=graph_sha,min_threshold_margin=min_margin,
        target_sha256=data.digest(train),anchors_sha256=anchors_sha)
    manifest["manifest_sha256"]=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    save("screening",manifest)
    if anchor_curriculum=="retention":
        reference=load_retention_screen_reference()
        screen_comparison=compare_retention_screen(matrix,reference)
        observed=dict(matrix_sha256=matrix_sha,initial_adapter_sha256=initial_sha,
            target_curriculum_sha256=data.digest(train),retention_curriculum_sha256=retention_train.digest(anchors),
            screened_conflicts=count)
        expected=dict(initial_adapter_sha256=RETENTION_SCREEN_REFERENCE["initial_adapter_sha256"],
            target_curriculum_sha256=RETENTION_SCREEN_REFERENCE["target_curriculum_sha256"],
            retention_curriculum_sha256=RETENTION_SCREEN_REFERENCE["retention_curriculum_sha256"],
            screened_conflicts=RETENTION_SCREEN_REFERENCE["screened_conflicts"])
        if observed["initial_adapter_sha256"]!=expected["initial_adapter_sha256"] or \
           observed["target_curriculum_sha256"]!=expected["target_curriculum_sha256"] or \
           observed["retention_curriculum_sha256"]!=expected["retention_curriculum_sha256"] or \
           observed["screened_conflicts"]!=expected["screened_conflicts"] or not screen_comparison["pass_gate"]:
            save("report",dict(status="BLOCKED_SCREEN_REPRODUCTION_MISMATCH",screening=manifest,
                screen_comparison=screen_comparison,expected_screen=expected,observed_screen=observed,
                official_ai_rating=None,production_approved=False))
            return
    if count<MIN_SCREENED:
        save("report",dict(status="BLOCKED_INSUFFICIENT_SCREENED_CONFLICTS",screening=manifest,
            official_ai_rating=None,production_approved=False))
        return
    rehearsal=[rehearsal[j] for j in permutation]
    def generate(prefix):
        if not prefix or len(prefix)+CAP>4096:raise ValueError("Live context limit")
        x=torch.tensor([prefix],dtype=torch.long);t=time.monotonic()
        g=model.generate(input_ids=x,attention_mask=torch.ones_like(x),do_sample=False,temperature=None,top_p=None,top_k=None,
            max_new_tokens=CAP,pad_token_id=eos,eos_token_id=eos,use_cache=True)
        tokens,done=completion_tokens(g[0,x.shape[1]:].tolist(),eos,CAP)
        raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
        return raw,bool(done and live.safe(raw)),len(tokens),round((time.monotonic()-t)*1000)
    def evaluate(name,label):
        if name!="base":model.set_adapter(name)
        model.eval();rows=[];dr=[]
        with (model.disable_adapter() if name=="base" else nullcontext()),torch.inference_mode():
            for start in range(0,len(eval_items),4):
                group=eval_items[start:start+4]
                ids,mask=padded_batch([p for _,p,_ in group],eos)
                x=torch.tensor(ids,dtype=torch.long);t=time.monotonic()
                generated=model.generate(input_ids=x,attention_mask=torch.tensor(mask,dtype=torch.long),do_sample=False,
                    temperature=None,top_p=None,top_k=None,max_new_tokens=CAP,pad_token_id=eos,eos_token_id=eos,use_cache=True)
                elapsed=round((time.monotonic()-t)*1000)
                for j,(identity,pr,c) in enumerate(group):
                    tokens,done=completion_tokens(generated[j,x.shape[1]:].tolist(),eos,CAP)
                    raw=tok.decode(tokens[:-1] if done else tokens,skip_special_tokens=False)
                    complete=bool(done and live.safe(raw));cond=identity["condition"]
                    ok=retention.grade(raw,c) if cond=="retention" else grade(raw,c.answer)[0] if cond=="math" else history_grade(raw,c.expected,complete)
                    echo=bool(cond.endswith("_history") and history_grade(raw,c.lure,complete))
                    rows.append(dict(identity,correct=bool(complete and ok),complete=complete,echo=echo,tokens=len(tokens),batch_elapsed_ms=elapsed,output=raw))
                save(label+"-single-partial",rows)
            for c in dialogues:
                messages=[dict(role="system",content=live.SYSTEM.replace("Answer: VALUE","a separate Answer: line with the actual result"))]
                turns=[];failed=False
                for u,expected in zip(c.users,c.expected,strict=True):
                    if failed:
                        turns.append(dict(expected=expected,attempted=False,complete=False,correct=False,output="",tokens=0,elapsed_ms=0,prompt_sha256=None))
                        continue
                    messages.append(dict(role="user",content=u))
                    prefix=tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False)
                    raw,complete,tokens,elapsed=generate(prefix)
                    turns.append(dict(expected=expected,attempted=True,complete=complete,correct=bool(complete and grade(raw,expected)[0]),
                        output=raw,tokens=tokens,elapsed_ms=elapsed,prompt_sha256=hashlib.sha256(json.dumps(prefix,separators=(",",":")).encode()).hexdigest()))
                    if complete:messages.append(dict(role="assistant",content=raw))
                    else:failed=True
                dr.append(dict(ident=c.ident,turns=turns));save(label+"-dialogues-partial",dr)
        return dict(single=rows,dialogues=dr,summary=dialogue_summary(dr))
    def anchor_probe(name):
        model.set_adapter(name);model.eval();values=[]
        with torch.inference_mode():
            for aids,labels,aprefix in rehearsal:
                suffix=aids[len(aprefix):]
                x=torch.tensor([aids],dtype=torch.long)
                logits=model(input_ids=x,attention_mask=torch.ones_like(x),use_cache=False,
                    logits_to_keep=len(suffix)+1).logits[0,:-1]
                value=F.cross_entropy(logits.float(),torch.tensor(suffix,dtype=torch.long))
                if not torch.isfinite(value):raise RuntimeError("Nonfinite anchor probe")
                values.append(float(value))
        return dict(mean=math.fsum(values)/len(values),per_anchor=values)
    training={}
    for name in ARMS:
        model.set_adapter(name)
        before=anchor_probe(name)
        if state_digest(state(name))!=initial_sha:raise RuntimeError("Adapter changed before training")
        model.train();torch.manual_seed(SEED)
        params=[(k,p) for k,p in model.named_parameters() if p.requires_grad]
        if len(params)!=8 or sum(p.numel() for _,p in params)!=131072 or any(f".{name}.weight" not in k or ".q_proj." not in k for k,p in params):
            raise RuntimeError("Trainable parameter scope")
        ps=[p for _,p in params];opt=torch.optim.AdamW(ps,lr=LR,weight_decay=0.,foreach=False)
        metrics=[];started=time.monotonic()
        for step,((ids,prefix,mask),(aids,labels,aprefix)) in enumerate(zip(encoded,rehearsal,strict=True),1):
            initial_cosine=matrix[step-1][permutation[step-1]]
            opt.zero_grad(set_to_none=True)
            loss,ce,eos_loss,eos_margin=terminal.objective(model,ids,prefix,mask,eos,True)
            loss.backward();del loss
            if any(p.grad is None for p in ps):raise RuntimeError("Missing target gradient")
            target=[p.grad.detach().clone() for p in ps]
            opt.zero_grad(set_to_none=True)
            suffix=aids[len(aprefix):]
            if not suffix or labels!=[-100]*len(aprefix)+suffix:raise ValueError("Anchor label contract")
            x=torch.tensor([aids],dtype=torch.long)
            logits=model(input_ids=x,attention_mask=torch.ones_like(x),use_cache=False,logits_to_keep=len(suffix)+1).logits[0,:-1]
            anchor_loss=F.cross_entropy(logits.float(),torch.tensor(suffix,dtype=torch.long))
            if not torch.isfinite(anchor_loss):raise ValueError("Nonfinite anchor")
            av=float(anchor_loss.detach());anchor_loss.backward();del logits,anchor_loss
            if any(p.grad is None for p in ps):raise RuntimeError("Missing anchor gradient")
            anchor=[p.grad.detach().clone() for p in ps]
            ratio_cap=MAX_TARGET_ANCHOR_NORM_RATIO if name=="ratio_capped" else None
            combined,m=combine(target,anchor,should_project(name,initial_cosine),ratio_cap)
            if any(p.grad is not None for _,p in model.named_parameters() if not p.requires_grad):raise RuntimeError("Frozen gradient")
            for p,g in zip(ps,combined,strict=True):p.grad=g
            if not torch.isfinite(torch.nn.utils.clip_grad_norm_(ps,1.)):raise RuntimeError("Nonfinite gradient")
            opt.step()
            if any(not torch.isfinite(p).all() for p in ps):raise RuntimeError("Nonfinite parameters")
            metrics.append(dict(step=step,initial_screened_cosine=initial_cosine,
                screened_conflict=initial_cosine<=SCREEN_COSINE,
                target_ce=ce,terminal_loss=eos_loss,terminal_margin=eos_margin,anchor_ce=av,**m))
            print(name,"step",step,"/",len(encoded),flush=True)
        opt.zero_grad(set_to_none=True);del opt
        final=state_digest(state(name))
        if final==initial_sha:raise RuntimeError("No learned change")
        after=anchor_probe(name)
        if state_digest(state(name))!=final:raise RuntimeError("Anchor probe changed adapter")
        model.save_pretrained(out/"trained",selected_adapters=[name],safe_serialization=True)
        w=out/"trained"/name/"adapter_model.safetensors"
        if state_digest(load_file(str(w),device="cpu"))!=final:raise RuntimeError("Checkpoint mismatch")
        training[name]=dict(initial_sha256=initial_sha,final_sha256=final,raw_sha256=file_digest(w),steps=len(metrics),
            elapsed_ms=round((time.monotonic()-started)*1000),
            anchor_probe_before=before,anchor_probe_after=after,metrics=metrics)
        if name==ARMS[0] and any(state_digest(state(other))!=initial_sha for other in ARMS[1:]):
            raise RuntimeError("Inactive adapter drift")
        save("training",training)
    left,right=state(ARMS[0]),state(ARMS[1])
    if left.keys()!=right.keys():raise RuntimeError("Adapter key mismatch")
    divergence=math.sqrt(sum(float((left[k].double()-right[k].double()).square().sum()) for k in left))
    balance_left,balance_right=state("rehearsal"),state("ratio_capped")
    if balance_left.keys()!=balance_right.keys():raise RuntimeError("Adapter key mismatch")
    balance_divergence=math.sqrt(sum(float((balance_left[k].double()-balance_right[k].double()).square().sum())
        for k in balance_left))
    projection_gate=exposure_gate(training,divergence)
    balance_gate=balance_exposure_gate(training,balance_divergence)
    gate=dict(projection=projection_gate,ratio_capped=balance_gate)
    save("intervention",gate)
    if not projection_gate["pass_gate"] or not balance_gate["pass_gate"]:
        save("report",dict(status="BLOCKED_UNEXERCISED_INTERVENTION",screening=manifest,
            intervention=gate,training=training,official_ai_rating=None,production_approved=False))
        return
    results={}
    for n in ("base",*ARMS,"repeat_base"):
        results[n]=evaluate("base" if n=="repeat_base" else n,n);save(n,results[n])
        if n in ARMS and state_digest(state(n))!=training[n]["final_sha256"]:raise RuntimeError("Evaluation changed weights")
    stable_dialog=lambda rows:[dict(ident=r["ident"],turns=[{k:v for k,v in t.items() if k!="elapsed_ms"} for t in r["turns"]]) for r in rows]
    exact=stable(results["base"]["single"])==stable(results["repeat_base"]["single"]) and stable_dialog(results["base"]["dialogues"])==stable_dialog(results["repeat_base"]["dialogues"])
    comparisons={n:dict(single=paired(results["base"]["single"],results[n]["single"]),dialogues=dialogue_pair(results["base"]["dialogues"],results[n]["dialogues"])) for n in ARMS}
    control=dict(single=paired(results["rehearsal"]["single"],results["projection"]["single"]),
        dialogues=dialogue_pair(results["rehearsal"]["dialogues"],results["projection"]["dialogues"]))
    balance_control=dict(single=paired(results["rehearsal"]["single"],results["ratio_capped"]["single"]),
        dialogues=dialogue_pair(results["rehearsal"]["dialogues"],results["ratio_capped"]["dialogues"]))
    anchor_probe_summary={name:dict(
        before_mean=training[name]["anchor_probe_before"]["mean"],
        after_mean=training[name]["anchor_probe_after"]["mean"],
        delta=training[name]["anchor_probe_after"]["mean"]-training[name]["anchor_probe_before"]["mean"])
        for name in ARMS}
    save("report",dict(status="COMPLETE_PUBLIC_RETENTION_GRADIENT_COMPARISON" if exact else "BLOCKED_REPEAT_DRIFT",
        experiment=dict(
            hypothesis="Capping target-gradient norm at 4x the retention-anchor norm reduces same-anchor post-training loss without held-out regressions.",
            baseline="Matched rehearsal: equal-weight sum of target and anchor gradients.",
            primary_metric="Mean cross-entropy on the same 24 retention-anchor prompts before and after each arm's training.",
            promotion_decision="RESEARCH_ONLY_NOT_PROMOTED"),
        anchor_curriculum=anchor_curriculum,
        screening=manifest,screen_comparison=screen_comparison,intervention=gate,
        anchor_probe_summary=anchor_probe_summary,
        base_reproduced=exact,model=MODEL,revision=REVISION,base_weight_sha256=hashes,train_sha256=data.digest(train),
        anchors_sha256=anchors_sha,dev_sha256=data.digest(dev),fresh_dialogue_sha256=live.digest(dialogues),
        config=dict(cap=CAP,lr=LR,seed=SEED,screen_seed=screen_seed,layers=LAYERS,
            ratio_capped_max_target_anchor_norm=MAX_TARGET_ANCHOR_NORM_RATIO,
            ratio_capped_exposure_min_steps=MIN_BALANCED_EXPOSURE),
        versions=dict(torch=torch.__version__,transformers=transformers.__version__,peft=peft.__version__),training=training,results=results,
        versus_base=comparisons,projection_vs_rehearsal=control,ratio_capped_vs_rehearsal=balance_control,
        official_ai_rating=None,production_approved=False,
        scope=f"Matched 24 target + 24 {anchor_curriculum} anchors per arm, 92 held-out single prompts and 32 live turns per arm. Public FP32 CPU only; projection and target-gradient norm capping are not finite-step retention guarantees. No quantized transfer or independent score."))
    if not exact:raise RuntimeError("Base replay drift")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("--anchor-curriculum",choices=("math","retention"),default="math")
    args=p.parse_args()
    run(args.output,args.anchor_curriculum)
