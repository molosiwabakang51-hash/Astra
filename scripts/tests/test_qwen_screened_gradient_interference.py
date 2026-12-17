import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import train_qwen_screened_gradient_interference as q

class GradientInterferenceTests(unittest.TestCase):
    def test_retention_anchors_are_train_only_and_math_default_is_preserved(self):
        math_anchors=q.anchor_examples("math")
        retention_anchors=q.anchor_examples("retention")
        self.assertEqual(len(math_anchors),24)
        self.assertEqual(len(retention_anchors),24)
        self.assertEqual(math_anchors, q.curriculum(True,4))
        self.assertEqual(q.data.digest(q.data.suite(True)),
            q.RETENTION_SCREEN_REFERENCE["target_curriculum_sha256"])
        self.assertEqual(q.retention_train.digest(retention_anchors),
            q.RETENTION_SCREEN_REFERENCE["retention_curriculum_sha256"])
        retention_questions={e.question for e in retention_anchors}
        target_train,target_dev=q.data.suite(True),q.data.suite(False)
        self.assertFalse(retention_questions & {u for c in target_train for u in (c.initial,c.current)})
        self.assertFalse(retention_questions & {u for c in target_dev for u in (c.initial,c.current)})
        self.assertFalse(retention_questions & {c.question for c in q.retention.cases()})
        with self.assertRaises(ValueError):q.anchor_examples("unknown")
        self.assertEqual(q.screening_seed("math"),q.SEED)
        self.assertEqual(q.screening_seed("retention"),830127)
        with self.assertRaises(ValueError):q.screening_seed("unknown")

    def test_projection_is_limited_to_pre_screened_conflicts(self):
        self.assertTrue(q.should_project("projection",-.05))
        self.assertTrue(q.should_project("projection",-.2))
        self.assertFalse(q.should_project("projection",-.049))
        self.assertFalse(q.should_project("rehearsal",-.2))
        self.assertFalse(q.should_project("ratio_capped",-.2))
        with self.assertRaises(ValueError):q.should_project("projection",float("nan"))

    def test_retention_screen_reproduction_allows_only_small_stable_drift(self):
        reference=q.load_retention_screen_reference()
        matrix=[row[:] for row in reference["matrix"]]
        exact=q.compare_retention_screen(matrix,reference)
        self.assertTrue(exact["pass_gate"])
        self.assertEqual(exact["max_abs_deviation"],0.)
        self.assertEqual(exact["reference_conflict_graph_sha256"],
            "3f5eec47a5099400bbac82dda1d78bfb0617e09900842db5af83c5b51caef77f")
        matrix[0][1]+=1e-5
        tolerated=q.compare_retention_screen(matrix,reference)
        self.assertTrue(tolerated["pass_gate"])
        self.assertGreater(tolerated["max_abs_deviation"],0.)
        matrix[0][1]+=1e-4
        self.assertFalse(q.compare_retention_screen(matrix,reference)["pass_gate"])
        matrix=[row[:] for row in reference["matrix"]]
        matrix[0][2]=-.06
        self.assertFalse(q.compare_retention_screen(matrix,reference)["pass_gate"])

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
    def test_screening_matching_exhaustive_three_by_three_oracle(self):
        # Exhaust all 512 bipartite conflict graphs. The selected pairing must
        # remain a permutation and the conflict count must equal an independent
        # maximum-cardinality oracle, including augmenting-path reassignment.
        def oracle(edges, row=0, used=frozenset()):
            if row == 3:
                return 0
            best = oracle(edges, row + 1, used)
            for col in edges[row]:
                if col not in used:
                    best = max(best, 1 + oracle(edges, row + 1, used | {col}))
            return best
        for mask in range(1 << 9):
            edges = [tuple(j for j in range(3) if mask & (1 << (i * 3 + j)))
                     for i in range(3)]
            matrix = [[-0.1 if j in edges[i] else 0.0 for j in range(3)]
                      for i in range(3)]
            pairs, count = q.select_pairs(matrix)
            self.assertEqual(sorted(pairs), [0, 1, 2], msg=f"non-permutation mask={mask}")
            self.assertEqual(count, oracle(edges), msg=f"non-maximum matching mask={mask}")
            self.assertEqual(q.select_pairs(matrix), (pairs, count))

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
    def test_ratio_capped_exposure_requires_actual_scaling_and_distinct_weights(self):
        training={"rehearsal":{"final_sha256":"a"},"ratio_capped":{"final_sha256":"b",
            "metrics":[{"balanced":True}]*q.MIN_BALANCED_EXPOSURE}}
        self.assertTrue(q.balance_exposure_gate(training,.01)["pass_gate"])
        self.assertFalse(q.balance_exposure_gate(training,0.)["pass_gate"])
        training["ratio_capped"]["metrics"]=[{"balanced":False}]*24
        self.assertFalse(q.balance_exposure_gate(training,.01)["pass_gate"])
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
    def test_target_norm_cap_is_bounded_and_leaves_small_gradients_unchanged(self):
        try:import torch
        except ImportError:self.skipTest("torch unavailable in lightweight CI")
        target=[torch.tensor([10.,0.])]
        anchor=[torch.tensor([1.,0.])]
        combined,metrics=q.combine(target,anchor,False,4.)
        torch.testing.assert_close(combined[0],torch.tensor([2.5,0.]))
        self.assertEqual(metrics["target_anchor_norm_ratio"],10.)
        self.assertAlmostEqual(metrics["target_scale"],.4)
        self.assertAlmostEqual(metrics["scaled_target_norm_sq"],16.)
        _,unchanged=q.combine([torch.tensor([2.,0.])],anchor,False,4.)
        self.assertEqual(unchanged["target_scale"],1.)
        _,zero_anchor=q.combine(target,[torch.zeros(2)],False,4.)
        self.assertIsNone(zero_anchor["target_anchor_norm_ratio"])
        self.assertEqual(zero_anchor["target_scale"],1.)
        with self.assertRaises(ValueError):q.combine(target,anchor,False,0.)
        with self.assertRaises(ValueError):q.combine(target,anchor,False,True)
        with self.assertRaises(ValueError):q.combine(target,anchor,True,4.)
if __name__=="__main__":unittest.main()
