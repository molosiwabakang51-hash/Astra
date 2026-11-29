"""Read-only analysis of public live model traces; never awards benchmark credit."""
import ast,collections,hashlib,json,re
from pathlib import Path
from qwen_live_context import suite,digest,score,summary
from qwen_weighted_budget import pinned_json
PIN="7db2fe89c3bd93bad702c228411957b30ffc1856e7dd76bef81d928b7f883d0b"
MARKER=re.compile(r"(?i)\bAnswer\s*:\s*")
INTEGER=re.compile(r"-?\d{1,9}\Z")
MAX_ABS=10**9

def integer_expr(value):
    """Small integer arithmetic only. No eval, names, attributes or unbounded work."""
    if not isinstance(value,str) or len(value)>100 or not re.fullmatch(r"[0-9+\-*() \t]+",value):
        return None
    try:
        tree=ast.parse(value.strip(),mode="eval")
        if sum(1 for _ in ast.walk(tree))>31:return None
        def walk(n):
            if isinstance(n,ast.Constant) and type(n.value) is int:v=n.value
            elif isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd)):
                v=walk(n.operand);v=-v if isinstance(n.op,ast.USub) else v
            elif isinstance(n,ast.BinOp) and isinstance(n.op,(ast.Add,ast.Sub,ast.Mult)):
                a,b=walk(n.left),walk(n.right)
                v=a+b if isinstance(n.op,ast.Add) else a-b if isinstance(n.op,ast.Sub) else a*b
            else:raise ValueError("Unsupported expression")
            if abs(v)>MAX_ABS:raise ValueError("Bound")
            return v
        return walk(tree.body)
    except (ValueError,SyntaxError,RecursionError):return None

def verified_equation(value,expected):
    if not INTEGER.fullmatch(expected) or "=" not in value:return False
    parts=value.split("=")
    if not 2<=len(parts)<=5:return False
    return all(integer_expr(p)==int(expected) for p in parts)

def marker_values(text):
    # Do not require a word boundary before a repeated Answer marker; actual
    # native/FP32 traces concatenate the marker directly to the prior answer.
    marks=list(re.finditer(r"(?i)Answer\s*:\s*",text))
    return [text[m.end():marks[i+1].start() if i+1<len(marks) else len(text)].split("\n",1)[0].strip()
        for i,m in enumerate(marks)]

def category(t):
    if not t["attempted"]:return "not_attempted"
    if not t["complete"]:return "incomplete"
    if t["correct"]:return "strict_correct"
    expected=t["expected"]
    values=marker_values(t["text"])
    if not values:return "no_answer_marker"
    exact=[v.casefold()==expected.casefold() for v in values]
    eq=[verified_equation(v,expected) for v in values]
    if len(values)>1 and all(exact):return "duplicate_literal"
    if any(eq) and all(a or b for a,b in zip(exact,eq)):return "verified_equation_format"
    if any(exact) or any(eq):return "mixed_or_conflicting_markers"
    return "wrong_or_unverified"

def answer_type(expected):
    return "unknown" if expected=="UNKNOWN" else "tie" if expected=="TIE" else "number" if INTEGER.fullmatch(expected) else "entity"

def audit(rows,cases):
    identities=lambda r:(r["ident"],r["form"],r["domain"])
    if [identities(r) for r in rows]!=[(c.ident,c.form,c.domain) for c in cases]:
        raise ValueError("Unexpected dialogue identity")
    groups=collections.defaultdict(collections.Counter);details=[]
    for row,case in zip(rows,cases,strict=True):
        if len(row["turns"])!=len(case.expected):raise ValueError("Turn count mismatch")
        scored=score(row["turns"],case)
        for t,s in zip(row["turns"],scored["turns"],strict=True):
            if any(t[k]!=s[k] for k in ("expected","correct","terminal_format")):raise ValueError("Archived grade mismatch")
            if any(type(t[k]) is not bool for k in ("attempted","complete","correct")):raise ValueError("Invalid boolean")
            if t["complete"] and not t["attempted"] or t["correct"] and not t["complete"]:raise ValueError("Impossible completion")
            kind=category(t);typ=answer_type(t["expected"])
            for group in ("all",typ,f"turn_{t['turn']+1}"):
                groups[group]["planned"]+=1;groups[group][kind]+=1
            details.append(dict(ident=case.ident,form=case.form,turn=t["turn"],answer_type=typ,
                category=kind,output_sha256=hashlib.sha256(t["text"].encode()).hexdigest()))
    return dict(groups={k:dict(v) for k,v in sorted(groups.items())},details=details,strict_summary=summary(rows))

def run(path):
    r=pinned_json(path,PIN);cases=suite()
    if r["live_suite_sha256"]!=digest(cases) or not r["archived_source_reproduced"] or not r["source_reproduced"]:
        raise ValueError("Wrong archive")
    arms={"source":r["source_live"],**{k:v["live_rows"] for k,v in r["adapters"].items()}}
    result={k:audit(v,cases) for k,v in arms.items()}
    return dict(status="PUBLIC_RETROSPECTIVE_DIAGNOSTIC",archive_sha256=PIN,arms=result,
        official_ai_rating=None,production_approved=False,
        note="Categories are diagnostics only. Exact duplicate/verified equation is not strict correctness or evidence that the whole reasoning trace is valid. No generated answer modified; no score relaxed. Public reused suite; no independent rating.")
if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("report",type=Path);p.add_argument("output",type=Path)
    a=p.parse_args();a.output.write_text(json.dumps(run(a.report),indent=2,allow_nan=False)+"\n")
