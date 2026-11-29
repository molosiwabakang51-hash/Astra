"""Tests of effective update geometry, with a dense independent oracle."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"quality"))
try:
    import numpy as np
    import qwen_history_update_geometry as g
except ImportError:
    np=None

@unittest.skipIf(np is None,"numpy not installed")
class GeometryTest(unittest.TestCase):
    def test_inner_matches_dense_oracle(self):
        rng=np.random.default_rng(42)
        p=[(s,rng.normal(size=(9,3)),rng.normal(size=(3,11))) for s in (2.,-2.)]
        q=[(s,rng.normal(size=(9,4)),rng.normal(size=(4,11))) for s in (2.,-2.)]
        dense=lambda x:sum(s*(b@a) for s,b,a in x)
        self.assertAlmostEqual(g.inner(p,q),float(np.sum(dense(p)*dense(q))),places=9)
        self.assertAlmostEqual(g.norm2(p),float(np.sum(dense(p)**2)),places=9)

    def test_equivalent_factorization_zero_delta(self):
        rng=np.random.default_rng(7)
        b,a=rng.normal(size=(12,8)),rng.normal(size=(8,15))
        self.assertEqual(g.norm2([(2.,b,a),(-2.,b*2,a/2)]),0.)

    def tensors(self):
        rng=np.random.default_rng(17)
        base={}
        for l in range(20,28):
            for p in ("q_proj","v_proj"):
                prefix=f"base_model.model.model.layers.{l}.self_attn.{p}.lora_"
                base[prefix+"A.weight"]=rng.normal(size=(8,12)).astype(np.float32)
                base[prefix+"B.weight"]=rng.normal(size=(16,8)).astype(np.float32)
        return base

    def test_opposing_effective_updates_and_frozen_layers(self):
        base=self.tensors()
        c={k:v.copy() for k,v in base.items()}
        n={k:v.copy() for k,v in base.items()}
        key="base_model.model.model.layers.20.self_attn.q_proj.lora_B.weight"
        c[key]+=0.125
        n[key]-=0.125
        rows=g.compare(base,c,n)
        self.assertEqual(len(rows),16)
        self.assertAlmostEqual(rows[0]["clean_noisy_cosine"],-1.,places=10)
        self.assertTrue(all(r["clean_delta_norm"]==0 for r in rows[1:]))
        self.assertTrue(all(r["clean_noisy_cosine"] is None for r in rows[1:]))
        frozen=key.replace("layers.20.","layers.24.")
        c[frozen][0,0]+=1
        with self.assertRaisesRegex(ValueError,"Frozen"):
            g.compare(base,c,n)

    def test_reject_nonfinite_and_missing(self):
        base=self.tensors()
        c={k:v.copy() for k,v in base.items()}
        key=next(iter(c))
        c[key][0,0]=np.nan
        with self.assertRaisesRegex(ValueError,"Invalid tensor"):
            g.compare(base,c,base)
        del c[key]
        with self.assertRaisesRegex(ValueError,"Unexpected tensor"):
            g.compare(base,c,base)

if __name__=="__main__":
    unittest.main()
