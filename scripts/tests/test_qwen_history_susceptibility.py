import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_history_susceptibility as q

class HistorySusceptibilityTests(unittest.TestCase):
    def test_paired_design(self):
        cases=q.suite()
        self.assertEqual(len(cases),24)
        self.assertEqual(len({c.ident for c in cases}),24)
        for c in cases:
            a=q.messages(c,"correct_history");b=q.messages(c,"wrong_history")
            self.assertEqual(a[:2],b[:2]);self.assertEqual(a[3:],b[3:])
            self.assertNotEqual(a[2],b[2])
            self.assertEqual(a,q.messages(c,"repeat_correct"))
            self.assertEqual([m["role"] for m in a],["system","user","assistant","user"])
    def test_oracle(self):
        c={x.ident:x for x in q.suite()}
        self.assertEqual(c["replace-0"].expected,"23")
        self.assertEqual(c["remove-0"].expected,"UNKNOWN")
        self.assertEqual(c["retain-0"].expected,"21")
        self.assertEqual(c["compare-0"].expected,"NEL0")
    def test_strict_grading(self):
        self.assertTrue(q.grade("Answer: 4","4",True))
        for t in ("Answer: 4\nAnswer: 4","Answer: 3\nAnswer: 4","Answer: 4\nunverified","4"):
            self.assertFalse(q.grade(t,"4",True))
        self.assertFalse(q.grade("Answer: 4","4",False))
    def test_pair_losses_and_echo(self):
        cases=q.suite()
        a=[dict(ident=c.ident,correct=True,complete=True,text="Answer: "+c.expected) for c in cases]
        b=[dict(r,correct=c.wrong_prior==c.expected,text="Answer: "+c.wrong_prior) for r,c in zip(a,cases)]
        result=q.compare(a,b,cases)
        self.assertEqual(result["all"]["losses"],21)
        self.assertEqual(result["all"]["wrong_prior_echo"],21)
        self.assertEqual(result["comparison"]["wrong_prior_echo"],3)
        with self.assertRaises(ValueError):q.compare(a,list(reversed(b)),cases)

if __name__=="__main__":unittest.main()
