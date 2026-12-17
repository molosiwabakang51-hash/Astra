import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_compact_budget as q
class CompactBudgetTests(unittest.TestCase):
    def test_interventions_are_separable(self):
        a,b,c=q.POLICIES
        self.assertEqual(a[1],b[1]);self.assertNotEqual(a[2],b[2])
        self.assertEqual(a[2],c[2]);self.assertNotEqual(a[1],c[1])
    def test_strict_generation_outcome(self):
        self.assertTrue(q.score("Answer: 17",True,"17")["correct"])
        for raw,done in (("Answer: 17",False),("Answer: VALUE. 17",True),("<think>\nAnswer: 17",True),("",True)):
            self.assertFalse(q.score(raw,done,"17")["correct"])
    def test_matched_prompt_guard(self):
        a=dict(id="x",group="congruence",expected="17",prompt_sha256="a",correct=True,complete=True,tokens=8,batch_elapsed_ms=10)
        b=dict(a,prompt_sha256="b",correct=False)
        with self.assertRaises(ValueError):q.compare([a],[b])
        self.assertEqual(q.compare([a],[b],False)["losses"],1)
        with self.assertRaises(ValueError):q.compare([a],[dict(b,id="y")],False)
        self.assertEqual(q.stable([a]),q.stable([dict(a,batch_elapsed_ms=20)]))
if __name__=="__main__":unittest.main()
