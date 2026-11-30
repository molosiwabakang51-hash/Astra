"""Audit dependency/limitation records against the unchanged canonical ledger."""
import argparse,collections,json,re
from pathlib import Path
ROW=re.compile(r"^- \[([ x])\] (ACIE-\d{3}) (.+)$",re.M)
STATES={"uninvestigated","under_investigation","mitigation_identified","mitigation_implemented",
        "partially_mitigated","substantially_mitigated","fully_resolved","external_dependency_unavoidable"}
LIMIT_KEYS={"id","description","cause","requirements","severity","impact","mitigation","alternatives","evidence","effect","remaining","resolution","status","next"}
def require(flag,msg):
    if not flag:raise ValueError(msg)
def audit(ledger,graph,register):
    rows=ROW.findall(ledger)
    require(len(rows)==119 and [r[1] for r in rows]==[f"ACIE-{i:03d}" for i in range(1,120)],"canonical rows")
    titles={ident:title for _,ident,title in rows}
    checked={ident for mark,ident,_ in rows if mark=="x"}
    require(set(graph)=={"version","scope","external_dependencies","nodes"} and graph["version"]==1,"graph schema")
    require(set(graph["external_dependencies"])=={"physical_android","independent_custodian"},"external dependency schema")
    nodes=graph["nodes"]
    require(isinstance(nodes,list) and len(nodes)==119 and [n["id"] for n in nodes]==list(titles),"node identity")
    by={n["id"]:n for n in nodes}
    for n in nodes:
        require(set(n)=={"id","title","prerequisites","external"} and n["title"]==titles[n["id"]],"canonical title")
        for field,allowed in (("prerequisites",titles),("external",graph["external_dependencies"])):
            v=n[field];require(isinstance(v,list) and len(set(v))==len(v) and all(x in allowed for x in v),"invalid "+field)
    for n,ext in {"ACIE-012":{"physical_android"},"ACIE-109":{"independent_custodian"},
                  "ACIE-118":{"physical_android","independent_custodian"},"ACIE-119":{"physical_android","independent_custodian"}}.items():
        require(ext<=set(by[n]["external"]),"mandatory external dependency missing")
    memo={};visiting=set();order=[]
    def closure(k):
        require(k not in visiting,"dependency cycle")
        if k in memo:return memo[k]
        visiting.add(k);req=set(by[k]["prerequisites"]);external=set(by[k]["external"])
        for x in by[k]["prerequisites"]:
            a,b=closure(x);req.update(a);external.update(b)
        visiting.remove(k);memo[k]=(req,external);order.append(k)
        return memo[k]
    for n in by:closure(n)
    require(set(register)=={"version","scope","limitations"} and register["version"]==1,"limitation schema")
    lim=register["limitations"];require(isinstance(lim,list),"limitations")
    seen=set();counts=collections.Counter();critical=[];affected=set()
    for d in lim:
        require(set(d)==LIMIT_KEYS and d["id"] not in seen,"limitation identity")
        seen.add(d["id"])
        require(d["status"] in STATES and d["severity"] in {"critical","high","medium","low"},"limitation classification")
        require(isinstance(d["requirements"],list) and len(set(d["requirements"]))==len(d["requirements"]) and bool(d["requirements"]) and all(x in by for x in d["requirements"]),"limitation references")
        require(all(isinstance(d[k],str) and d[k].strip() for k in LIMIT_KEYS-{"requirements"}),"missing mitigation/evidence")
        counts[d["status"]]+=1
        if d["status"]!="fully_resolved":
            affected.update(d["requirements"])
            if d["severity"]=="critical":critical.append(d["id"])
    outstanding=set(by)-checked
    frontier=sorted(k for k in outstanding if not (memo[k][0]-checked) and not memo[k][1])
    leverage=sorted((dict(id=k,open_descendants=sum(k in memo[x][0] for x in outstanding if x!=k)) for k in outstanding),
                    key=lambda x:(-x["open_descendants"],x["id"]))
    return dict(nodes=len(nodes),edges=sum(len(n["prerequisites"]) for n in nodes),legacy_checked=len(checked),
        outstanding=len(outstanding),topological_order=order,engineering_frontier=frontier,
        frontier_caveat="No unchecked prerequisite in provisional graph; not evidence of readiness or completion.",
        high_leverage=leverage,active_limitations=sum(d["status"]!="fully_resolved" for d in lim),
        critical_unresolved=critical,limitation_status_counts=dict(counts),distinct_requirements_affected=len(affected),
        external_dependencies={k:sorted(x for x in outstanding if k in memo[x][1]) for k in graph["external_dependencies"]},
        formal_acceptance="separate R-register, not inferred")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("ledger","graph","register"):p.add_argument(n,type=Path)
    a=p.parse_args();print(json.dumps(audit(a.ledger.read_text(),json.loads(a.graph.read_text()),json.loads(a.register.read_text())),indent=2))
if __name__=="__main__":main()
