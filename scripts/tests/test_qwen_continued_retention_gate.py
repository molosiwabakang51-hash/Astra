import pathlib
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
from qwen_continued_retention_gate import evaluate_gate

def rows(n,knowledge=False):
    result=[]
    for i in range(n):
        r=dict(ident=str(i),domain="knowledge" if knowledge else "quantity",expected=["A"] if knowledge else "1",
               prompt_sha256=str(i),complete=True,correct=i%2==0,tokens=2,terminal_format=True)
        if knowledge:r.update(content_correct=i%2==0,reference_nll=1.)
        result.append(r)
    return result

class RetentionGateTests(unittest.TestCase):
    def test_exact_retention(self):
        a,b=rows(20),rows(32,True)
        result=evaluate_gate(a,a,b,b)
        self.assertTrue(result["development_retention_pass"])
        self.assertFalse(result["production_approved"])
        self.assertIsNone(result["official_ai_rating"])
    def test_net_gain_does_not_hide_loss(self):
        a,b=rows(20),rows(32,True)
        c=[dict(r) for r in a]
        c[0]["correct"]=False;c[1]["correct"]=True;c[3]["correct"]=True
        result=evaluate_gate(a,c,b,b)
        self.assertFalse(result["development_retention_pass"])
        self.assertEqual(result["reasoning"]["regressed"],1)
        self.assertEqual(result["reasoning"]["improved"],2)
    def test_format_and_content_loss_separated(self):
        a,b=rows(20),rows(32,True)
        c=[dict(r) for r in b];c[0]["correct"]=False
        result=evaluate_gate(a,a,b,c)
        self.assertIn("previous_strict_knowledge_answer_lost",result["failed_conditions"])
        self.assertNotIn("previous_knowledge_content_lost",result["failed_conditions"])
        c[0]["content_correct"]=False
        self.assertIn("previous_knowledge_content_lost",evaluate_gate(a,a,b,c)["failed_conditions"])
    def test_malformed_or_incomplete(self):
        a,b=rows(20),rows(32,True)
        with self.assertRaises(ValueError):evaluate_gate(a,a[:-1],b,b)
        c=[dict(r) for r in a];c[0]["expected"]="2"
        with self.assertRaises(ValueError):evaluate_gate(a,c,b,b)
        c=[dict(r) for r in a];c[0]["complete"]=False
        with self.assertRaises(ValueError):evaluate_gate(a,c,b,b)
if __name__=="__main__":unittest.main()
