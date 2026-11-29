"""Replay exact archived public outputs through the actual Android Kotlin guard.

Requires local kotlinc and java; never downloads models or archives.
Diagnostic only: repeated rows across arms are not independent observations.
No score changes, no claim about token savings, Android latency, or production.
"""
import argparse,base64,collections,hashlib,json,statistics,subprocess,tempfile,zipfile
from pathlib import Path
PINS={
    "15305353261":"62447ea6b435e2d65824239e6b683406d9b51cb53a31c160eb34a1dd59bfb81a",
    "15305386898":"5c772fb994efa4c390a6d6831ea8e83bc2bd79b4ff56e6e88bdd6ef81ca30af3",
    "15307570596":"493e5a7b9b6cf28c199728231a3ecc62c9fb012e3c3f9d7f7588fece34693bf9",
    "15288413755":"8d84052e31e619da803b32fafbb99dd845bc8c733d8a1350a13bba44e20bc496",
    "15289627461":"cb82c60ef3cbd81a3a500f51e83cbe1ed46b07bc03d176bc7d070f15efb9ecfe",
    "15290652607":"1574c7059e0e332a71f1edddd59eeac2ed87164f014ab2ad7e42c4d9080080f3",
    "15287820703":"1234885ffba51f37aa96d286a7a09132772b02eec573d809605f0b323806e4ac",
}
BLOB="4c440e68ab1923e08f18bdce7e931edfa75b35e0"
SOURCE=Path(__file__).resolve().parents[2]/"android/app/src/main/java/com/astra/agent/AstraRepetitionGuard.kt"
HARNESS="""package com.astra.agent
import java.util.Base64
fun main() {
    generateSequence(::readLine).forEach { line ->
        val value=String(Base64.getDecoder().decode(line), Charsets.UTF_8)
        val guard=AstraRepetitionGuard()
        val index=value.indices.firstOrNull { guard.accept(value.substring(it,it+1)) }
        val whole=AstraRepetitionGuard().accept(value)
        check(whole == (index!=null))
        for (size in listOf(2,7,19,64)) {
            val g=AstraRepetitionGuard()
            check(value.chunked(size).any { g.accept(it) } == whole)
        }
        println(index?.plus(1) ?: -1)
    }
}
"""

def read_report(root,ident):
    with zipfile.ZipFile(root/f"github-actions-artifact-{ident}.zip") as z:
        if z.namelist().count("report.json")!=1 or z.getinfo("report.json").file_size>16*1024*1024:
            raise ValueError("Invalid archived report")
        raw=z.read("report.json")
    if hashlib.sha256(raw).hexdigest()!=PINS[ident]:raise ValueError("Wrong archived report")
    return json.loads(raw)

def archived_rows(report,ident):
    if ident=="15305353261":
        for route,rows in report["routes"].items():
            for r in rows:
                for t in r["turns"]:
                    if t["attempted"]:yield route,t,t["text"]
        return
    def visit(x):
        if isinstance(x,dict):
            val=x.get("visible_output",x.get("text"))
            if type(x.get("correct")) is bool and isinstance(val,str):
                yield "archive",x,val;return
            for v in x.values():yield from visit(v)
        elif isinstance(x,list):
            for v in x:yield from visit(v)
    yield from visit(report)

def summarize(rows,positions):
    if len(rows)!=len(positions):raise ValueError("Incomplete replay")
    groups=collections.defaultdict(list)
    for (ident,route,t,s),pos in zip(rows,positions,strict=True):
        width=len(s.encode("utf-16-le"))//2
        if type(pos) is not int or not (pos==-1 or 1<=pos<=width):raise ValueError("Invalid detection position")
        groups[(ident,route)].append((t,width,pos))
    result={}
    for (ident,route),values in groups.items():
        hits=[(t,n,p) for t,n,p in values if p>0]
        result[f"{ident}:{route}"]=dict(rows=len(values),correct=sum(t["correct"] for t,n,p in values),
            hits=len(hits),correct_hits=sum(t["correct"] for t,n,p in hits),
            limit_hits=sum(t.get("stop")=="limit" for t,n,p in hits),
            complete_hits=sum(t.get("complete",False) for t,n,p in hits),
            median_utf16_fraction=statistics.median(p/n for t,n,p in hits) if hits else None)
    return result

def run(root):
    raw=SOURCE.read_bytes()
    if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()!=BLOB:raise ValueError("Wrong Kotlin source")
    rows=[(i,*row) for i in PINS for row in archived_rows(read_report(root,i),i)]
    if len(rows)!=1655:raise ValueError("Archived row count changed")
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);(p/"Replay.kt").write_text(HARNESS)
        jar=p/"replay.jar"
        subprocess.run(["kotlinc",str(SOURCE),str(p/"Replay.kt"),"-include-runtime","-d",str(jar)],check=True,timeout=180)
        payload="".join(base64.b64encode(s.encode()).decode()+"\n" for _,_,_,s in rows)
        result=subprocess.run(["java","-jar",str(jar)],input=payload,text=True,capture_output=True,check=True,timeout=60)
    groups=summarize(rows,[int(x) for x in result.stdout.splitlines()])
    return dict(status="RETROSPECTIVE_JVM_ONLY",source_blob=BLOB,archive_hashes=PINS,groups=groups,
        rows=len(rows),correct=sum(g["correct"] for g in groups.values()),correct_hits=sum(g["correct_hits"] for g in groups.values()),
        scope="Actual Kotlin source, UTF16 character replay, whole string and 1/2/7/19/64-unit chunk boundaries. Repeated outputs and reused cases are not independent; detector was designed from public failures. No actual abort timing, device memory, battery or accuracy claim. Deliberate repetition remains a false-positive risk. Default disabled.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("archive_directory",type=Path)
    a=p.parse_args();print(json.dumps(run(a.archive_directory),indent=2,allow_nan=False))
