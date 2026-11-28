import pathlib
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_continued_delta as q

class DeltaTests(unittest.TestCase):
    def test_exact_effective_interpolation(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable")
        a={"x.lora_A.weight":torch.tensor([[1.,2.]]),"x.lora_B.weight":torch.tensor([[2.],[3.]])}
        b={"x.lora_A.weight":torch.tensor([[4.,5.]]),"x.lora_B.weight":torch.tensor([[6.],[7.]])}
        c=q.interpolate(a,b)
        self.assertTrue(q.verify_interpolation(a,b,c)["factors_exact"])
        want=.75*(a["x.lora_B.weight"]@a["x.lora_A.weight"])+.25*(b["x.lora_B.weight"]@b["x.lora_A.weight"])
        torch.testing.assert_close(c["x.lora_B.weight"]@c["x.lora_A.weight"],want)
        c["x.lora_B.weight"][0,0]+=1
        with self.assertRaises(ValueError):q.verify_interpolation(a,b,c)
    def test_semantic_contract(self):
        a=[dict(ident=str(i//2),form=i%2,domain="deduction",expected="YES",prompt_sha256=str(i),
                complete=True,correct=i<16) for i in range(32)]
        b=[dict(r) for r in a];b[16]["correct"]=b[17]["correct"]=True
        self.assertEqual(q.semantic_compare(a,b)["net_robust_gain"],1)
        b[0]["correct"]=False
        self.assertEqual(q.semantic_compare(a,b)["prompt_losses"],1)
        b[1]["expected"]="NO"
        with self.assertRaises(ValueError):q.semantic_compare(a,b)
    def test_gate_never_approves_production(self):
        from unittest.mock import patch
        a=[dict(ident=str(i//2),form=i%2,domain="deduction",expected="YES",prompt_sha256=str(i),
                complete=True,correct=i<16) for i in range(32)]
        b=[dict(r) for r in a];b[16]["correct"]=b[17]["correct"]=True
        src=dict(reasoning=[],knowledge=[],semantic=a);dst=dict(reasoning=[],knowledge=[],semantic=b)
        with patch.object(q,"evaluate_gate",return_value={"failed_conditions":[]}):
            self.assertTrue(q.gate(src,dst,True)["development_pass"])
            self.assertFalse(q.gate(src,dst,True)["production_approved"])
            self.assertFalse(q.gate(src,dst,False)["development_pass"])
            b[0]["correct"]=False
            self.assertFalse(q.gate(src,dst,True)["development_pass"])
if __name__=="__main__":unittest.main()
