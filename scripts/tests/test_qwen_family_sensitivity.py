import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_family_sensitivity as q
class FamilySensitivityTests(unittest.TestCase):
    def pair(self):
        a=[dict(ident=i,form=f,expected="YES",correct=False) for i in ("A","B") for f in (0,1)]
        b=[dict(x,correct=(x["ident"]=="A")) for x in a]
        return a,b
    def test_single_family_gain(self):
        a,b=self.pair();r=q.compare(a,b)
        self.assertEqual(r["families"],2);self.assertEqual(r["prompt"]["delta_pp"],50.)
        self.assertEqual(r["robust"]["delta_pp"],50.);self.assertEqual(r["prompt"]["sign_flip_fraction"],1.)
        self.assertEqual(r["prompt"]["leave_one_out_pp"],[0.,100.])
        self.assertEqual(q.compare(a,b),r)
    def test_identical_and_reversal(self):
        a,b=self.pair()
        self.assertEqual(q.compare(a,a)["prompt"]["bootstrap_95_pp"],[0.,0.])
        self.assertEqual(q.compare(b,a)["robust"]["delta_pp"],-50.)
    def test_bad_pairing(self):
        a,b=self.pair()
        for bad in (b[:-1],b[::-1],[dict(b[0],correct=1)]+b[1:],[dict(b[0],expected="NO")]+b[1:]):
            with self.assertRaises(ValueError):q.compare(a,bad)
        a[1]["form"]=0;b[1]["form"]=0
        with self.assertRaises(ValueError):q.compare(a,b)
    def test_mixed_families_not_independent_prompts(self):
        a,b=self.pair();a[0]["correct"]=True;b[0]["correct"]=False;b[1]["correct"]=True
        r=q.compare(a,b)
        self.assertEqual(r["prompt"]["delta_pp"],0.)
        self.assertEqual(r["prompt"]["zero"],2)
if __name__=="__main__":unittest.main()
