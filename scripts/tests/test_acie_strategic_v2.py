import copy
import hashlib
import pathlib
import sys
import tempfile
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_acie_strategic_v2 as q

def fixture():
    configs={}
    for r in q.ROUTES:
        configs[r]=dict(commit="a"*40,base_sha256=q.MODEL,adapter_sha256=None if r=="unmodified" else "b"*64,
            policy_sha256=hashlib.sha256(("model_only" if r in ("unmodified","optimized") else r).encode()).hexdigest(),runtime_sha256="c"*64,
            device_label="handset" if r=="android" else "host",environment="physical_android" if r=="android" else "host_cpu",
            apk_sha256="d"*64 if r=="android" else None,context_tokens=4096)
    m=dict(protocol=q.PROTOCOL+"-freeze",configurations=configs,runs=[]);record=dict(protocol=q.PROTOCOL,runs=[])
    for f in q.FORMS:
        for r in q.ROUTES:
            planned=[];rows=[];i=0
            for d,n in q.COUNTS.items():
                for _ in range(n):
                    g=f"{f}-{i}";v=f"{g}-{r}";i+=1
                    c=dict(variant_id=v,family_id=g,dimension=d,rubric_sha256=hashlib.sha256(v.encode()).hexdigest())
                    planned.append(c)
                    rows.append(dict(c,evidence_id="e-"+v,credits=2,reviewed=True,outcome="complete",route=r,
                        native_generated=True,assisted=r in ("symbolic","complete","android"),elapsed_ms=20,peak_ram_bytes=4096))
            m["runs"].append(dict(form=f,route=r,cases=planned))
            record["runs"].append(dict(form=f,route=r,configuration=dict(configs[r]),cases=rows,
                **{a:True for a in q.ATTEST},physical_device=r=="android",airplane_mode=r=="android",wifi_disabled=r=="android"))
    return m,record

class StrategicTests(unittest.TestCase):
    def check(self,m,r):return q.evaluate(r,m,q.manifest_digest(m))
    def test_weights_routes_and_zero_failures(self):
        m,r=fixture()
        r["runs"][0]["cases"][0].update(outcome="failed",credits=0,native_generated=False)
        x=self.check(m,r)
        self.assertEqual(sum(q.WEIGHTS.values()),100)
        self.assertEqual(sum(q.COUNTS.values()),200)
        self.assertEqual(len(x["routes"]),6)
        self.assertEqual(x["routes"]["unmodified"]["conservative_score"],99.5)
        self.assertEqual(x["routes"]["optimized"]["conservative_score"],100)
        self.assertEqual(x["paired"]["unmodified__optimized"]["gained"],1)
        self.assertFalse(x["independent_rating_certified"]);self.assertFalse(x["release_ready"])
    def test_no_cross_route_average(self):
        m,r=fixture()
        for row in r["runs"][1]["cases"][:50]:row["credits"]=0
        x=self.check(m,r)
        self.assertEqual(x["routes"]["optimized"]["conservative_score"],75)
        self.assertFalse(x["routes"]["optimized"]["numeric_80_met"])
        self.assertEqual(x["routes"]["optimized"]["gap_to_80"],5)
        self.assertEqual(x["routes"]["optimized"]["gap_to_90"],15)
    def test_commitment_and_contamination(self):
        m,r=fixture()
        self.assertEqual(q.evaluate(r,m,"0"*64)["status"],"INCOMPLETE")
        for k,v in (("rubric_sha256","0"*64),("assisted",True),("credits",True),("native_generated",False),("evidence_id",r["runs"][0]["cases"][1]["evidence_id"])):
            bad=copy.deepcopy(r);bad["runs"][0]["cases"][0][k]=v
            self.assertEqual(self.check(m,bad)["status"],"INCOMPLETE",k)
        bad=copy.deepcopy(r);bad["runs"][5]["physical_device"]=False
        self.assertEqual(self.check(m,bad)["status"],"INCOMPLETE")
    def test_distinct_families_and_weights(self):
        m,r=fixture()
        for k,v in (("family_id","unknown-family"),("rubric_sha256",m["runs"][0]["cases"][0]["rubric_sha256"]),("dimension","planning")):
            bad=copy.deepcopy(m);bad["runs"][1]["cases"][0][k]=v
            self.assertEqual(self.check(bad,r)["status"],"INCOMPLETE",k)
        bad=copy.deepcopy(m);bad["configurations"]["optimized"]["policy_sha256"]="e"*64
        self.assertEqual(self.check(bad,r)["status"],"INCOMPLETE")
        bad=copy.deepcopy(m);bad["configurations"]["complete"]["adapter_sha256"]="e"*64
        self.assertEqual(self.check(bad,r)["status"],"INCOMPLETE")
    def test_strict_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"bad.json"
            for s in ('{"x":1,"x":2}','{"x":NaN}','{"x":1e999}'):
                p.write_text(s)
                with self.assertRaises(ValueError):q.read_json(p)
if __name__=="__main__":unittest.main()
