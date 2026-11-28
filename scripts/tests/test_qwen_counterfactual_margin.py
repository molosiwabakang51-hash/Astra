import pathlib
import sys
import unittest
from itertools import product
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_counterfactual_margin as q

class CounterfactualTests(unittest.TestCase):
    def test_independent_oracles(self):
        for p in (*q.suite(True),*q.suite(False)):
            o=p.oracle
            self.assertNotEqual(*p.answers)
            if p.domain=="induction":
                tables,obs=o
                expected=tuple("YES" if next(t[-1] for t in tables if t[0]==v) else "NO" for v in obs)
            elif p.domain=="abduction":
                names,patterns,obs=o
                vals=[{name for name,pat in zip(names,patterns) if not any(pat[j]!=v for j,v in item)} for item in obs]
                expected=tuple(next(iter(v)) if len(v)==1 else "UNKNOWN" for v in vals)
            elif p.domain=="deduction":
                parity,fixed,obs,training=o
                expected=tuple("YES" if (v+parity+(0 if training else fixed))%2 else "NO" for v in obs)
            else:
                initial,events,target=o
                vals=[next(v for k,v in reversed(initial+ev) if k==target) for ev in events]
                expected=tuple(v if v is not None else "UNKNOWN" for v in vals)
            self.assertEqual(p.answers,expected,p.ident)
    def test_splits(self):
        a,b=q.suite(True),q.suite(False)
        self.assertEqual((len(a),len(b)),(24,16))
        self.assertEqual(q.digest(a),q.digest(q.suite(True)))
        aa={p.turns for t in a for p in t.probes()};bb={p.turns for t in b for p in t.probes()}
        self.assertEqual((len(aa),len(bb)),(48,32));self.assertFalse(aa&bb)
    def test_suffix_and_foils(self):
        class Tokenizer:
            eos_token_id=1000
            def apply_chat_template(self,messages,**kw):return [1,2,3]
            def encode(self,s,**kw):return list(map(ord,s))
            def __call__(self,s,**kw):return {"input_ids":self.encode(s),"offset_mapping":[(i,i+1) for i in range(len(s))]}
        for p in q.suite(True):
            a=q.encode_task(Tokenizer(),p,0);b=q.encode_task(Tokenizer(),p,1)
            self.assertEqual(a[3],b[4]);self.assertEqual(a[4],b[3])
            self.assertEqual(a[2][-1],1)
            self.assertEqual(sum(a[3][1]),len(p.answers[0])+1)
    def test_actual_tensor_loss(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        scores=torch.tensor([-2.,-1.],requires_grad=True)
        loss=q.contrastive_loss(scores);loss.backward()
        self.assertLess(scores.grad[0],0);self.assertGreater(scores.grad[1],0)
        self.assertLess(q.contrastive_loss(torch.tensor([-1.,-2.])),loss)
        for bad in (torch.tensor([float("nan"),0.]),torch.tensor([1.])):
            with self.assertRaises(ValueError):q.contrastive_loss(bad)
    def test_padded_answer_scores(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        from types import SimpleNamespace
        class Model:
            def __call__(self,input_ids,attention_mask,use_cache,logits_to_keep):
                self.ids=input_ids;self.mask=attention_mask
                logits=torch.zeros(2,logits_to_keep,8,requires_grad=True)
                self.logits=logits
                return SimpleNamespace(logits=logits)
        m=Model()
        scores=q.answer_scores(m,[1,2],(([3,4,5],[0,1,1]),([6,5],[1,1])),0)
        self.assertEqual(m.ids.tolist(),[[1,2,3,4,5],[0,1,2,6,5]])
        self.assertEqual(m.mask.tolist(),[[1]*5,[0,1,1,1,1]])
        self.assertTrue(torch.allclose(scores,torch.full((2,),-torch.log(torch.tensor(8.)).item())))
        q.contrastive_loss(scores).backward()
        self.assertEqual(m.logits.grad[0,0].abs().sum().item(),0.)
        self.assertEqual(m.logits.grad[1,0].abs().sum().item(),0.)
        self.assertLess(m.logits.grad[0,1,4].item(),0.)
        self.assertGreater(m.logits.grad[1,1,6].item(),0.)
if __name__=="__main__":unittest.main()
