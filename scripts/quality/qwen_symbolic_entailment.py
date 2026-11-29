"""Bounded propositional solver for model-produced JSON, not natural language."""
import json,re
from itertools import product
from dataclasses import dataclass
SYMBOL=re.compile(r"[A-Z][A-Z0-9_]{0,15}\Z")
SYSTEM=("Translate the user's binary logic problem into a JSON constraint program, not an answer. "
 "Output exactly one JSON object with keys variables, clauses, query. variables lists all variable names. "
 "clauses is a list of nonempty lists of signed variable strings; prefix ! means false, no prefix means true. "
 "Each list is OR, all lists are AND. A fact is a single-literal clause. Represent implication A -> B "
 "as [\"!A\",\"B\"], equivalence as both directions, exactly one of A,B as [\"A\",\"B\"] and [\"!A\",\"!B\"]. "
 "query is the variable whose truth is evaluated. Do not add facts. No explanations, markdown or answer keys.")
@dataclass(frozen=True)
class Program:
    variables:tuple
    clauses:tuple
    query:str
def parse(text):
    if not isinstance(text,str) or not 0<len(text.encode("utf-8"))<=8192:raise ValueError("Program length")
    def unique(pairs):
        d={}
        for k,v in pairs:
            if k in d:raise ValueError("Duplicate key")
            d[k]=v
        return d
    def bad(_):raise ValueError("Nonfinite JSON")
    try:obj=json.loads(text,object_pairs_hook=unique,parse_constant=bad)
    except (json.JSONDecodeError,RecursionError) as e:raise ValueError("Invalid JSON") from e
    if not isinstance(obj,dict) or set(obj)!={"variables","clauses","query"}:raise ValueError("Wrong keys")
    v,c,q=obj["variables"],obj["clauses"],obj["query"]
    if not isinstance(v,list) or not 1<=len(v)<=8 or any(not isinstance(x,str) or not SYMBOL.fullmatch(x) for x in v) or len(set(v))!=len(v):raise ValueError("Variables")
    if not isinstance(q,str) or q not in v:raise ValueError("Query")
    if not isinstance(c,list) or not 1<=len(c)<=32:raise ValueError("Clauses")
    for clause in c:
        if not isinstance(clause,list) or not 1<=len(clause)<=8 or any(not isinstance(x,str) or x.lstrip("!") not in v or x.startswith("!!") for x in clause):raise ValueError("Literal")
        if len(set(clause))!=len(clause):raise ValueError("Repeated literal")
    return Program(tuple(sorted(v)),tuple(tuple(x) for x in c),q)
def worlds(p):
    if not isinstance(p,Program):raise ValueError("Program type")
    p=parse(json.dumps(dict(variables=p.variables,clauses=p.clauses,query=p.query)))
    n=len(p.variables);full=(1<<(1<<n))-1
    masks={v:sum(1<<i for i in range(1<<n) if (i>>j)&1) for j,v in enumerate(p.variables)}
    feasible=full
    for c in p.clauses:
        mask=0
        for lit in c:mask|=full^masks[lit[1:]] if lit.startswith("!") else masks[lit]
        feasible&=mask
    return tuple(tuple((i>>j)&1 for j in range(n)) for i in range(1<<n) if (feasible>>i)&1)
def solve(p):
    ws=worlds(p)
    if not ws:return "INCONSISTENT"
    values={w[p.variables.index(p.query)] for w in ws}
    return "YES" if values=={1} else "NO" if values=={0} else "UNKNOWN"
def execute(text,complete):
    if type(complete) is not bool:raise ValueError("Completion type")
    if not complete:return dict(status="incomplete",answer=None,program=None)
    try:p=parse(text);answer=solve(p)
    except ValueError:return dict(status="invalid_program",answer=None,program=None)
    return dict(status="inconsistent_program" if answer=="INCONSISTENT" else "solved",answer=None if answer=="INCONSISTENT" else answer,program=dict(variables=list(p.variables),clauses=[list(c) for c in p.clauses],query=p.query))
