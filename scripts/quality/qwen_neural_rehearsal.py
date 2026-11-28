"""Balanced rehearsal of original TRAINING examples only; no evaluation leakage."""
import random
import hashlib
import json
from qwen_rationale_curriculum import DOMAINS, curriculum, encode
SEED=624193
REPLAY_WEIGHT=.25
STEPS=64

def replay_examples(count=STEPS):
    if type(count) is not int or not 6<=count<=96:
        raise ValueError("Invalid rehearsal count")
    examples=curriculum(True,16)
    buckets={d:[e for e in examples if e.domain==d] for d in DOMAINS}
    rng=random.Random(SEED)
    for d in DOMAINS:rng.shuffle(buckets[d])
    # Interleave all six domains rather than repeatedly drawing common labels.
    out=tuple(buckets[DOMAINS[i%len(DOMAINS)]][i//len(DOMAINS)] for i in range(count))
    if len({e.question for e in out})!=count:
        raise RuntimeError("Rehearsal duplicate")
    return out

def encode_replay(tok,e):
    ids,labels,prefix=encode(tok,e,True)
    suffix=ids[len(prefix):]
    head="Reason: "+e.rationale+"\nAnswer: "
    text=head+e.answer
    enc=tok(text,add_special_tokens=False,return_offsets_mapping=True)
    target=list(enc["input_ids"])
    offsets=enc["offset_mapping"]
    if suffix!=target+[tok.eos_token_id] or len(target)!=len(offsets) or any(not 0<=a<b<=len(text) for a,b in offsets):
        raise ValueError("Rehearsal tokenizer boundary changed")
    mask=[int(b>len(head)) for a,b in offsets]+[1]
    if not any(mask[:-1]) or all(mask):raise ValueError("Invalid target mask")
    return ids,prefix,mask

def digest_schedule(rows):
    return hashlib.sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()

def compare_retention(before,after):
    from train_qwen_rationale_transfer import paired
    if len(before)!=20 or len(after)!=20:
        raise ValueError("Incomplete math transfer comparison")
    a={r["ident"]:r for r in before};b={r["ident"]:r for r in after}
    if len(a)!=20 or len(b)!=20 or set(a)!=set(b) or any(a[k]["expected"]!=b[k]["expected"] for k in a):
        raise ValueError("Changed math reference answers")
    if any(type(r["complete"]) is not bool or type(r["correct"]) is not bool or r["correct"] and not r["complete"] for r in before+after):
        raise ValueError("Invalid generation record")
    p=paired(before,after)
    return dict(p,all_prior_answers_retained=p["regressed"]==0,
                production_approved=False,official_ai_rating=None)
