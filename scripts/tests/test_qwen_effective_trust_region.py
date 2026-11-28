import pathlib
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_effective_trust_region as q

class TrustRegionTests(unittest.TestCase):
    def setUp(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        self.t=torch
    def fixture(self):
        t=self.t
        return {"p.lora_A.weight":t.tensor([[1.,2.,3.],[4.,5.,6.]]),
                "p.lora_B.weight":t.tensor([[1.,-2.],[2.,1.],[3.,4.]])}
    def test_gram_matches_dense(self):
        t=self.t
        g=t.Generator().manual_seed(243)
        for _ in range(30):
            a=t.randn(3,9,generator=g);b=t.randn(7,3,generator=g)
            c=a+t.randn(a.shape,generator=g)*.1;d=b+t.randn(b.shape,generator=g)*.1
            want=((d.double()@c.double()-b.double()@a.double()).norm()/(b.double()@a.double()).norm()).item()
            self.assertAlmostEqual(q.relative_drift(a,b,c,d),want,places=10)
            # Factor rescaling changes factors but not the effective update.
            self.assertAlmostEqual(q.relative_drift(a,b,a*2,b/2),0.,places=7)
    def test_retraction_and_identity(self):
        s=self.fixture()
        p={k:self.t.nn.Parameter(v.clone()) for k,v in s.items()}
        snap={k:v.clone() for k,v in s.items()}
        self.assertEqual(q.retract(s,p)["retracted_projections"],0)
        with self.t.no_grad():p["p.lora_B.weight"].mul_(2.)
        report=q.retract(s,p,.08)
        self.assertEqual(report["retracted_projections"],1)
        self.assertLessEqual(report["maximum_after"],.08)
        self.assertGreater(report["maximum_before"],.9)
        self.assertTrue(all(self.t.equal(s[k],snap[k]) for k in s))
        self.assertTrue(all(x.requires_grad for x in p.values()))
    def test_parameter_mapping_and_reject(self):
        s=self.fixture()
        names=[(k.replace(".weight",".candidate.weight"),self.t.nn.Parameter(v.clone())) for k,v in s.items()]
        self.assertEqual(set(q.adapter_params(names,"candidate",s)),set(s))
        with self.assertRaises(ValueError):q.adapter_params(names,"wrong",s)
        with self.assertRaises(ValueError):q.retract(s,dict(names))
        a,b=s.values()
        with self.assertRaises(ValueError):q.relative_drift(a,b*0,a,b)
        with self.assertRaises(ValueError):q.relative_drift(a,b,a.double(),b)
    def test_multiple_independent_projections(self):
        s=self.fixture();s.update({k.replace("p.","z."):v.clone() for k,v in s.items()})
        p={k:self.t.nn.Parameter(v.clone()) for k,v in s.items()}
        with self.t.no_grad():p["p.lora_B.weight"].mul_(3)
        report=q.retract(s,p)
        self.assertEqual(report["retracted_projections"],1)
        self.assertEqual(report["fractions"]["z.lora_A.weight"],1.)
        self.assertTrue(self.t.equal(p["z.lora_A.weight"],s["z.lora_A.weight"]))
if __name__=="__main__":unittest.main()
