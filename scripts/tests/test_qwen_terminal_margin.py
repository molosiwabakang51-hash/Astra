import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_terminal_margin as q
class TerminalCurriculumTests(unittest.TestCase):
    def test_oracle_and_disjoint_curriculum(self):
        r=q.training()
        self.assertEqual(len(r),48);self.assertEqual(len({e.ident for e in r}),48)
        self.assertEqual(sum(e.answer=="UNKNOWN" for e in r),4)
        self.assertTrue(all(e.turns[-1][0]=="user" and len(e.turns) in (1,3,5) for e in r))
        self.assertEqual(q.digest(r),q.digest(q.training()))
    def test_margin_gradient_and_wrong_boundary(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        z=torch.tensor([0.,2.,1.],requires_grad=True)
        loss,margin=q.terminal_margin(z,0)
        self.assertEqual(margin.item(),-2.)
        loss.backward();self.assertLess(z.grad[0].item(),0);self.assertGreater(z.grad[1].item(),0)
        self.assertEqual(z.grad[2].item(),0.)
        with self.assertRaises(ValueError):q.terminal_margin(z,3)
    def test_matched_forward_and_extra_terminal_gradient(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        class Model:
            def __init__(self):self.z=torch.zeros(1,4,5,requires_grad=True);self.calls=0
            def __call__(self,**kwargs):
                self.calls+=1
                return type("Out",(),{"logits":self.z})()
        grads=[]
        for arm in (False,True):
            m=Model()
            l,ce,aux,margin=q.objective(m,[3,1,2,0],[3],[0,1,1],0,arm)
            l.backward();grads.append(m.z.grad.clone());self.assertEqual(m.calls,1)
            self.assertAlmostEqual(l.item(),ce+(q.WEIGHT*aux if arm else 0.),places=6)
        self.assertTrue(torch.equal(grads[0][:,:2],grads[1][:,:2]))
        self.assertLess(grads[1][0,2,0],grads[0][0,2,0])
        with self.assertRaises(ValueError):q.objective(Model(),[3,1,2,4],[3],[0,1,1],0,True)
if __name__=="__main__":unittest.main()
