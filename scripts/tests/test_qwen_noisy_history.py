import pathlib,sys,unittest
from dataclasses import replace
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_noisy_history as q
class HistoryTrainingTests(unittest.TestCase):
    def test_matched_curriculum(self):
        p=q.training()
        self.assertTrue(q.verify_pairs(p))
        self.assertEqual(q.digest(p),q.digest(q.training()))
        self.assertEqual(sum(a.turns==b.turns for a,b in p),16)
        self.assertEqual(sum(a.answer=="UNKNOWN" for a,b in p),8)
        self.assertEqual(sum(a.answer=="TIE" for a,b in p),4)
    def test_reject_user_and_target_drift(self):
        p=list(q.training())
        a,b=p[0];p[0]=(a,replace(b,answer="WRONG"))
        with self.assertRaises(ValueError):q.verify_pairs(p)
        p=list(q.training());a,b=p[0]
        p[0]=(a,replace(b,turns=b.turns[:-1]+(("user","Different"),)))
        with self.assertRaises(ValueError):q.verify_pairs(p)
    def test_no_correct_assistant_reply_in_corrupted_history(self):
        for a,b in q.training():
            for (r,x),(_,y) in zip(a.turns,b.turns):
                if r=="assistant":self.assertNotEqual(x.rsplit("Answer: ",1)[-1],y.rsplit("Answer: ",1)[-1])
                else:self.assertEqual(x,y)
    def test_fresh_oracle_and_disjointness(self):
        f=q.fresh_suite()
        self.assertEqual(len(f),16)
        self.assertTrue(all(s.expected[1:]==("UNKNOWN","TIE","0") for s in f))
        self.assertEqual(len({u for s in f for u in s.users}),64)
        self.assertFalse({u for s in f for u in s.users}&{u for a,b in q.training() for role,u in a.turns if role=="user"})
if __name__=="__main__":unittest.main()
