import pathlib,sys,unittest
from dataclasses import replace
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_history_lure_contrastive as q
import train_qwen_history_lure_contrastive as train
from qwen_live_context import oracle

class HistoryLureTests(unittest.TestCase):
    def test_disjoint_oracles_and_matched_histories(self):
        a,b=q.suite(True),q.suite(False)
        self.assertTrue(q.verify_splits(a,b))
        self.assertEqual(q.digest(a),q.digest(q.suite(True)))
        for split in (a,b):
            self.assertEqual({d:sum(c.domain==d for c in split) for d in q.DOMAINS},{d:6 for d in q.DOMAINS})
            for c in split:
                good,bad=q.example(c,False),q.example(c,True)
                self.assertEqual((good.answer,good.trace,good.system),(bad.answer,bad.trace,bad.system))
                self.assertEqual(good.turns[::2],bad.turns[::2])
                self.assertNotEqual(good.turns[1],bad.turns[1])
                self.assertEqual(oracle(c.steps),(c.prior,c.expected))
                self.assertNotIn(c.lure,(c.prior,c.expected))
    def test_reject_lure_and_split_corruption(self):
        a,b=q.suite(True),q.suite(False)
        with self.assertRaises(ValueError):q.verify_splits(a,a)
        with self.assertRaises(ValueError):q.verify_splits((replace(a[0],lure=a[0].expected),*a[1:]),b)
    def test_paired_gains_losses_and_echo(self):
        a=[dict(ident="a",domain="retention",condition="wrong_history",expected="1",prompt_sha256="p",
                correct=False,echo=True,complete=True)]
        b=[dict(a[0],correct=True,echo=False)]
        m=train.paired(a,b)["wrong_history"]
        self.assertEqual((m["gains"],m["losses"],m["before_echo"],m["after_echo"]),(1,0,1,0))
        with self.assertRaises(ValueError):train.paired(a,[dict(b[0],expected="2")])
    def test_margin_gradient_direction(self):
        try:import torch
        except ImportError:self.skipTest("Optional torch")
        from unittest.mock import patch
        scores=torch.tensor([-.7,-.2],requires_grad=True)
        with patch.object(q,"answer_scores",return_value=scores):
            loss,delta=q.lure_objective(None,[1],([2],[1]),([3],[1]),4)
            self.assertAlmostEqual(float(delta),-.5,places=6)
            loss.backward()
        self.assertLess(float(scores.grad[0]),0.)
        self.assertGreater(float(scores.grad[1]),0.)
if __name__=="__main__":unittest.main()
