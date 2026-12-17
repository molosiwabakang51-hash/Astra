import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"quality"))
import train_qwen_signed_label_margin as q
class SignedLabelTests(unittest.TestCase):
    def test_compare_separates_free_and_forced_scores(self):
        a=dict(id="x",group="logic_NO",expected="NO",prompt_sha256="p",correct=False,complete=True,label_best="UNKNOWN")
        b=dict(a,label_best="NO")
        result=q.compare([a],[b])["logic_NO"]
        self.assertEqual((result["gains"],result["label_gains"]),(0,1))
        with self.assertRaises(ValueError):q.compare([a],[dict(b,prompt_sha256="other")])
    def test_schedule_and_label_contract(self):
        self.assertEqual(q.LABELS,("YES","NO","UNKNOWN"))
        self.assertEqual(q.STEPS,48)
    def test_actual_gradient(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable in lightweight CI")
        x=torch.tensor([[1.,2.,3.,4.],[5.,4.,3.,2.]],requires_grad=True)
        y=torch.tensor([1,3])
        a,full,restricted=q.objective(x,y,1,(0,2,3),0.)
        g0=torch.autograd.grad(a,x,retain_graph=True)[0]
        b,_,_=q.objective(x,y,1,(0,2,3),1.)
        g1=torch.autograd.grad(b,x)[0]
        self.assertTrue(torch.equal(g0[0],g1[0]))
        self.assertAlmostEqual(float(g0[1,1]),float(g1[1,1]),places=6)
        self.assertLess(float(g1[1,3]),float(g0[1,3]))
        self.assertGreater(float(restricted),0.)
        self.assertAlmostEqual(float(a),float(full),places=6)
        with self.assertRaises(ValueError):q.objective(x,y,1,(0,0,3),1.)
if __name__=="__main__":unittest.main()
