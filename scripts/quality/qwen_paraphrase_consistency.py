"""Matched paraphrase-distribution regularization on answer-token positions.

Only training pairs are consumed; no development labels or external verifier.
The auxiliary objective conditions on the same teacher-forced answer prefix,
not a gold reasoning trace. Full-vocabulary JS does not prove semantic equality.
"""
import math
from qwen_counterfactual_margin import suffix
from qwen_answer_weighted import assistant_loss
WEIGHT=.1

def prepare(tok,task,encoded):
    if len(encoded)!=2:raise ValueError("Expected two equivalent forms")
    ids,mask=suffix(tok,"Answer: ",task.answer)
    if any(len(e[1])+len(ids)>640 for e in encoded) or encoded[0][1]==encoded[1][1]:
        raise ValueError("Invalid paired contexts")
    if encoded[0][0][len(encoded[0][1]):]!=encoded[1][0][len(encoded[1][1]):] or encoded[0][2]!=encoded[1][2]:
        raise ValueError("Different supervision")
    return tuple((e[1],ids,mask) for e in encoded)

def divergence(logits):
    import torch
    import torch.nn.functional as F
    if logits.ndim!=3 or logits.shape[0]!=2 or logits.shape[1]<1 or logits.shape[2]<2 or not torch.isfinite(logits).all().item():
        raise ValueError("Invalid aligned distributions")
    lp=F.log_softmax(logits.float(),dim=-1)
    lm=torch.logaddexp(lp[0],lp[1])-math.log(2.)
    value=.5*((lp[0].exp()*(lp[0]-lm)).sum(-1)+(lp[1].exp()*(lp[1]-lm)).sum(-1)).mean()
    return value.clamp_min(0.)

def answer_divergence(model,pair,pad):
    import torch
    if len(pair)!=2:raise ValueError("Invalid pair")
    a,b=pair
    if a[0]==b[0] or a[1]!=b[1] or a[2]!=b[2] or not a[0] or not b[0] or not a[1] or len(a[1])!=len(a[2]) or any(x not in (0,1) for x in a[2]) or not any(a[2]) or all(a[2]):
        raise ValueError("Unaligned pair")
    n=len(a[1]);seq=[prefix+ids for prefix,ids,_ in pair]
    width=max(map(len,seq))
    x=torch.tensor([[pad]*(width-len(s))+s for s in seq],dtype=torch.long)
    att=torch.tensor([[0]*(width-len(s))+[1]*len(s) for s in seq],dtype=torch.long)
    # Explicit relative positions make the same suffix alignment independent
    # of left-padding lengths. Only actual answer and EOS prediction rows.
    pos=(att.cumsum(-1)-1).clamp_min(0)
    result=model(input_ids=x,attention_mask=att,position_ids=pos,use_cache=False,logits_to_keep=n+1)
    if result.logits.shape[:2]!=(2,n+1):raise RuntimeError("Unexpected logits shape")
    return divergence(result.logits[:,:-1][:,torch.tensor(a[2],dtype=torch.bool),:])

def train_pair(model,encoded,pair,pad,regularized):
    """Identical supervised examples; extra candidate forward/backward disclosed."""
    import torch
    if type(regularized) is not bool or len(encoded)!=2:raise ValueError("Invalid training arm")
    vals=[]
    for ids,prefix,mask in encoded:
        loss=assistant_loss(model,ids,prefix,mask,4.)
        if not torch.isfinite(loss).item():raise RuntimeError("Nonfinite SFT")
        vals.append(float(loss.detach()))
        (.5*loss).backward()
        del loss
    js=0.
    if regularized:
        loss=answer_divergence(model,pair,pad)
        if not torch.isfinite(loss).item():raise RuntimeError("Nonfinite consistency")
        js=float(loss.detach());(WEIGHT*loss).backward();del loss
    return sum(vals)/2,js
