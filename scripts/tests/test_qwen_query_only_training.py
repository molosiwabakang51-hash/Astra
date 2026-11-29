import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_query_only_training as q
class QueryTrainingTests(unittest.TestCase):
    def setUp(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        self.t=torch
        self.source={f"base_model.model.model.layers.{l}.self_attn.{p}.lora_{h}.weight":torch.full((8,2048) if h=="A" else (2048 if p=="q_proj" else 1024,8),.01)
            for l in range(24,28) for p in ("q_proj","v_proj") for h in ("A","B")}
    def model(self):
        class M:
            def named_parameters(self):return iter(self.params)
        m=M();m.params=[(k.replace(".weight",".candidate.weight"),self.t.nn.Parameter(v.clone())) for k,v in self.source.items()]
        m.params.append(("base.weight",self.t.nn.Parameter(self.t.ones(1))))
        return m
    def test_select_and_update(self):
        m=self.model();selected=q.select(m,"candidate",self.source,True)
        self.assertEqual(len(selected),8);self.assertEqual(sum(p.numel() for _,p in selected),131072)
        opt=self.t.optim.SGD([p for _,p in selected],lr=.01)
        sum(p.sum() for _,p in selected).backward();opt.step()
        current={n.replace(".candidate.weight",".weight"):p for n,p in m.params if n.endswith(".candidate.weight")}
        self.assertTrue(q.preserve(self.source,current))
        self.assertTrue(all(p.grad is None for _,p in m.params if not p.requires_grad))
        self.assertTrue(any(not self.t.equal(current[k],v) for k,v in self.source.items() if ".q_proj." in k))
    def test_control_and_invalid_source(self):
        m=self.model();self.assertEqual(len(q.select(m,"candidate",self.source,False)),16)
        m=self.model();m.params[0][1].data.add_(1)
        with self.assertRaises(ValueError):q.select(m,"candidate",self.source,True)
    def test_detect_value_mutation(self):
        current={k:v.clone() for k,v in self.source.items()}
        k=next(k for k in current if ".v_proj." in k);current[k][0,0]+=1
        with self.assertRaises(RuntimeError):q.preserve(self.source,current)
        current.pop(k)
        with self.assertRaises(ValueError):q.preserve(self.source,current)
if __name__=="__main__":unittest.main()
