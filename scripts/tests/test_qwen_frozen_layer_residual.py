import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_frozen_layer_residual as q
class ResidualTests(unittest.TestCase):
    def setUp(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        self.t=torch
    def state(self,layers):
        t=self.t
        return {f"base_model.model.model.layers.{l}.self_attn.{p}.lora_{h}.weight":t.full((8,2048) if h=="A" else (2048 if p=="q_proj" else 1024,8),0. if l in q.NEW and h=="B" else .01) for l in layers for p in ("q_proj","v_proj") for h in ("A","B")}
    def test_zero_residual_and_exact_source(self):
        s=self.state(q.OLD);e=self.state(q.NEW+q.OLD)
        v=q.initialize(s,e)
        self.assertTrue(q.verify_preserved(s,v))
        for k in v:
            if k not in s and ".lora_B." in k:self.assertEqual(self.t.count_nonzero(v[k]).item(),0)
        k=next(iter(s));v[k][0,0]+=1
        with self.assertRaises(RuntimeError):q.verify_preserved(s,v)
        self.assertNotEqual(v[k][0,0].item(),s[k][0,0].item())
    def test_reject_bad_initialization(self):
        s=self.state(q.OLD);e=self.state(q.NEW+q.OLD)
        k=next(k for k in e if k not in s and ".lora_B." in k)
        e[k][0,0]=1.
        with self.assertRaises(ValueError):q.initialize(s,e)
        e[k][0,0]=0.;e.pop(k)
        with self.assertRaises(ValueError):q.initialize(s,e)
    def test_optimizer_isolation(self):
        t=self.t;s=self.state(q.OLD);v=q.initialize(s,self.state(q.NEW+q.OLD))
        class Fake:
            def named_parameters(self):return iter(self.params)
        m=Fake();m.params=[(k.replace(".weight",".candidate.weight"),t.nn.Parameter(a.clone())) for k,a in v.items()]
        m.params.append(("base.weight",t.nn.Parameter(t.ones(1))))
        selected=q.select_trainable(m,"candidate",s,True)
        self.assertEqual(sum(p.numel() for _,p in selected),229376)
        opt=t.optim.SGD([p for _,p in selected],lr=.01)
        sum(p.sum() for _,p in selected).backward();opt.step()
        current={n.replace(".candidate.weight",".weight"):p for n,p in m.params if n.endswith(".candidate.weight")}
        self.assertTrue(q.verify_preserved(s,current))
        self.assertTrue(all(p.grad is None for n,p in m.params if not p.requires_grad))
        self.assertTrue(any(not t.equal(current[k],v[k]) for k in current if k not in s))
if __name__=="__main__":unittest.main()
