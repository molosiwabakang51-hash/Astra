import copy,hashlib,json,pathlib,sys,tempfile,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import preflight_acie_private_v2 as q
from test_acie_strategic_v2 import fixture

class PrivatePreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name)
        self.manifest,_=fixture()
        for run in self.manifest["runs"]:
            for c in run["cases"]:
                self.write(c,["Private synthetic test "+c["variant_id"]])
    def write(self,c,turns):
        raw=json.dumps(dict(variant_id=c["variant_id"],user_turns=turns,rubric="Synthetic fixture only")).encode()
        (self.root/(c["variant_id"]+".json")).write_bytes(raw)
        c["rubric_sha256"]=hashlib.sha256(raw).hexdigest()
    def check(self):
        return q.audit(self.manifest,q.manifest_digest(self.manifest),self.root)
    def test_all_2400_and_no_prompt_export(self):
        result=self.check()
        self.assertEqual(result["verified_rubrics"],2400)
        self.assertEqual(result["total_user_turns"],2400)
        self.assertEqual(len(result["runs"]),12)
        self.assertNotIn("Private synthetic",json.dumps(result))
        self.assertFalse(result["independent_rating_certified"])
    def test_cosmetic_duplicate_across_forms(self):
        a=self.manifest["runs"][0]["cases"][0]
        b=self.manifest["runs"][-1]["cases"][-1]
        self.write(b,["  PRIVATE  SYNTHETIC TEST "+a["variant_id"].upper()+"  "])
        with self.assertRaisesRegex(ValueError,"duplicate normalized"):self.check()
    def test_missing_extra_and_tampered_bytes(self):
        c=self.manifest["runs"][0]["cases"][0]
        p=self.root/(c["variant_id"]+".json")
        raw=p.read_bytes();p.unlink()
        with self.assertRaises(ValueError):self.check()
        p.write_bytes(raw+b" ")
        with self.assertRaises(ValueError):self.check()
        p.write_bytes(raw)
        (self.root/"unexpected.json").write_text("{}")
        with self.assertRaises(ValueError):self.check()
    def test_external_commitment_and_symlink(self):
        with self.assertRaises(ValueError):q.audit(self.manifest,"0"*64,self.root)
        c=self.manifest["runs"][0]["cases"][0]
        p=self.root/(c["variant_id"]+".json")
        outside=self.root.parent/(self.root.name+"-outside.json")
        outside.write_bytes(p.read_bytes());self.addCleanup(outside.unlink)
        p.unlink();p.symlink_to(outside)
        with self.assertRaises(ValueError):self.check()
    def test_normalization_keeps_turn_boundaries(self):
        self.assertEqual(q.normalized(("Ａ  B","C")),("a b","c"))
        self.assertNotEqual(q.normalized(("a b","c")),q.normalized(("a","b c")))
if __name__=="__main__":unittest.main()
