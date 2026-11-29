import pathlib,sys,unittest
from collections import Counter
from dataclasses import replace
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_counterexample_distillation as q
class CertificateTests(unittest.TestCase):
    def test_balanced_disjoint_structures(self):
        a,b=q.suite(True),q.suite(False)
        self.assertEqual(Counter(t.label for t in a),dict(YES=8,NO=8,UNKNOWN=8))
        self.assertEqual(Counter(t.label for t in b),dict(YES=5,NO=5,UNKNOWN=6))
        self.assertTrue(all(len(t.symbols)==4 and max(map(len,t.clauses))==2 for t in a))
        self.assertTrue(all(len(t.symbols)==5 and max(map(len,t.clauses))==3 for t in b))
        self.assertFalse({p.turns for t in a for p in t.probes()}&{p.turns for t in b for p in t.probes()})
        self.assertEqual(q.digest(a),q.digest(q.suite(True)))
    def test_independent_oracles_and_teacher_traces(self):
        for t in (*q.suite(True),*q.suite(False)):
            self.assertTrue(q.validate_task(t))
            self.assertEqual(t.counts,q.independent_counts(len(t.symbols),t.clauses,t.query))
            text="Reason: "+q.rationale(t,True)+"\nAnswer: "+t.label
            self.assertTrue(q.valid_certificate(text,t),text)
            self.assertFalse(q.valid_certificate(q.rationale(t,False),t))
            self.assertFalse(q.valid_certificate(text.replace("True branch: ","True branch: 999",1),t))
            with self.assertRaises(ValueError):q.validate_task(replace(t,label="WRONG"))
    def test_undertermination_and_unsatisfiable(self):
        cs=((1,2),(-1,2))
        y,n=q.groups(2,cs,1)
        self.assertEqual(q.answer(y,n),"UNKNOWN")
        self.assertEqual(q.independent_counts(2,cs,1),(1,1))
        y,n=q.groups(2,cs,2)
        self.assertEqual(q.answer(y,n),"YES")
        with self.assertRaises(ValueError):q.groups(2,((1,),(-1,)),2)
        with self.assertRaises(ValueError):q.groups(2,((1,-1),),2)
    def test_invalid_witness(self):
        t=next(x for x in q.suite(True) if x.label=="UNKNOWN")
        text=q.rationale(t,True)
        old=",".join(f"{s}={v}" for s,v in zip(t.symbols,t.witnesses[0]))
        wrong=",".join(f"{s}={v}" for s,v in zip(t.symbols,t.witnesses[1]))
        self.assertFalse(q.valid_certificate(text.replace(old,wrong,1),t))
        self.assertFalse(q.valid_certificate(text+"\n"+text,t))
    def test_matched_inputs_and_answer_masks(self):
        class Tok:
            eos_token_id=1000
            def apply_chat_template(self,messages,**kw):return [1,2,3]
            def encode(self,s,**kw):return list(map(ord,s))
            def __call__(self,s,**kw):return {"input_ids":self.encode(s),"offset_mapping":[(i,i+1) for i in range(len(s))]}
        pairs=q.schedule(q.suite(True))
        self.assertEqual(len(pairs),48)
        for t,f in pairs:
            a,b=q.encode_task(Tok(),t,f,False),q.encode_task(Tok(),t,f,True)
            self.assertEqual(a[1],b[1])
            for ids,pre,mask in (a,b):
                self.assertEqual(sum(mask),len(t.label)+1)
                self.assertEqual(ids[-len(t.label)-1:-1],list(map(ord,t.label)))
if __name__=="__main__":unittest.main()
