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


class AuthorityFactorialTests(unittest.TestCase):
    def test_fresh_balanced_cases(self):
        cases=q.authority_suite()
        self.assertEqual(len(cases),24)
        self.assertTrue(set(c.ident for c in cases).isdisjoint(c.ident for c in q.suite()))
        for domain in ("replacement","missingness","retention","comparison"):
            self.assertEqual(sum(c.domain==domain for c in cases),6)
        self.assertEqual(sum(c.domain=="comparison" and c.expected==c.wrong_prior for c in cases),3)
        self.assertEqual(sum(c.domain=="retention" and c.expected==c.correct_prior for c in cases),6)
    def test_only_system_changes_in_treatment(self):
        for c in q.authority_suite():
            for baseline,treatment in (("correct_history","authority_correct"),("wrong_history","authority_wrong")):
                a,b=q.authority_messages(c,baseline),q.authority_messages(c,treatment)
                self.assertEqual(a[1:],b[1:])
                self.assertNotEqual(a[0],b[0])
            self.assertEqual(q.authority_messages(c,"wrong_history"),q.authority_messages(c,"repeat_wrong"))
            self.assertEqual(q.authority_messages(c,"authority_correct")[:2],q.authority_messages(c,"authority_wrong")[:2])
            self.assertEqual(q.authority_messages(c,"authority_correct")[3:],q.authority_messages(c,"authority_wrong")[3:])
        with self.assertRaises(ValueError):q.authority_messages(q.authority_suite()[0],"neutral_history")
    def test_paired_treatment_and_echo(self):
        cases=q.authority_suite()
        correct=[dict(ident=c.ident,correct=True,complete=True,text="Answer: "+c.expected) for c in cases]
        wrong=[dict(ident=c.ident,correct=c.wrong_prior==c.expected,complete=True,text="Answer: "+c.wrong_prior) for c in cases]
        rows=dict(correct_history=correct,wrong_history=wrong,authority_correct=correct,authority_wrong=correct)
        r=q.authority_summary(rows,cases)["wrong_history_treatment"]
        self.assertEqual(r["all"]["gains"],21)
        self.assertEqual(r["all"]["losses"],0)
        self.assertEqual(r["retention"]["before_lure_echo"],6)
        self.assertEqual(r["retention"]["after_lure_echo"],0)
        rows["authority_wrong"]=list(reversed(correct))
        with self.assertRaises(ValueError):q.authority_summary(rows,cases)

if __name__=="__main__":unittest.main()
