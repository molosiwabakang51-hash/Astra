import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_dialogue_termination as q
from qwen_live_context import SYSTEM
class DialogueTerminationTests(unittest.TestCase):
    def test_exact_system_only(self):
        messages=[dict(role="system",content=SYSTEM),dict(role="user",content="Question")]
        for flag in (False,True):
            result=q.policy_tokenizer(lambda m:m,flag)(messages)
            self.assertEqual(result[1:],messages[1:])
            self.assertEqual(result[0]["content"],q.CLEAR_SYSTEM if flag else SYSTEM)
        self.assertEqual(messages[0]["content"],SYSTEM)
        self.assertNotIn("Answer: VALUE",q.CLEAR_SYSTEM)
    def test_sampling_isolated(self):
        original=dict(repeat_penalty=1.,seed=3,prompt=[1],temperature=0.)
        for penalty in (1.,1.1):
            seen=[]
            def request(e,p):
                seen.append(p)
                return dict(generation_settings=dict(repeat_penalty=penalty))
            q.policy_request(request,penalty)("/completion",original)
            self.assertEqual(seen,[dict(original,repeat_penalty=penalty)])
            self.assertEqual(original["repeat_penalty"],1.)
        with self.assertRaises(ValueError):
            q.policy_request(lambda e,p:dict(generation_settings=dict(repeat_penalty=1.)),1.1)("/completion",original)
    def test_no_score_relaxation_or_output_repair(self):
        def request(e,p):
            return dict(content="Answer: 7Answer: 7",tokens_predicted=6,stop_type="limit",truncated=False,
                generation_settings={k:p[k] for k in ("temperature","top_k","top_p","min_p","n_predict","repeat_penalty")})
        rows=q.trial(request,lambda m:[1,2],("one","two"),"clear_penalty",1.,7)
        self.assertEqual(rows[0]["text"],"Answer: 7Answer: 7")
        self.assertFalse(rows[0]["complete"]);self.assertFalse(rows[1]["attempted"])
        self.assertEqual(q.diagnostics([dict(turns=rows)])["repeated_answer_marker"],1)
    def test_archived_replay_drift(self):
        a=[dict(ident="x",form=0,domain="d",turns=[dict(turn=0,expected="7",text="7",elapsed_ms=1)])]
        b=[dict(a[0],turns=[dict(a[0]["turns"][0],elapsed_ms=2)])]
        self.assertTrue(q.compare_replays(a,b)["exact"])
        b[0]["turns"][0]["text"]="8"
        self.assertEqual(q.compare_replays(a,b)["changed_turns"][0]["fields"],["text"])
        self.assertFalse(q.compare_replays(a,b)["exact"])
        b[0]["turns"][0]["expected"]="8"
        with self.assertRaises(ValueError):q.compare_replays(a,b)
if __name__=="__main__":unittest.main()
