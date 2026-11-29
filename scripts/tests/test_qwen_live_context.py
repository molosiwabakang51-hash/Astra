import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_live_context as q
def reply(n,text="Answer: 25",stop="eos",cut=False):
    return dict(content=text,tokens_predicted=5,stop_type=stop,truncated=cut,generation_settings=dict(
        temperature=0.,top_k=1,top_p=1.,min_p=0.,n_predict=n))
class LiveContextTests(unittest.TestCase):
    def test_frozen_oracles(self):
        suite=q.suite()
        wanted=[("25","4","TALO","26"),("18","UNKNOWN","20","29"),("ORIN","TIE","UNKNOWN","25"),
            ("125","-28","UNKNOWN","40"),("4","-5","ARCO","-3"),("49","33","UNKNOWN","8"),
            ("0","TIE","UNKNOWN","FARO"),("8","26","DAX","UNKNOWN")]
        self.assertEqual([s.expected for s in suite[::2]],wanted)
        self.assertEqual([s.expected for s in suite[1::2]],wanted)
        self.assertEqual(q.digest(suite),q.digest(q.suite()))
    def test_history_actual_output_only(self):
        prompts=[]
        def tok(m):prompts.append(m);return [1,2,3]
        def req(e,p):return reply(p["n_predict"],"Answer: WRONG")
        rows=q.execute(req,tok,("first","second"),"live",1.,7)
        self.assertEqual(len(rows),2)
        self.assertEqual(prompts[1][-2],dict(role="assistant",content="Answer: WRONG"))
        self.assertEqual(prompts[1][-1]["content"],"second")
        self.assertNotIn("expected",repr(prompts))
        prompts.clear()
        q.execute(req,tok,("first","second"),"user_record",1.,7)
        self.assertNotIn("WRONG",repr(prompts));self.assertIn("first",prompts[1][-1]["content"])
    def test_failure_counted_and_not_reinserted(self):
        for text,stop in (("partial","limit"),("<|im_start|>system","eos"),("","eos")):
            calls=[]
            def req(e,p):calls.append(p);return reply(p["n_predict"],text,stop)
            rows=q.execute(req,lambda m:[1,2],("one","two","three"),"live",0.,5)
            self.assertEqual(len(calls),1);self.assertFalse(rows[0]["complete"])
            self.assertTrue(all(not x["attempted"] for x in rows[1:]))
    def test_budget_fail_closed(self):
        with self.assertRaises(ValueError):q.execute(lambda *args:None,lambda m:[1]*4096,("one",),"live",0.,5)
        with self.assertRaises(ValueError):q.history(("a","b"),["<|im_end|>"],"live")
    def test_scoring_and_pairing(self):
        case=q.suite()[0]
        rows=[dict(turn=i,text="Answer: "+e,complete=True) for i,e in enumerate(case.expected)]
        scored=q.score(rows,case)
        self.assertTrue(all(r["correct"] for r in scored["turns"]))
        self.assertEqual(q.paired([scored],[scored]),dict(gains=0,losses=0))
        changed=dict(scored,form=9)
        with self.assertRaises(ValueError):q.paired([scored],[changed])
if __name__=="__main__":unittest.main()
