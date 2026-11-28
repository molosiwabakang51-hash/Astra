import pathlib
import sys
import unittest
from fractions import Fraction
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_bidirectional_reasoning as q

class BidirectionalTests(unittest.TestCase):
    def test_independent_affine_oracle(self):
        for row in (*q.suite(True),*q.suite(False)):
            a,b=1,0
            for sign,n in row.operations:
                if sign=="+":b+=n
                elif sign=="-":b-=n
                else:a*=n;b*=n
            self.assertEqual(a*row.initial+b,row.final)
            self.assertEqual(Fraction(row.final-b,a),row.initial)
            x=row.initial
            for op in row.operations:
                x=q.step(x,op)
                self.assertGreaterEqual(x,0)
            self.assertEqual(x,row.final)
            for op in reversed(row.operations):x=q.reverse_step(x,op)
            self.assertEqual(x,row.initial)
    def test_reverse_operation_rejection(self):
        self.assertEqual(q.reverse_step(12,("*",3)),4)
        self.assertEqual(q.reverse_step(12,("-",3)),15)
        self.assertEqual(q.reverse_step(12,("+",3)),9)
        for op in (("*",5),("*",0),("/",2),("+",True)):
            with self.assertRaises(ValueError):q.reverse_step(12,op)
    def test_split_and_schedule(self):
        a,b=q.suite(True),q.suite(False)
        self.assertEqual((len(a),len(b)),(24,16))
        self.assertEqual(q.digest(a),q.digest(q.suite(True)))
        self.assertFalse({p.turns for t in a for p in t.probes()}&{p.turns for t in b for p in t.probes()})
        self.assertLess(max(len(t.operations) for t in a),min(len(t.operations) for t in b))
        u,v=q.schedule(a,False),q.schedule(a,True)
        self.assertEqual([t for t,f in u],[t for t,f in v])
        self.assertEqual([f for t,f in u],[0]*48)
        self.assertEqual([f for t,f in v],[0,1]*24)
    def test_direction_specific_answer_masks(self):
        class Tok:
            eos_token_id=1000
            def apply_chat_template(self,messages,**kw):return [1,2,3]
            def encode(self,s,**kw):return list(map(ord,s))
            def __call__(self,s,**kw):return {"input_ids":self.encode(s),"offset_mapping":[(i,i+1) for i in range(len(s))]}
        for t in q.suite(True):
            for f,p in enumerate(t.probes()):
                ids,pre,mask=q.encode_task(Tok(),t,f)
                self.assertEqual(ids[:len(pre)],pre)
                self.assertEqual(sum(mask),len(p.answer)+1)
                self.assertEqual(ids[-1],1000)
                self.assertEqual(ids[-len(p.answer)-1:-1],list(map(ord,p.answer)))
    def test_summary_separates_forward_and_inverse(self):
        probes=tuple(p for t in q.suite(False) for p in t.probes())
        rows=[dict(ident=p.ident,form=p.form,domain=p.domain,expected=p.answer,complete=True,correct=p.form==0) for p in probes]
        s=q.summarize(rows,probes)
        self.assertEqual((s["forward"]["correct"],s["inverse"]["correct"],s["all"]["both_correct"]),(16,0,0))
        with self.assertRaises(ValueError):q.summarize(rows[:-1],probes)
if __name__=="__main__":unittest.main()
