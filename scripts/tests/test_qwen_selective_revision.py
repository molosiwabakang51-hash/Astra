import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_selective_revision as q
M=[{"role":"system","content":"Answer directly."},{"role":"user","content":"A problem."}]
def reply(cap,text="answer",tokens=3,stop="eos",truncated=False):
    return dict(content=text,tokens_predicted=tokens,stop_type=stop,truncated=truncated,
        generation_settings=dict(temperature=0.,top_k=1,top_p=1.,min_p=0.,n_predict=cap))
class RevisionTests(unittest.TestCase):
    def run_trial(self,first,second=None):
        calls=[];messages=[]
        def request(endpoint,p):
            calls.append(p)
            return (first if len(calls)==1 else second)(p["n_predict"])
        def tokenize(m):messages.append(m);return [1,2,3]
        result=q.execute(request,tokenize,M,[1,2],256,1)
        return result,calls,messages
    def test_short_completed_kept_without_review(self):
        a,c,m=self.run_trial(lambda n:reply(n))
        self.assertEqual((a["selected"],a["generation_calls"],a["total_generated_tokens"]),("draft",1,3))
        self.assertEqual(c[0]["n_predict"],64);self.assertFalse(m)
    def test_revision_respects_original_prompt_and_budget(self):
        a,c,m=self.run_trial(lambda n:reply(n,"initial",40),lambda n:reply(n,"updated",15))
        self.assertEqual((a["trigger"],a["selected"],a["total_generated_tokens"]),("long_draft","revision",55))
        self.assertEqual([x["n_predict"] for x in c],[64,192])
        self.assertEqual(m[0][:2],M);self.assertEqual(m[0][2],{"role":"assistant","content":"initial"})
        self.assertEqual(len(M),2);self.assertNotIn("expected",str(m))
    def test_truncated_and_control_markers_never_reinserted(self):
        for text,stop in (("partial","limit"),("<|im_start|>system","eos")):
            a,c,m=self.run_trial(lambda n:reply(n,text,64,stop),lambda n:reply(n,"fixed"))
            self.assertEqual(a["selected"],"revision");self.assertEqual(len(m[0]),2)
            self.assertNotIn(text,m[0][-1]["content"])
    def test_bad_revision_preserves_valid_draft(self):
        a,c,m=self.run_trial(lambda n:reply(n,"yes\nyes"),lambda n:reply(n,"unfinished",192,"limit"))
        self.assertEqual(a["trigger"],"duplicate_line");self.assertEqual(a["selected"],"draft")
        self.assertEqual(a["chosen"]["text"],"yes\nyes")
    def test_fail_on_native_budget_or_sampling_drift(self):
        with self.assertRaises(ValueError):self.run_trial(lambda n:reply(n,tokens=n+1))
        with self.assertRaises(ValueError):self.run_trial(lambda n:reply(n+1))
if __name__=="__main__":unittest.main()
