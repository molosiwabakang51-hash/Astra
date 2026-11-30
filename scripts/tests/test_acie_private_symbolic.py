import copy,hashlib,json,pathlib,sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import acie_private_symbolic as q
from bind_acie_private_evidence import validate_attempt,build_run
from test_acie_private_model_only import P,CASE
from test_acie_strategic_v2 import fixture
import evaluate_acie_strategic_v2 as v
POLICY=dict(P,strategy=q.SYMBOLIC,bridge_sha256="a"*64,max_new_tokens=96)
QUESTION="Buy 4 boxes at 7 coins each. Reply only with the number."

def invoke(op,question,proposal=None):
    if op=="plan":return "Plan "+question
    if proposal=="CALC: 4*7":return "28","Synthesis result 28"
    return None

class SymbolicTests(unittest.TestCase):
    def execute(self,answers,turns=(QUESTION,),tool=invoke):
        calls=[];messages=[];it=iter(answers)
        def request(endpoint,p):
            if endpoint=="/apply-template":
                messages.append(p["messages"])
                return {"prompt":"Qwen<think>\n\n</think>"}
            if endpoint=="/tokenize":return {"tokens":[1,2]}
            calls.append(p["n_predict"]);x=next(it)
            if x is None:raise OSError("fixture")
            text,n,stop=x
            return dict(content=text,tokens_predicted=n,stop_type=stop,truncated=False,
                generation_settings=dict(temperature=0.,top_k=1,top_p=1.,min_p=0.,n_predict=p["n_predict"]))
        row=q.execute_case(request,CASE,turns,POLICY,4096,1.,tool)
        validate_attempt(q.validate_trace(row,turns,POLICY,4096,invoke),CASE,turns,allow_assisted=True)
        return row,calls,messages
    def test_accept_synthesis_and_actual_history(self):
        row,caps,msg=self.execute([("CALC: 4*7",6,"eos"),("28",2,"eos"),("28",2,"eos")],(QUESTION,"What did you answer?"))
        self.assertEqual(caps,[24,72,96])
        self.assertEqual(msg[1][-1]["content"],"Synthesis result 28")
        self.assertEqual(msg[2][-2]["content"],"28")
        self.assertTrue(row["assisted"])
        self.assertEqual(row["completed_turns"],2)
    def test_rejection_none_and_incomplete_plan_fallback(self):
        for plan,stop,decision in (("CALC: 4*9","eos","rejected"),("NONE","eos","none"),("CALC:","limit","plan_incomplete")):
            row,caps,msg=self.execute([(plan,5,stop),("answer",2,"eos")])
            self.assertFalse(row["assisted"]);self.assertEqual(caps,[24,72])
            self.assertEqual(row["symbolic_trace"][0]["decision"],decision)
            self.assertEqual(msg[1][-1]["content"],QUESTION)
    def test_failure_and_control_marker(self):
        row,_,_=self.execute([("CALC: 4*7",6,"eos"),None])
        self.assertTrue(row["assisted"]);self.assertEqual(row["outcome"],"failed")
        row,_,_=self.execute([("NONE",2,"eos"),("<think>bad",4,"eos")])
        self.assertFalse(row["native_generated"]);self.assertEqual(row["failure"],"native_or_context_failure")
        row,_,_=self.execute([None])
        self.assertEqual(row["symbolic_trace"][0]["decision"],"bridge_or_plan_failure")
    def test_replay_tamper_and_model_only_boundary(self):
        row,_,_=self.execute([("CALC: 4*7",6,"eos"),("28",2,"eos")])
        for key,value in (("computed","29"),("decision","none"),("error","final_failure")):
            bad=copy.deepcopy(row);bad["symbolic_trace"][0][key]=value
            with self.assertRaises(ValueError):q.validate_trace(bad,(QUESTION,),POLICY,4096,invoke)
        clean=q.validate_trace(row,(QUESTION,),POLICY,4096,invoke)
        with self.assertRaises(ValueError):validate_attempt(clean,CASE,(QUESTION,))
        self.assertFalse(q.policy_ok(dict(POLICY,bridge_sha256="wrong"),4096))
    def test_full_review_binding(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);private=root/"rubrics";private.mkdir();policy=root/"policy.json";policy.write_text(json.dumps(POLICY))
            m,_=fixture();m["configurations"]["symbolic"]["policy_sha256"]=hashlib.sha256(policy.read_bytes()).hexdigest()
            plan=next(r["cases"] for r in m["runs"] if r["form"]=="A" and r["route"]=="symbolic")
            rows=[];reviews=[]
            for c in plan:
                raw=json.dumps(dict(variant_id=c["variant_id"],user_turns=[QUESTION],rubric="fixture only")).encode()
                (private/(c["variant_id"]+".json")).write_bytes(raw);c["rubric_sha256"]=hashlib.sha256(raw).hexdigest()
                output=dict(text="28",tokens=2,stop="eos",truncated=False,elapsed_ms=1)
                proposal=dict(output,text="CALC: 4*7",tokens=6)
                row=dict(c,outputs=[output],symbolic_trace=[dict(plan=proposal,decision="accepted",computed="28",final=output,error=None)],
                    outcome="complete",failure=None,elapsed_ms=5,native_generated=True,assisted=True,expected_turns=1,completed_turns=1)
                line=json.dumps(row).encode()+b"\n";rows.append(line)
                reviews.append(dict(variant_id=c["variant_id"],line_sha256=hashlib.sha256(line).hexdigest(),credits=2,peak_ram_bytes=100))
            freeze=v.manifest_digest(m);raw=b"".join(rows);sha=hashlib.sha256(raw).hexdigest()
            (root/"private-transcripts.jsonl").write_bytes(raw)
            (root/"execution.json").write_text(json.dumps(dict(status="UNREVIEWED_NATIVE_OUTPUTS",route="symbolic",form="A",configuration=m["configurations"]["symbolic"],freeze_sha256=freeze,attempts=200,transcript_sha256=sha,independent_rating=None)))
            review=dict(form="A",route="symbolic",freeze_sha256=freeze,transcript_sha256=sha,attestations={k:True for k in v.ATTEST},cases=reviews)
            with patch.object(q,"local_bridge",return_value=invoke):
                result=build_run(m,freeze,"A","symbolic",private,root,sha,review,policy,root/"bridge.jar")
                self.assertEqual(len(result["cases"]),200)
                self.assertTrue(all(x["assisted"] for x in result["cases"]))
            with self.assertRaises(ValueError):build_run(m,freeze,"A","symbolic",private,root,sha,review,policy)
if __name__=="__main__":unittest.main()
