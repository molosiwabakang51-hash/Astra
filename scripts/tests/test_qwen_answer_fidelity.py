import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_answer_fidelity as q
class FidelityTests(unittest.TestCase):
    def row(self,text,expected="4",**kw):
        return dict(dict(text=text,expected=expected,attempted=True,complete=True,correct=False),**kw)
    def test_duplicate_and_equation(self):
        self.assertEqual(q.category(self.row("Answer: 4Answer: 4")),"duplicate_literal")
        self.assertEqual(q.category(self.row("Answer: 11-7=4Answer: 4")),"verified_equation_format")
        self.assertEqual(q.category(self.row("Answer: 2+2=4")),"verified_equation_format")
        self.assertEqual(q.category(self.row("Answer: 2+3=4")),"wrong_or_unverified")
        self.assertEqual(q.category(self.row("Answer: 3Answer: 4")),"mixed_or_conflicting_markers")
    def test_incomplete_is_not_salvaged(self):
        self.assertEqual(q.category(self.row("Answer: 4",complete=False)),"incomplete")
        self.assertEqual(q.category(self.row("",complete=False,attempted=False)),"not_attempted")
        self.assertEqual(q.category(self.row("Answer: 4",correct=True)),"strict_correct")
    def test_unknown_and_entity_are_not_numeric(self):
        self.assertEqual(q.category(self.row("Answer: 0",expected="UNKNOWN")),"wrong_or_unverified")
        self.assertEqual(q.category(self.row("Answer: TALOAnswer: TALO",expected="TALO")),"duplicate_literal")
        self.assertFalse(q.verified_equation("1-1=0","UNKNOWN"))
    def test_bounded_expression(self):
        for x in ("2**20","__import__('os')","1/0","9"*101,"True","(1+2","1<<100","1000000000*2"):
            self.assertIsNone(q.integer_expr(x))
        self.assertEqual(q.integer_expr("12+(-8)"),4)
        self.assertTrue(q.verified_equation("12+(-8)=4","4"))
        self.assertFalse(q.verified_equation("12+(-8)=5=4","4"))
if __name__=="__main__":unittest.main()
