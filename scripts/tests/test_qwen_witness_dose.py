import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_witness_dose as q
class WitnessDoseTests(unittest.TestCase):
    def test_label_margin_and_tie(self):
        self.assertEqual(q.label_stats({"YES":-2.,"NO":-3.,"UNKNOWN":-4.},"YES"),dict(margin=1.,unique_best=True))
        self.assertEqual(q.label_stats({"YES":-2.,"NO":-2.,"UNKNOWN":-4.},"YES"),dict(margin=0.,unique_best=False))
        for bad in ({"YES":float("nan"),"NO":-2.,"UNKNOWN":-4.},{"YES":1.,"NO":-2.,"UNKNOWN":-4.},{"YES":-1.,"NO":-2.}):
            with self.assertRaises(ValueError):q.label_stats(bad,"YES")
    def test_paired_identity_and_nll(self):
        a=[dict(id="a",group="transfer",prompt_sha256="p",expected="YES",margin=-1.,unique_best=False),
            dict(id="b",group="retention_language",prompt_sha256="q",expected="word",nll=.5)]
        b=[dict(a[0],margin=.2,unique_best=True),dict(a[1],nll=.7)]
        result=q.compare(a,b)
        self.assertEqual(result["transfer"]["gains"],1)
        self.assertAlmostEqual(result["transfer"]["mean_margin_change"],1.2)
        self.assertAlmostEqual(result["retention_language"]["mean_nll_change"],.2)
        with self.assertRaises(ValueError):q.compare(a,[dict(b[0],prompt_sha256="z"),b[1]])
        with self.assertRaises(ValueError):q.compare(a,b[::-1])
    def test_frozen_scale_grid_and_scope(self):
        self.assertEqual(q.SCALES,(1.,4.,8.))
        self.assertEqual(set(q.PINS),{"answer","witness"})
        self.assertTrue(all(len(h)==64 for pair in q.PINS.values() for h in pair))
if __name__=="__main__":unittest.main()
