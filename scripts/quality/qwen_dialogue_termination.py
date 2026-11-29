"""Controlled inference-policy ablation; never repair or truncate output for scoring."""
import math
from qwen_live_context import SYSTEM,execute
CLEAR_SYSTEM=("Use the user's latest corrections and retain unrelated information. "
    "Your own earlier answers are not evidence. If a result is undetermined, say UNKNOWN. "
    "On the final line write Answer: followed by the actual result. "
    "Do not repeat the answer. Stop after answering.")
ARMS={
    "legacy":(False,1.),
    "clear":(True,1.),
    "legacy_penalty":(False,1.1),
    "clear_penalty":(True,1.1),
}
def policy_tokenizer(tokenize,clear):
    if type(clear) is not bool:raise ValueError("Invalid system policy")
    def wrapped(messages):
        if not messages or messages[0]!=dict(role="system",content=SYSTEM):raise ValueError("Wrong original system")
        return tokenize([dict(role="system",content=CLEAR_SYSTEM if clear else SYSTEM),*[dict(m) for m in messages[1:]]])
    return wrapped

def policy_request(request,penalty):
    if penalty not in (1.,1.1):raise ValueError("Unknown repetition policy")
    def wrapped(endpoint,payload):
        if endpoint!="/completion" or payload.get("repeat_penalty")!=1.:
            raise ValueError("Unexpected completion")
        p=dict(payload,repeat_penalty=penalty)
        # Keep all other sampling settings exactly the same. The pinned
        # native runtime's default repeat_last_n is unchanged in both arms.
        result=request(endpoint,p)
        actual=result.get("generation_settings",{}).get("repeat_penalty")
        if type(actual) not in (int,float) or not math.isclose(actual,penalty,rel_tol=1e-6,abs_tol=1e-8):
            raise ValueError("Native repeat penalty not verified")
        return result
    return wrapped

def trial(request,tokenize,users,arm,scale,seed):
    if arm not in ARMS:raise ValueError("Unknown arm")
    clear,penalty=ARMS[arm]
    return execute(policy_request(request,penalty),policy_tokenizer(tokenize,clear),users,"live",scale,seed)

def diagnostics(rows):
    # Count observed output defects separately; never credit them as answers.
    import re
    observed=[t for row in rows for t in row["turns"] if t["attempted"]]
    return dict(attempted=len(observed),literal_placeholder=sum(bool(re.search(r"(?i)Answer:\s*VALUE\b",t["text"])) for t in observed),
        repeated_answer_marker=sum(len(re.findall(r"(?i)Answer\s*:",t["text"]))>1 for t in observed),
        token_limit=sum(t["stop"]=="limit" for t in observed))

def stable_dialogues(rows):
    return [dict(r,turns=[{k:v for k,v in t.items() if k!="elapsed_ms"} for t in r["turns"]]) for r in rows]

def compare_replays(a,b):
    """Do not silently discard changed fields; identify exact drift by turn."""
    aa,bb=stable_dialogues(a),stable_dialogues(b)
    def identity(r):
        return (r["ident"],r["form"],r["domain"],[t["expected"] for t in r["turns"]])
    if [identity(r) for r in aa]!=[identity(r) for r in bb]:
        raise ValueError("Unmatched replay identities")
    changes=[]
    for x,y in zip(aa,bb,strict=True):
        for u,v in zip(x["turns"],y["turns"],strict=True):
            if u!=v:
                fields=sorted(k for k in set(u)|set(v) if u.get(k)!=v.get(k) or (k in u)!=(k in v))
                changes.append(dict(ident=x["ident"],form=x["form"],turn=u["turn"],fields=fields))
    return dict(exact=aa==bb,changed_turns=changes)
