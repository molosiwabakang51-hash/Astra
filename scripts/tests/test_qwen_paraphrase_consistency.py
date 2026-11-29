import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_paraphrase_consistency as q
class ConsistencyTests(unittest.TestCase):
    def setUp(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        self.t=torch
    def test_js_invariants_and_gradients(self):
        t=self.t
        a=t.tensor([[[2.,-1.,0.]], [[-1.,2.,0.]]],requires_grad=True)
        val=q.divergence(a)
        self.assertGreater(val.item(),0);self.assertLessEqual(val.item(),.693148)
        self.assertAlmostEqual(val.item(),q.divergence(a.flip(0)).item(),places=6)
        self.assertAlmostEqual(q.divergence(a[0:1].repeat(2,1,1)).item(),0,places=6)
        val.backward();self.assertTrue(t.isfinite(a.grad).all());self.assertTrue((a.grad.abs().sum((1,2))>0).all())
        with self.assertRaises(ValueError):q.divergence(t.zeros(1,2,3))
        with self.assertRaises(ValueError):q.divergence(t.full((2,1,2),float("nan")))
    def test_answer_alignment_and_padding(self):
        t=self.t;calls=[]
        class M:
            def __call__(self,**kw):
                calls.append(kw)
                z=t.randn(2,kw["logits_to_keep"],9,requires_grad=True)
                return type("Out",(),{"logits":z})()
        pair=(([1,2],[3,4,5],[0,1,1]),([9],[3,4,5],[0,1,1]))
        val=q.answer_divergence(M(),pair,0);val.backward()
        self.assertEqual(calls[0]["input_ids"].tolist(),[[1,2,3,4,5],[0,9,3,4,5]])
        self.assertEqual(calls[0]["position_ids"].tolist(),[[0,1,2,3,4],[0,0,1,2,3]])
        self.assertEqual(calls[0]["logits_to_keep"],4)
        with self.assertRaises(ValueError):q.answer_divergence(M(),(pair[0],([9],[3,6,5],[0,1,1])),0)
    def test_matched_sft_and_auxiliary_gradient(self):
        from unittest.mock import patch
        t=self.t
        class M:
            def __init__(self):self.w=t.tensor(2.,requires_grad=True)
        e=(([1,2],[1],[1]),([3,2],[3],[1]))
        for flag in (False,True):
            m=M()
            with patch.object(q,"assistant_loss",side_effect=lambda model,*a:model.w.square()) as sft,patch.object(q,"answer_divergence",side_effect=lambda model,*a:model.w) as aux:
                loss,js=q.train_pair(m,e,None,0,flag)
                self.assertEqual(sft.call_count,2)
                self.assertEqual(aux.call_count,int(flag))
                self.assertEqual(loss,4.);self.assertEqual(js,2. if flag else 0.)
                self.assertAlmostEqual(m.w.grad.item(),4.1 if flag else 4.,places=5)
if __name__=="__main__":unittest.main()
