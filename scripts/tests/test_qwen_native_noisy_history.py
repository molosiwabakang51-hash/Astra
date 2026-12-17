import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_native_noisy_history as q
from unittest.mock import patch
import copy

class NoisyTransferTests(unittest.TestCase):
    def manifest(self):
        return dict(status="TRAINED_UNEVALUATED",training={name:dict(steps=48,original_factors_preserved=True,
            trainable_parameters=229376,total_adapter_parameters=458752,supervised_tokens=1591,
            adapter_file_sha256=q.PINS[name][1],final_parameter_sha256=q.PINS[name][2],
            identity=dict(source_parameter_sha256=q.PINS["with_margin"][2])) for name in ("clean_history","noisy_history")})
    def test_manifest_binds_actual_weights_and_parent(self):
        self.assertEqual(set(q.verify_training(self.manifest())),{"clean_history","noisy_history"})
        for key,value in (("steps",47),("adapter_file_sha256","0"*64),("supervised_tokens",1590),("identity",{})):
            bad=self.manifest();bad["training"]["noisy_history"][key]=value
            with self.assertRaises(ValueError):q.verify_training(bad)
    def test_paired_history_rejects_prompt_drift(self):
        a=[dict(ident=c.ident,domain=c.domain,expected=c.expected,prompt_sha256=str(i),correct=i%2==0)
            for i,c in enumerate(q.history.suite())]
        b=copy.deepcopy(a);b[0]["correct"]=False;b[1]["correct"]=True
        self.assertEqual(q.compare_history(a,b),dict(gains=1,losses=1))
        b[0]["prompt_sha256"]="different"
        with self.assertRaises(ValueError):q.compare_history(a,b)
        with self.assertRaises(ValueError):q.compare_history(a[:-1],a[:-1])
    def test_frozen_factors(self):
        try:
            import numpy as np
            import safetensors.numpy
        except ImportError:
            self.skipTest("Optional actual tensor dependencies")
        keys=q.exports.expected_tensors(tuple(range(20,28)))
        a={pt:np.zeros(shape,dtype=np.float32) for pt,shape in keys.values()}
        b={k:v.copy() for k,v in a.items()}
        new=next(k for k in a if "layers.20." in k)
        old=next(k for k in a if "layers.24." in k)
        b[new].flat[0]=1.
        with patch("safetensors.numpy.load_file",side_effect=[a,b]):
            self.assertEqual(q.check_frozen("a","b"),dict(frozen_tensors=16,changed_tensors=1))
        b[old].flat[0]=1.
        with patch("safetensors.numpy.load_file",side_effect=[a,b]):
            with self.assertRaises(ValueError):q.check_frozen("a","b")
if __name__=="__main__":unittest.main()
