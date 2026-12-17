"""Verified finite-model witness distillation, public synthetic training only.

Training uses four switches and compound gates; development uses the
existing three-variable symbolic entailment suite plus retention controls.
"""
import hashlib,itertools,json,random
from qwen_rationale_curriculum import grade
SEED=7319621
SYSTEM=("Use only the given facts. You may give a brief derivation. On the final line write Answer: followed by the actual result without punctuation or Markdown. If insufficient information, use UNKNOWN.")
LABELS=("YES","NO","UNKNOWN")

def worlds(op,gate,facts):
    if op not in ("AND","OR","XOR") or not isinstance(gate,tuple) or set(gate)!={0,1,2,3}:raise ValueError("gate")
    a,b,c,d=gate
    if not facts or any(type(i) is not int or not 0<=i<4 or type(v) is not int or v not in (0,1) for i,v in facts):raise ValueError("facts")
    def legal(w):
        x,y=w[a],w[b]
        result=(x and y) if op=="AND" else (x or y) if op=="OR" else x!=y
        return w[c]==int(result) and (not w[c] or w[d]) and all(w[i]==v for i,v in facts)
    return tuple(w for w in itertools.product((0,1),repeat=4) if legal(w))

def label(ws,q):
    if not ws or type(q) is not int or not 0<=q<4:raise ValueError("inconsistent or invalid query")
    values={w[q] for w in ws}
    return "YES" if values=={1} else "NO" if values=={0} else "UNKNOWN"

def teacher(ws,q):
    answer=label(ws,q)
    values={w[q] for w in ws}
    # For uncertainty, explicitly provide one feasible witness on each side.
    # For determined conclusions, list the exact feasible assignments.
    if len(values)==2:
        a=next(w for w in ws if w[q]==0);b=next(w for w in ws if w[q]==1)
        return "Legal assignments in the stated switch order include "+ "".join(map(str,a))+" and "+"".join(map(str,b))+". The queried switch differs, so it is not determined."
    return "All legal assignments in the stated switch order: "+", ".join("".join(map(str,w)) for w in ws)+". The queried switch has value "+str(next(iter(values)))+" in all of them."

def suite():
    rng=random.Random(SEED);pool={x:[] for x in LABELS}
    for op in ("AND","OR","XOR"):
        for gate in ((0,1,2,3),(1,2,3,0),(2,3,0,1),(3,0,1,2)):
            for facts in itertools.chain.from_iterable(itertools.combinations([(i,v) for i in range(4) for v in (0,1)],n) for n in (1,2)):
                if len({i for i,_ in facts})!=len(facts):continue
                ws=worlds(op,gate,facts)
                if not ws:continue
                for q in range(4):
                    if q in {i for i,_ in facts}:continue
                    pool[label(ws,q)].append((op,gate,facts,q,ws))
    records=[]
    # 8 per truth status, different gate/constraint patterns, no duplicate
    # logical specifications. The four-variable training domain is distinct
    # from the three-variable development benchmark.
    for status in LABELS:
        rng.shuffle(pool[status]);seen=set()
        for op,gate,facts,q,ws in pool[status]:
            key=(op,gate,tuple(facts),q)
            if key in seen:continue
            seen.add(key)
            i=len(records);names=tuple(f"{prefix}{i}" for prefix in ("LUM","NEV","SOR","TAV"))
            a,b,c,d=map(lambda j:names[j],gate)
            connective={"AND":"both","OR":"at least one of","XOR":"exactly one of"}[op]
            question=(f"Four binary switches in order {', '.join(names)}. {c} is on exactly when {connective} {a} and {b} are on. "
                f"Whenever {c} is on, {d} is on. "+" ".join(f"{names[j]} is {'on' if v else 'off'}." for j,v in facts)
                +f" Is {names[q]} on? YES if on in every legal assignment, NO if off in every legal assignment, UNKNOWN otherwise.")
            # Avoid ambiguous English scope for inclusive/exclusive OR.
            if op=="OR":question=question.replace(f"at least one of {a} and {b} are on",f"at least one of the two switches {a}, {b} is on")
            if op=="XOR":question=question.replace(f"exactly one of {a} and {b} are on",f"exactly one of the two switches {a}, {b} is on")
            records.append(dict(id=f"witness-{i}",op=op,gate=gate,facts=facts,query=q,question=question,
                answer=status,worlds=ws,rationale=teacher(ws,q)))
            if len(seen)==8:break
    rng.shuffle(records)
    if len(records)!=24 or len({r["question"] for r in records})!=24 or any(sum(r["answer"]==s for r in records)!=8 for s in LABELS):raise ValueError("suite")
    return records

def digest(rows):return hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def encode(tok,row,witness):
    pr=tok.apply_chat_template([dict(role="system",content=SYSTEM),dict(role="user",content=row["question"])],
        tokenize=True,add_generation_prompt=True,enable_thinking=False)
    suffix=tok.encode(("Reason: "+row["rationale"]+"\n" if witness else "")+"Answer: "+row["answer"],add_special_tokens=False)+[tok.eos_token_id]
    if not pr or not suffix or len(pr)+len(suffix)>512:raise ValueError("token budget")
    return pr+suffix,[-100]*len(pr)+suffix,pr
