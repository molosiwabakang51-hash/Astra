import pathlib
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_native_broad_transfer as q

class NativeBroadTests(unittest.TestCase):
    def test_retention_reply(self):
        c=q.know.cases()[0]
        r=dict(content="Evaporation",stop_type="eos",truncated=False,tokens_predicted=3,
            generation_settings=dict(temperature=0.,top_k=1,top_p=1.,min_p=0.,n_predict=96))
        self.assertTrue(q.retention_reply(r,c)["correct"])
        x=q.retention_reply(dict(r,content="Reason: phase change.\nAnswer: evaporation"),c)
        self.assertFalse(x["correct"]);self.assertTrue(x["content_correct"])
        self.assertFalse(q.retention_reply(dict(r,stop_type="limit"),c)["content_correct"])
        with self.assertRaises(ValueError):q.retention_reply(dict(r,generation_settings={}),c)
    def test_identity_mismatch(self):
        a=[dict(ident="1",form=0,domain="induction",expected="YES",prompt_sha256="x")]
        q.verify_identities(a,a)
        for b in ([],[dict(a[0],form=1)],[dict(a[0],expected="NO")],[dict(a[0],prompt_sha256="y")]):
            with self.assertRaises(ValueError):q.verify_identities(a,b)
        with self.assertRaises(ValueError):q.verify_identities(a+a,a+a)
    def test_paired_retention_loss(self):
        a=[dict(ident=c.ident,domain=c.domain,expected=list(c.aliases),prompt_sha256=c.ident,
                 complete=True,correct=True,content_correct=True,tokens=3) for c in q.know.cases()]
        b=[dict(x) for x in a];b[0]["correct"]=False;b[1]["correct"]=False;b[1]["content_correct"]=False
        p=q.retention_pairs(a,b)
        self.assertEqual((p["strict"]["lost"],p["content"]["lost"]),(2,1))
        b[0]["complete"]=False
        with self.assertRaises(ValueError):q.retention_pairs(a,b)
    def test_repeat_ignores_only_timing(self):
        a=[dict(correct=True,elapsed_ms=1,output_sha256="a")]
        self.assertEqual(q.stable(a),q.stable([dict(a[0],elapsed_ms=2)]))
        self.assertNotEqual(q.stable(a),q.stable([dict(a[0],output_sha256="b")]))
if __name__=="__main__":unittest.main()
