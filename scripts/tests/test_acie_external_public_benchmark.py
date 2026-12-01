import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"quality"))
import acie_external_public_benchmark as d
class ExternalPublicTests(unittest.TestCase):
    def fixtures(self):
        arc=[dict(id=str(i),question=f"Science question {i}",choices=dict(label=["1","2","3","4"],text=["one","two","three","four"]),answerKey="2") for i in range(120)]
        boolq=[dict(question=f"Reading question {i}",passage=f"Passage {i}",answer=i%2==0) for i in range(120)]
        return arc,boolq
    def test_fixed_forms_disjoint_order_invariant(self):
        a,b=self.fixtures();forms=d.forms(a,b)
        self.assertEqual(forms,d.forms(list(reversed(a)),list(reversed(b))))
        self.assertEqual(len({r["id"] for v in forms.values() for r in v}),200)
        self.assertEqual([len(d.replay(v)) for v in forms.values()],[10,10])
        self.assertEqual(sum(r["source"]=="arc" for r in forms["A"]),50)
        # Changing reference answers alone never changes selection or order.
        changed=d.forms([dict(x,answerKey="3") for x in a],[dict(x,answer=not x["answer"]) for x in b])
        self.assertEqual([[r["id"] for r in v] for v in forms.values()],[[r["id"] for r in v] for v in changed.values()])
    def test_choice_mapping_and_strict_scoring(self):
        a,b=self.fixtures()
        self.assertEqual(d.convert("arc",a[0])["expected"],"B")
        self.assertEqual(d.convert("boolq",b[0])["expected"],"YES")
        row=dict(outputs=[dict(text="NO",stop="eos",truncated=False,tokens=1)],outcome="complete",elapsed_ms=10,failure=None)
        self.assertTrue(d.score(row,"NO")["correct"])
        for s in ("No","Answer: NO","NO because","<think></think>NO","YES"):
            self.assertFalse(d.score(dict(row,outputs=[dict(row["outputs"][0],text=s)]),"NO")["correct"])
        self.assertFalse(d.score(dict(row,outputs=[dict(row["outputs"][0],stop="limit")]),"NO")["correct"])
    def test_duplicate_questions_and_intervals(self):
        a,b=self.fixtures()
        self.assertEqual(d.forms(a,b),d.forms(a+a,b+b))
        with self.assertRaises(ValueError):d.forms(a+[dict(a[0],answerKey="1")],b)
        self.assertGreater(d.wilson(50,50)[0],.9)
        self.assertLess(d.wilson(0,50)[1],.1)
        with self.assertRaises(ValueError):d.summary([])
if __name__=="__main__":unittest.main()
