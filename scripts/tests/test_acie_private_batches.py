import copy,hashlib,json,pathlib,sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import run_acie_private_batches as q
from test_acie_strategic_v2 import fixture
from bind_acie_private_evidence import read_transcripts,build_run

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.home=pathlib.Path(self.tmp.name)
        self.root=self.home/"batches";self.root.mkdir()
        self.private=self.home/"private";self.private.mkdir()
        self.m,_=fixture()
        self.cases=self.m["runs"][0]["cases"]
        for c in self.cases:
            raw=json.dumps(dict(variant_id=c["variant_id"],user_turns=["fixture question "+c["variant_id"]],rubric="fixture criteria")).encode()
            (self.private/(c["variant_id"]+".json")).write_bytes(raw)
            c["rubric_sha256"]=hashlib.sha256(raw).hexdigest()
        self.freeze=q.v.manifest_digest(self.m)
        self.plan=q.make_plan(self.m,self.freeze,"A","unmodified");self.ph=q.digest(self.plan)
        self.lines=[]
        for i in range(q.COUNT):
            dest=self.root/q.batch_name(i);dest.mkdir()
            rows=[]
            for j,c in enumerate(self.cases[i*q.SIZE:(i+1)*q.SIZE]):
                failed=(i==3 and j==2)
                row=dict(c,outputs=[] if failed else [dict(text="public synthetic response",tokens=3,stop="eos",truncated=False,elapsed_ms=20)],
                    outcome="failed" if failed else "complete",failure="native_or_context_failure" if failed else None,
                    elapsed_ms=30,native_generated=not failed,assisted=False,expected_turns=1,completed_turns=0 if failed else 1)
                rows.append(json.dumps(row).encode()+b"\n")
            raw=b"".join(rows);self.lines.extend(rows)
            (dest/"private-transcripts.jsonl").write_bytes(raw)
            q.write_json(dest/"execution.json",dict(status="UNREVIEWED_NATIVE_OUTPUTS",route="unmodified",form="A",configuration=self.plan["configuration"],freeze_sha256=self.freeze,attempts=q.SIZE,transcript_sha256=hashlib.sha256(raw).hexdigest(),independent_rating=None))
        self.ledger=dict(protocol=q.PROTOCOL,plan_sha256=self.ph,sealed_batches=[self.seal(i) for i in range(q.COUNT)])
        self.lh=q.digest(self.ledger)
    def seal(self,i):
        return q.inspect_batch(self.m,self.freeze,self.plan,self.ph,i,self.private,self.root)[0]
    def assemble(self):
        return q.assemble(self.m,self.freeze,self.plan,self.ph,self.ledger,self.lh,self.private,self.root,self.home/"assembled")
    def test_assembly_exact_bytes_and_existing_review_binder(self):
        result=self.assemble();dest=self.home/"assembled"
        self.assertEqual(result["attempts"],200);self.assertEqual(result["failed"],1)
        self.assertEqual((dest/"private-transcripts.jsonl").read_bytes(),b"".join(self.lines))
        self.assertEqual(len(read_transcripts(dest/"private-transcripts.jsonl",result["transcript_sha256"])),200)
        review=dict(form="A",route="unmodified",freeze_sha256=self.freeze,transcript_sha256=result["transcript_sha256"],attestations={k:True for k in q.v.ATTEST},cases=[
            dict(variant_id=c["variant_id"],line_sha256=hashlib.sha256(line).hexdigest(),credits=0 if i==62 else 2,peak_ram_bytes=100)
            for i,(c,line) in enumerate(zip(self.cases,self.lines,strict=True))])
        run=build_run(self.m,self.freeze,"A","unmodified",self.private,dest,result["transcript_sha256"],review)
        self.assertEqual(len(run["cases"]),200)
        self.assertEqual(run["cases"][62]["credits"],0)
        self.assertFalse(result["independent_rating_certified"])
        with self.assertRaises(FileExistsError):self.assemble()
    def test_sealed_mutation_and_reordering(self):
        path=self.root/"batch-00"/"private-transcripts.jsonl"
        raw=path.read_bytes();meta=path.parent/"execution.json"
        changed=raw.replace(b"public synthetic response",b"modified response",1)
        path.write_bytes(changed)
        m=q.v.read_json(meta);m["transcript_sha256"]=hashlib.sha256(changed).hexdigest();meta.write_text(json.dumps(m))
        with self.assertRaisesRegex(ValueError,"sealed batch changed"):self.assemble()
        self.assertFalse((self.home/"assembled").exists())
    def test_missing_interrupted_and_duplicate_batches(self):
        path=self.root/"batch-00"/"private-transcripts.jsonl";raw=path.read_bytes()
        path.write_bytes(raw[:-1])
        with self.assertRaises(ValueError):self.seal(0)
        path.write_bytes(raw)
        (self.root/"extra").mkdir()
        with self.assertRaises(ValueError):self.assemble()
        (self.root/"extra").rmdir()
        self.ledger["sealed_batches"][1]=self.ledger["sealed_batches"][0];self.lh=q.digest(self.ledger)
        with self.assertRaises(ValueError):self.assemble()
    def test_external_commitments_and_existing_batch_no_rerun(self):
        bad=copy.deepcopy(self.plan);bad["batch_size"]=10
        with self.assertRaises(ValueError):q.checked_plan(self.m,self.freeze,bad,q.digest(bad))
        with self.assertRaises(ValueError):q.checked_plan(self.m,self.freeze,self.plan,"0"*64)
        with patch.object(q.runner,"_execute_committed") as execute:
            with self.assertRaisesRegex(ValueError,"batch already exists"):
                q.run_batch(self.m,self.freeze,self.plan,self.ph,0,self.private,None,None,None,None,self.root)
            execute.assert_not_called()
        with self.assertRaises(ValueError):q.subset({c["variant_id"]:c for c in self.cases},True)
    def test_wrong_batch_case_identity_and_symlink(self):
        path=self.root/"batch-01"/"private-transcripts.jsonl"
        original=path.read_bytes();path.write_bytes((self.root/"batch-00"/path.name).read_bytes())
        meta=path.parent/"execution.json";m=q.v.read_json(meta);m["transcript_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest();meta.write_text(json.dumps(m))
        with self.assertRaises(ValueError):self.seal(1)
        path.unlink();outside=self.home/"external";outside.write_bytes(original);path.symlink_to(outside)
        with self.assertRaises(ValueError):self.seal(1)
if __name__=="__main__":unittest.main()
