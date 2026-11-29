import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_projection_ablation as q
class ProjectionTests(unittest.TestCase):
    def setUp(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        self.t=torch
        self.a={f"base_model.model.model.layers.{l}.self_attn.{p}.lora_{h}.weight":torch.ones((8,2048) if h=="A" else (2048 if p=="q_proj" else 1024,8)) for l in range(24,28) for p in q.PROJECTIONS for h in ("A","B")}
        self.b={k:v*2 for k,v in self.a.items()}
    def test_both_projection_swaps(self):
        for p in q.PROJECTIONS:
            c=q.swap(self.a,self.b,p)
            self.assertEqual(q.verify(self.a,self.b,c,p)["changed_factors"],8)
            for k,v in c.items():
                self.t.testing.assert_close(v,self.b[k] if f".{p}." in k else self.a[k],rtol=0.,atol=0.)
            c[next(iter(c))][0,0]+=1
            with self.assertRaises(RuntimeError):q.verify(self.a,self.b,c,p)
            self.assertTrue(all(self.t.all(v==1) for v in self.a.values()))
            self.assertTrue(all(self.t.all(v==2) for v in self.b.values()))
    def test_invalid_and_degenerate(self):
        with self.assertRaises(ValueError):q.swap(self.a,self.b,"k_proj")
        b=dict(self.b);b.pop(next(iter(b)))
        with self.assertRaises(ValueError):q.swap(self.a,b,"q_proj")
        with self.assertRaises(RuntimeError):q.verify(self.a,self.a,self.a,"q_proj")
    def test_effective_delta_not_cross_factor_mix(self):
        c=q.swap(self.a,self.b,"q_proj")
        for p in q.PROJECTIONS:
            key=f"base_model.model.model.layers.24.self_attn.{p}.lora_"
            selected=self.b if p=="q_proj" else self.a
            # Small dense slice verifies both factors come from the same source.
            x=c[key+"B.weight"][:4]@c[key+"A.weight"][:,:4]
            y=selected[key+"B.weight"][:4]@selected[key+"A.weight"][:,:4]
            self.t.testing.assert_close(x,y,rtol=0.,atol=0.)
if __name__=="__main__":unittest.main()
