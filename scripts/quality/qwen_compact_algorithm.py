"""Compact verified algorithm traces, public synthetic training/development.

Training uses small moduli and short recurrence lengths. Development uses
disjoint larger moduli and longer trajectories. No private acceptance data.
"""
import hashlib,itertools,json,random
from math import gcd
SEED=6013729
SYSTEM=("Solve the problem using only the stated information. Keep intermediate calculations compact. "
        "On the final line write Answer: followed by the actual integer result without punctuation or Markdown.")
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def crt(a,b,p,q):
    if not (0<=a<p and 0<=b<q and gcd(p,q)==1):raise ValueError("invalid congruence")
    k=next(k for k in range(q) if (a+p*k)%q==b)
    result=a+p*k
    return result,f"x={a}+{p}k; k={k} is the first k in 0..{q-1} giving remainder {b}; x={result}."

def recurrence(x,y,n,m):
    if not (0<=x<m and 0<=y<m and 1<=n<=12 and 2<=m<=100):raise ValueError("invalid recurrence")
    states=[(x,y)]
    for _ in range(n):
        x,y=(x+2*y)%m,(2*x+y+1)%m
        states.append((x,y))
    return y,"Simultaneous states: "+" -> ".join(f"({a},{b})" for a,b in states)+"."

def suite(train):
    rng=random.Random(SEED if train else SEED+1);out=[]
    pairs=((3,5),(4,7),(5,8)) if train else ((11,13),(13,17),(11,19),(17,19))
    moduli=(5,7,8) if train else (19,23,29,31)
    count=12 if train else 8
    used=set()
    for i in range(count):
        p,q=pairs[i%len(pairs)]
        while True:
            a,b=rng.randrange(p),rng.randrange(q)
            if (a,b,p,q) not in used:break
        used.add((a,b,p,q));ans,trace=crt(a,b,p,q)
        out.append(dict(id=("train" if train else "dev")+f"-crt-{i}",group="congruence",params=[a,b,p,q],
            question=f"Find the least nonnegative integer with remainder {a} modulo {p} and remainder {b} modulo {q}.",
            answer=str(ans),trace=trace))
        m=moduli[i%len(moduli)];n=rng.randrange(2,5) if train else rng.randrange(6,9)
        while True:
            x,y=rng.randrange(m),rng.randrange(m)
            if (x,y,n,m) not in used:break
        used.add((x,y,n,m));ans,trace=recurrence(x,y,n,m)
        out.append(dict(id=("train" if train else "dev")+f"-rec-{i}",group="simultaneous_recurrence",params=[x,y,n,m],
            question=f"Start at (x,y)=({x},{y}). Repeat exactly {n} times, updating simultaneously: x'=(x+2*y) mod {m}; y'=(2*x+y+1) mod {m}. What is the final y?",
            answer=str(ans),trace=trace))
    rng.shuffle(out)
    if len({r["question"] for r in out})!=2*count:raise ValueError("duplicate cases")
    return out

def encode(tok,row,trace):
    pr=tok.apply_chat_template([dict(role="system",content=SYSTEM),dict(role="user",content=row["question"])],
        tokenize=True,add_generation_prompt=True,enable_thinking=False)
    suffix=tok.encode((row["trace"]+"\n" if trace else "")+"Answer: "+row["answer"],add_special_tokens=False)+[tok.eos_token_id]
    if not pr or not suffix or len(pr)+len(suffix)>512:raise ValueError("budget")
    return pr+suffix,[-100]*len(pr)+suffix,pr
