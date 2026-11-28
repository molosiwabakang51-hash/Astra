import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import run_acie_private_model_only as q

P=dict(system="System",max_new_tokens=32,temperature=0.,top_k=1,top_p=1.,min_p=0.,seed=2,enable_thinking=False,threads=4)
CASE=dict(variant_id="v1",family_id="f1",dimension="context",rubric_sha256="a"*64)
def reply(**kw):
    return dict(dict(content="answer",stop_type="eos",truncated=False,tokens_predicted=2,
        generation_settings=dict(temperature=0.,top_k=1,top_p=1.,min_p=0.,n_predict=32)),**kw)

class PrivateRunnerTests(unittest.TestCase):
    def test_rubric_commitment_no_key_in_plan(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);p=root/"v1.json"
            raw=json.dumps(dict(variant_id="v1",user_turns=["first","follow up"],rubric="SECRET ANSWER")).encode()
            p.write_bytes(raw);c=dict(CASE,rubric_sha256=hashlib.sha256(raw).hexdigest())
            plan=q.private_plan(root,{"v1":c})
            self.assertEqual(plan,[(c,("first","follow up"))])
            self.assertNotIn("SECRET ANSWER",repr(plan))
            p.write_bytes(raw+b" ")
            with self.assertRaises(ValueError):q.private_plan(root,{"v1":c})
    def test_multiturn_actual_response_and_no_assistance(self):
        calls=[]
        def request(path,p):
            calls.append((path,p))
            if path=="/apply-template":return {"prompt":"Qwen<think>\n\n</think>\n"}
            if path=="/tokenize":return {"tokens":[1,2]}
            return reply()
        row=q.execute_case(request,CASE,("first","second"),P,128,None)
        self.assertEqual(row["outcome"],"complete")
        self.assertEqual(row["completed_turns"],2)
        self.assertFalse(row["assisted"])
        self.assertEqual(calls[3][1]["messages"][-2],{"role":"assistant","content":"answer"})
        self.assertNotIn("lora",calls[2][1])
        self.assertFalse(calls[2][1]["cache_prompt"])
    def test_context_and_sampling_fail_closed(self):
        def request(path,p):
            if path=="/apply-template":return {"prompt":"Qwen< think>"}
            raise AssertionError("inference must not run")
        self.assertEqual(q.execute_case(request,CASE,("x",),P,128,None)["outcome"],"failed")
        def too_long(path,p):
            if path=="/apply-template":return {"prompt":"Qwen< think><think>\n\n</think>"}
            if path=="/tokenize":return {"tokens":[1]*100}
            raise AssertionError("overbudget inference must not run")
        self.assertEqual(q.execute_case(too_long,CASE,("x",),P,128,None)["outcome"],"failed")
        with self.assertRaises(ValueError):q.response(reply(generation_settings={}),P)
    def test_limit_and_adapter(self):
        def request(path,p):
            if path=="/apply-template":return {"prompt":"Qwen< think><think>\n\n</think>"}
            if path=="/tokenize":return {"tokens":[1,2]}
            self.assertEqual(p["lora"],[{"id":0,"scale":1.}])
            return reply(stop_type="limit")
        r=q.execute_case(request,CASE,("x","y"),P,128,1.)
        self.assertEqual(r["outcome"],"failed")
        self.assertEqual(len(r["outputs"]),1)
        self.assertEqual(r["completed_turns"],0)
    def test_policy(self):
        self.assertTrue(q.policy_ok(P,128))
        for k,v in (("max_new_tokens",100),("threads",True),("temperature",float("nan")),("system","")):
            self.assertFalse(q.policy_ok(dict(P,**{k:v}),128))
if __name__=="__main__":unittest.main()