@dataclass(frozen=True)
class Case:
    ident:str
    variables:tuple
    rules:tuple
    query:str
    forms:tuple
def reference_worlds(case):
    def holds(rule,w):
        op,a,b=rule;x=w[a]
        if op=="fact":return x==b
        y=w[b]
        return {"imp":not x or y,"iff":x==y,"xor":x!=y,"or":x or y,"nand":not(x and y)}[op]
    return tuple(bits for bits in product((0,1),repeat=len(case.variables)) if all(holds(r,dict(zip(case.variables,bits))) for r in case.rules))
def reference_answer(case):
    ws=reference_worlds(case)
    if not ws:raise ValueError("Invalid public task")
    vals={w[case.variables.index(case.query)] for w in ws}
    return "YES" if vals=={1} else "NO" if vals=={0} else "UNKNOWN"
def fidelity(program,case):
    if program is None:return False
    p=parse(json.dumps(program))
    return p.variables==case.variables and p.query==case.query and set(worlds(p))==set(reference_worlds(case))
def suite():
    rows=(
        ((("fact","A",1),("imp","A","B"),("imp","B","C")),"C"),
        ((("fact","C",1),("iff","B","C"),("imp","B","A")),"A"),
        ((("fact","A",0),("or","A","B"),("iff","B","C")),"C"),
        ((("fact","B",0),("xor","A","B"),("imp","A","C")),"C"),
        ((("fact","C",0),("imp","B","C"),("imp","A","B")),"A"),
        ((("fact","A",1),("nand","A","B"),("iff","B","C")),"C"),
        ((("fact","B",1),("xor","A","B"),("iff","A","C")),"C"),
        ((("fact","C",0),("iff","B","C"),("imp","A","B")),"A"),
        ((("fact","B",1),("imp","A","B"),("iff","B","C")),"A"),
        ((("fact","C",0),("nand","A","B"),("imp","B","C")),"A"),
        ((("fact","A",1),("or","A","B"),("imp","C","A")),"B"),
        ((("fact","C",1),("xor","A","B"),("imp","A","C")),"B"),
    )
    result=[]
    for i,(rules,q) in enumerate(rows):
        names=tuple(chr(68+i%5+j*5) for j in range(3))
        ren=dict(zip("ABC",names));rs=tuple((op,ren[a],b if op=="fact" else ren[b]) for op,a,b in rules);query=ren[q]
        def render(r,form):
            op,a,b=r
            if op=="fact":return f"{a} is {'true' if b else 'false'}" if form==0 else f"{a} is {'enabled' if b else 'disabled'}"
            return ({"imp":f"If {a} is true then {b} is true","iff":f"{a} is true exactly when {b} is true","xor":f"Exactly one of {a} and {b} is true","or":f"At least one of {a} and {b} is true","nand":f"{a} and {b} cannot both be true"} if form==0 else {"imp":f"Enabling {a} requires {b} to be enabled","iff":f"{a} and {b} always have the same state","xor":f"{a} and {b} always have different states","or":f"Disabling both {a} and {b} is forbidden","nand":f"Enabling both {a} and {b} is forbidden"})[op]
        forms=[]
        for f in (0,1):
            prefix=("All listed variables have binary truth values. " if not f else "Each named switch is enabled (true) or disabled (false). ")
            clauses=". ".join(render(r,f) for r in (rs if not f else tuple(reversed(rs))))
            forms.append(prefix+clauses+f". Is {query} necessarily true? Answer YES if true in every legal assignment, NO if false in every legal assignment, UNKNOWN if both are possible.")
        result.append(Case(f"symbolic-{i:02d}",names,rs,query,tuple(forms)))
    labels=[reference_answer(c) for c in result]
    if any(labels.count(x)!=4 for x in ("YES","NO","UNKNOWN")):raise RuntimeError("Unbalanced suite")
    return tuple(result)
