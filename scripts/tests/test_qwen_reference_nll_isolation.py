import pathlib,sys,unittest,copy
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_reference_nll_isolation as q

class NLLIsolationTests(unittest.TestCase):
    def rows(self):
        return [dict(ident=str(i),domain="knowledge",expected=["x"],prompt_sha256=str(i),reference_nll=0.25,correct=True,batch_elapsed_ms=5) for i in range(32)]
    def test_exact_and_signed_changes(self):
        a=self.rows();b=copy.deepcopy(a)
        self.assertTrue(q.compare(a,b,archived=True)["exact"])
        b[0]["reference_nll"]+=.125;b[1]["reference_nll"]-=.125;b[2]["batch_elapsed_ms"]=7
        report=q.compare(a,b,archived=True)
        self.assertFalse(report["exact"])
        self.assertEqual(report["different"],2)
        self.assertEqual(report["mean_signed"],0.)
        self.assertEqual(report["max_absolute"],.125)
        self.assertEqual(report["mean_absolute"],.25/32)
    def test_non_nll_archive_change_fails(self):
        a=self.rows();b=copy.deepcopy(a);b[0]["correct"]=False
        with self.assertRaisesRegex(ValueError,"Non-NLL"):q.compare(a,b,archived=True)
        b=copy.deepcopy(a);b[0]["prompt_sha256"]="new"
        with self.assertRaisesRegex(ValueError,"Unmatched"):q.compare(a,b)
    def test_invalid_numbers_and_counts(self):
        a=self.rows()
        for v in (float("nan"),float("inf"),-1,True):
            b=copy.deepcopy(a);b[0]["reference_nll"]=v
            with self.assertRaises(ValueError):q.compare(a,b)
        with self.assertRaises(ValueError):q.compare(a,a[:-1])
        with self.assertRaises(ValueError):q.compare([a[0]]*32,a)
if __name__=="__main__":unittest.main()
