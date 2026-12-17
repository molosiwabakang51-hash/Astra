import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import train_qwen_screened_gradient_interference as q

class GradientInterferenceTests(unittest.TestCase):
    def test_fresh_dialogue_denominator_and_oracles(self):
        rows=q.fresh_dialogues()
        self.assertEqual(len(rows),8)
        self.assertEqual(sum(len(r.users) for r in rows),32)
        self.assertEqual(sum(a=="UNKNOWN" for r in rows for a in r.expected),8)
        self.assertEqual(sum(a=="TIE" for r in rows for a in r.expected),4)
        self.assertEqual(len({r.users for r in rows}),8)
    def test_live_failures_retained_in_denominator(self):
        rows=[dict(ident=str(i),turns=[dict(attempted=j==0,complete=False,correct=False,expected="UNKNOWN",tokens=0,elapsed_ms=0) for j in range(4)]) for i in range(8)]
        s=q.dialogue_summary(rows)
        self.assertEqual((s["planned"],s["attempted"],s["correct"],s["whole_dialogues"]),(32,8,0,0))
        self.assertEqual(q.dialogue_pair(rows,rows)["neither"],32)
        with self.assertRaises(ValueError):q.dialogue_summary(rows[:-1])
    def test_screening_maximum_matching_and_determinism(self):
        matrix=[[-.5,-.2,0.],[-.4,0.,0.],[0.,0.,.5]]
        pairs,count=q.select_pairs(matrix)
        self.assertEqual((pairs,count),([1,0,2],2))
        self.assertEqual(q.select_pairs(matrix),(pairs,count))
        self.assertEqual(q.select_pairs([[.1,0.],[0.,.2]]),([0,1],0))
        self.assertEqual(q.select_pairs([[-.049]]),([0],0))
        with self.assertRaises(ValueError):q.select_pairs([[float("nan")]])
        with self.assertRaises(ValueError):q.select_pairs([[0.,0.]])
    def test_exposure_requires_realised_conflict_and_distinct_weights(self):
        training={"rehearsal":{"final_sha256":"a"},"projection":{"final_sha256":"b",
            "metrics":[{"projected":True,"cosine":-.1}]*4}}
        self.assertTrue(q.exposure_gate(training,.01)["pass_gate"])
        self.assertFalse(q.exposure_gate(training,0.)["pass_gate"])
        training["projection"]["final_sha256"]="a"
        self.assertFalse(q.exposure_gate(training,.01)["pass_gate"])
        training["projection"]["final_sha256"]="b"
        training["projection"]["metrics"]=[{"projected":True,"cosine":-.001}]*4
        self.assertFalse(q.exposure_gate(training,.01)["pass_gate"])
    def test_actual_gradient_projection(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable in lightweight CI")
        t=[torch.tensor([-2.,3.]),torch.tensor([1.])]
        a=[torch.tensor([1.,0.]),torch.tensor([0.])]
        control,m=q.combine(t,a,False)
        projected,n=q.combine(t,a,True)
        torch.testing.assert_close(control[0],torch.tensor([-.5,1.5]))
        torch.testing.assert_close(projected[0],torch.tensor([.5,1.5]))
        self.assertTrue(m["conflict"]);self.assertFalse(m["projected"])
        self.assertTrue(n["projected"]);self.assertAlmostEqual(n["adjusted_dot"],0.)
        self.assertAlmostEqual(n["coefficient"],-2.)
        for anchor in ([torch.tensor([-1.,0.]),torch.tensor([0.])],[torch.zeros(2),torch.zeros(1)]):
            x,_=q.combine(t,anchor,False);y,z=q.combine(t,anchor,True)
            self.assertFalse(z["projected"])
            for u,v in zip(x,y):torch.testing.assert_close(u,v,rtol=0.,atol=0.)
        with self.assertRaises(ValueError):q.combine([torch.tensor([float("nan")])],[torch.ones(1)],True)
if __name__=="__main__":unittest.main()
