import copy,pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_history_lure_budget as q

class BudgetRecoveryTests(unittest.TestCase):
    def rows(self):
        return [dict(ident=str(i),domain="logic",condition="math",expected="YES",prompt_sha256=str(i),correct=False,complete=False,echo=False,tokens=96,output="unfinished",batch_elapsed_ms=4) for i in range(12)]
    def test_score_preserves_strict_completion_and_terminal_answer(self):
        self.assertTrue(q.score("Reason.\nAnswer: YES",True,"YES")["correct"])
        for raw,done in (("Answer: YES",False),("Answer: YES\nextra",True),("<think>Answer: YES",True),("Answer: NO",True)):
            self.assertFalse(q.score(raw,done,"YES")["correct"])
    def test_matched_changes_and_replay(self):
        a=self.rows();b=copy.deepcopy(a)
        self.assertTrue(q.replay(a,b)["exact"])
        b[0].update(correct=True,complete=True,tokens=120,output="Answer: YES")
        b[1]["batch_elapsed_ms"]=10
        self.assertEqual(q.compare(a,b)["gains"],1)
        self.assertEqual(q.replay(a,b)["different"],["0"])
        b[1]["prompt_sha256"]="changed"
        with self.assertRaises(ValueError):q.compare(a,b)
    def test_trajectory_is_token_exact(self):
        short=[1]*96;long=short+[2]*159+[3]
        self.assertTrue(q.budget_pair(short,long,3,96,256)[4])
        self.assertFalse(q.budget_pair(short,[9]+long[1:],3,96,256)[4])
        with self.assertRaises(ValueError):q.budget_pair(short[:-1],long,3,96,256)
if __name__=="__main__":unittest.main()
