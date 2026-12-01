import copy,hashlib,json,pathlib,sys,tempfile,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import acie_private_adaptive as a
from bind_acie_private_evidence import validate_attempt,build_run
from test_acie_private_model_only import P,CASE
from test_acie_strategic_v2 import fixture
import evaluate_acie_strategic_v2 as v
POLICY=dict(P,strategy=a.STRATEGY,max_new_tokens=96)

class AdaptiveTests(unittest.TestCase):
    def execute(self,answers,turns=("first","second"),context=4096,policy=POLICY):
        messages=[];caps=[];it=iter(answers)
        def request(endpoint,p):
            if endpoint=="/apply-template":
                messages.append(p["messages"])
                return {"prompt":"Qwen<think>\n\n</think>"}
            if endpoint=="/tokenize":return {"tokens":[1,2]}
            caps.append(p["n_predict"]);self.assertEqual(p["lora"],[{"id":0,"scale":1.}])
            self.assertFalse(p["cache_prompt"])
            x=next(it)
            if x is None:raise OSError("fixture unavailable")
            text,n,stop=x
            return dict(content=text,tokens_predicted=n,stop_type=stop,truncated=False,
                generation_settings=dict(temperature=0.,top_k=1,top_p=1.,min_p=0.,n_predict=p["n_predict"]))
        row=a.execute_case(request,CASE,turns,policy,context,1.)
        validate_attempt(a.validate_trace(row,policy,context),CASE,turns)
        return row,messages,caps
    def test_short_draft_and_actual_selected_history(self):
        row,msg,caps=self.execute([("short",2,"eos"),("next",2,"eos")])
        self.assertEqual(caps,[24,24])
        self.assertEqual(msg[1][-2]["content"],"short")
        self.assertEqual(row["completed_turns"],2)
    def test_revision_budget_and_selected_history(self):
        row,msg,caps=self.execute([("long first",12,"eos"),("revised",3,"eos"),("next",2,"eos")])
        self.assertEqual(caps,[24,72,24])
        self.assertEqual(row["adaptive_trace"][0]["selected"],"revision")
        self.assertEqual(msg[2][-2]["content"],"revised")
        self.assertEqual(row["outputs"][0]["text"],"revised")
    def test_unhealthy_draft_never_injected_and_failed_revision(self):
        row,msg,caps=self.execute([("repeat\nrepeat",4,"eos"),None],("first",))
        self.assertEqual(caps,[24,72])
        self.assertFalse(any(x["role"]=="assistant" for x in msg[1]))
        self.assertEqual(row["failure"],"native_or_context_failure")
        self.assertEqual(row["adaptive_trace"][0]["error"],"revision_failure")
        self.assertEqual(row["outputs"],[])
    def test_incomplete_and_fallback(self):
        row,_,_=self.execute([("draft",24,"limit"),("revision",72,"limit")],("first",))
        self.assertEqual(row["failure"],"incomplete_generation")
        self.assertEqual(row["outputs"][0]["text"],"revision")
        row,_,_=self.execute([("long",12,"eos"),None],("first",))
        self.assertEqual(row["outcome"],"complete")
        self.assertEqual(row["outputs"][0]["text"],"long")
    def test_tamper_and_policy(self):
        row,_,_=self.execute([("long",12,"eos"),("revised",2,"eos")],("first",))
        for key,value in (("selected","draft"),("trigger",None),("error","revision_failure")):
            bad=copy.deepcopy(row);bad["adaptive_trace"][0][key]=value
            with self.assertRaises(ValueError):a.validate_trace(bad,POLICY,4096)
        bad=copy.deepcopy(row);bad["adaptive_trace"][0]["revision"]["tokens"]=73
        with self.assertRaises(ValueError):a.validate_trace(bad,POLICY,4096)
        self.assertFalse(a.adaptive_policy_ok(dict(POLICY,temperature=.1),4096))
        self.assertFalse(a.adaptive_policy_ok(dict(POLICY,strategy="other"),4096))
    def test_recovery_only_keeps_healthy_long_draft(self):
        policy=dict(POLICY,strategy=a.RECOVERY_STRATEGY)
        row,msg,caps=self.execute([("long first",12,"eos"),("next",2,"eos")],policy=policy)
        self.assertEqual(caps,[24,24])
        self.assertEqual(row["outputs"][0]["text"],"long first")
        self.assertEqual(msg[1][-2]["content"],"long first")
        self.assertIsNone(row["adaptive_trace"][0]["trigger"])
        with self.assertRaises(ValueError):a.validate_trace(row,POLICY,4096)

    def test_recovery_only_still_recovers_unhealthy_drafts(self):
        policy=dict(POLICY,strategy=a.RECOVERY_STRATEGY)
        for draft in (("partial",24,"limit"),("repeat\nrepeat",4,"eos"),("<think>invalid",4,"eos")):
            with self.subTest(draft=draft):
                row,msg,caps=self.execute([draft,("recovered",3,"eos")],("first",),policy=policy)
                self.assertEqual(caps,[24,72])
                self.assertEqual(row["outputs"][0]["text"],"recovered")
                self.assertFalse(any(x["role"]=="assistant" for x in msg[1]))
                self.assertEqual(row["outcome"],"complete")

    def test_full_review_binding(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);private=root/"rubrics";private.mkdir();policy=root/"policy.json";policy.write_text(json.dumps(POLICY))
            m,_=fixture();m["configurations"]["adaptive"]["policy_sha256"]=hashlib.sha256(policy.read_bytes()).hexdigest()
            plan=m["runs"][2]["cases"];rows=[];reviews=[]
            for c in plan:
                raw=json.dumps(dict(variant_id=c["variant_id"],user_turns=["fixture"],rubric="fixture only")).encode()
                (private/(c["variant_id"]+".json")).write_bytes(raw);c["rubric_sha256"]=hashlib.sha256(raw).hexdigest()
                output=dict(text="fixture response",tokens=2,stop="eos",truncated=False,elapsed_ms=1)
                row=dict(c,outputs=[output],adaptive_trace=[dict(draft=output,revision=None,trigger=None,selected="draft",error=None)],
                    outcome="complete",failure=None,elapsed_ms=5,native_generated=True,assisted=False,expected_turns=1,completed_turns=1)
                line=json.dumps(row).encode()+b"\n";rows.append(line)
                reviews.append(dict(variant_id=c["variant_id"],line_sha256=hashlib.sha256(line).hexdigest(),credits=2,peak_ram_bytes=100))
            freeze=v.manifest_digest(m);raw=b"".join(rows);sha=hashlib.sha256(raw).hexdigest()
            (root/"private-transcripts.jsonl").write_bytes(raw)
            (root/"execution.json").write_text(json.dumps(dict(status="UNREVIEWED_NATIVE_OUTPUTS",route="adaptive",form="A",configuration=m["configurations"]["adaptive"],freeze_sha256=freeze,attempts=200,transcript_sha256=sha,independent_rating=None)))
            review=dict(form="A",route="adaptive",freeze_sha256=freeze,transcript_sha256=sha,attestations={k:True for k in v.ATTEST},cases=reviews)
            result=build_run(m,freeze,"A","adaptive",private,root,sha,review,policy)
            self.assertEqual(len(result["cases"]),200)
            self.assertTrue(all(not x["assisted"] for x in result["cases"]))
            with self.assertRaises(ValueError):build_run(m,freeze,"A","adaptive",private,root,sha,review)
if __name__=="__main__":unittest.main()
