import copy,hashlib,json,pathlib,sys,tempfile,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import bind_acie_private_evidence as q
from test_acie_strategic_v2 import fixture
from test_acie_private_model_only import P

class BindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name);self.private=self.root/"private";self.private.mkdir()
        self.m,_=fixture();self.plan=self.m["runs"][0]["cases"];self.rows=[]
        for c in self.plan:
            raw=json.dumps(dict(variant_id=c["variant_id"],user_turns=["private question"],rubric="private criteria "+c["variant_id"])).encode()
            (self.private/(c["variant_id"]+".json")).write_bytes(raw);c["rubric_sha256"]=hashlib.sha256(raw).hexdigest()
            self.rows.append(dict(c,outputs=[dict(text="actual output",tokens=3,stop="eos",truncated=False,elapsed_ms=20)],
                outcome="complete",failure=None,elapsed_ms=25,native_generated=True,assisted=False,expected_turns=1,completed_turns=1))
        self.freeze=q.manifest_digest(self.m);self.write()
    def write(self):
        lines=[json.dumps(row).encode()+b"\n" for row in self.rows]
        raw=b"".join(lines);self.sha=q.digest_bytes(raw)
        (self.root/"private-transcripts.jsonl").write_bytes(raw)
        (self.root/"execution.json").write_text(json.dumps(dict(status="UNREVIEWED_NATIVE_OUTPUTS",form="A",route="unmodified",configuration=self.m["configurations"]["unmodified"],freeze_sha256=self.freeze,attempts=200,transcript_sha256=self.sha,independent_rating=None)))
        self.review=dict(form="A",route="unmodified",freeze_sha256=self.freeze,transcript_sha256=self.sha,attestations={k:True for k in q.ATTEST},
            cases=[dict(variant_id=row["variant_id"],line_sha256=q.digest_bytes(line),credits=2,peak_ram_bytes=100) for row,line in zip(self.rows,lines)])
    def build(self):
        return q.build_run(self.m,self.freeze,"A","unmodified",self.private,self.root,self.sha,self.review)
    def test_binding_and_no_private_text(self):
        r=self.build()
        self.assertEqual(len(r["cases"]),200)
        self.assertEqual(r["cases"][0]["elapsed_ms"],25)
        self.assertTrue(r["cases"][0]["evidence_id"].startswith("native-"))
        self.assertNotIn("private question",repr(r))
        self.assertNotIn("actual output",repr(r))
    def test_mutation_reorder_and_hash(self):
        p=self.root/"private-transcripts.jsonl"
        raw=p.read_bytes();p.write_bytes(raw.replace(b"actual output",b"changed"))
        with self.assertRaises(ValueError):self.build()
        p.write_bytes(raw)
        self.review["cases"][0]["line_sha256"]="0"*64
        with self.assertRaises(ValueError):self.build()
        self.rows[0],self.rows[1]=self.rows[1],self.rows[0];self.write()
        with self.assertRaises(ValueError):self.build()
    def test_failed_attempt_and_resources(self):
        self.rows[0].update(outputs=[],outcome="failed",failure="native_or_context_failure",native_generated=False,completed_turns=0);self.write()
        with self.assertRaises(ValueError):self.build()
        self.review["cases"][0]["credits"]=0
        self.assertEqual(self.build()["cases"][0]["outcome"],"failed")
        self.review["cases"][0]["peak_ram_bytes"]=True
        with self.assertRaises(ValueError):self.build()
    def test_invalid_output_and_contamination(self):
        for patch in (dict(assisted=True),dict(completed_turns=True),dict(expected_turns=2),dict(elapsed_ms=1),dict(native_generated=1)):
            old=copy.deepcopy(self.rows[0]);self.rows[0].update(patch);self.write()
            with self.assertRaises(ValueError):self.build()
            self.rows[0]=old
        self.rows[0]["outputs"][0]["stop"]="limit";self.write()
        with self.assertRaises(ValueError):self.build()
    def test_strict_line_and_missing_review(self):
        with self.assertRaises(ValueError):q.strict_line(b'{"x":1,"x":2}')
        with self.assertRaises(ValueError):q.strict_line(b'{"x":NaN}')
        self.review["cases"].pop()
        with self.assertRaises(ValueError):self.build()
    def test_bound_model_only_policy_limits_transcript_tokens(self):
        policy = self.root / "policy.json"
        policy.write_text(json.dumps(P))
        sha = hashlib.sha256(policy.read_bytes()).hexdigest()
        for route in ("optimized", "unmodified"):
            self.m["configurations"][route]["policy_sha256"] = sha
        self.freeze = q.manifest_digest(self.m)
        # The runner allows the pinned server an eight-token accounting margin.
        self.rows[0]["outputs"][0]["tokens"] = P["max_new_tokens"] + 8
        self.write()

        def bind():
            return q.build_run(self.m, self.freeze, "A", "unmodified", self.private,
                               self.root, self.sha, self.review, policy)

        self.assertEqual(bind()["cases"][0]["outcome"], "complete")
        self.rows[0]["outputs"][0]["tokens"] += 1
        self.write()
        with self.assertRaisesRegex(ValueError, "token"):
            bind()

    def test_extended_attempt_binding_and_late_failure(self):
        c=self.plan[0];turns=[f"private turn {i}" for i in range(24)]
        raw=json.dumps(dict(variant_id=c["variant_id"],user_turns=turns,rubric="private criteria")).encode()
        (self.private/(c["variant_id"]+".json")).write_bytes(raw)
        c["rubric_sha256"]=hashlib.sha256(raw).hexdigest()
        row=self.rows[0]
        row.update(c,outputs=[dict(text=f"output {i}",tokens=3,stop="eos",truncated=False,elapsed_ms=20) for i in range(24)],expected_turns=24,completed_turns=24,elapsed_ms=500)
        self.freeze=q.manifest_digest(self.m);self.write()
        self.assertEqual(self.build()["cases"][0]["outcome"],"complete")
        row.update(outputs=row["outputs"][:21],completed_turns=21,outcome="failed",failure="native_or_context_failure")
        self.write()
        with self.assertRaises(ValueError):self.build()
        self.review["cases"][0]["credits"]=0
        self.assertEqual(self.build()["cases"][0]["outcome"],"failed")
if __name__=="__main__":unittest.main()
