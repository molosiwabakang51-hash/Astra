import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_acie_format_converse as q
class FormatConverseTests(unittest.TestCase):
    def test_enumerated_truth_statuses(self):
        self.assertEqual([q.oracle(r,f,v) for _,r,f,v in q.SPECS],
            ["UNKNOWN","YES","NO","UNKNOWN","NO","UNKNOWN","UNKNOWN","NO","UNKNOWN","YES","UNKNOWN","NO"])
        with self.assertRaises(ValueError):q.oracle(((1,2),),(1,-2),2)
    def test_frozen_suite_and_intervention(self):
        s=q.suite()
        self.assertEqual(len(s),24)
        self.assertEqual(len({x["id"] for x in s}),24)
        self.assertEqual(sum(x["group"]=="fresh_logic" for x in s),12)
        self.assertNotIn("Answer: VALUE.",q.CLEAR)
        self.assertTrue(q.LOGIC.startswith(q.CLEAR))
    def test_frozen_strict_grading_and_pairs(self):
        def row(text,stop="eos"):return dict(outputs=[dict(text=text,stop=stop,truncated=False,tokens=8)])
        self.assertTrue(q.score(row("Reason\nAnswer: 42"),"42")["correct"])
        for s in ("Answer: VALUE. 42","Answer: 42.","<think>\nAnswer: 42","Answer: 42\nAnswer: 42"):
            self.assertFalse(q.score(row(s),"42")["correct"])
        self.assertFalse(q.score(row("Answer: 42","limit"),"42")["correct"])
        a=[dict(id="x",answer="42",correct=False)]
        self.assertEqual(q.pair(a,[dict(a[0],correct=True)])["gains"],1)
        with self.assertRaises(ValueError):q.pair(a,[dict(a[0],id="y")])
if __name__=="__main__":unittest.main()
