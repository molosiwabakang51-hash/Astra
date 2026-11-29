import pathlib,sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_native_candidate_export as q
from evaluate_qwen_native_retention_candidates import compare_math
class NativeCandidateTests(unittest.TestCase):
    def test_layer_shapes(self):
        for name,p in q.PINS.items():
            shapes=q.expected_tensors(p[3])
            self.assertEqual(len(shapes),32 if name=="residual" else 16)
            self.assertEqual(sum(a*b for _,(a,b) in shapes.values()),458752 if name=="residual" else 229376)
        with self.assertRaises(ValueError):q.expected_tensors([0])
    def test_payload_and_frozen_factor_check(self):
        with patch.object(q,"parse",return_value=({},{"q":b"1234","v":b"5678"})):
            result=q.validate_bytes(b"fake",{},{"q":b"1234","v":b"5678"},{"v":b"5678"},lambda k:k=="v")
            self.assertTrue(result["bitwise_equal"])
            with self.assertRaises(ValueError):q.validate_bytes(b"fake",{},{"q":b"bad","v":b"5678"})
            with self.assertRaises(ValueError):q.validate_bytes(b"fake",{},{"q":b"1234","v":b"5678"},{"v":b"bad"},lambda k:k=="v")
    def test_paired_math(self):
        a=[dict(ident="1",domain="quantity",expected="7",prompt_sha256="x",correct=True)]
        b=[dict(a[0],correct=False)]
        self.assertEqual(compare_math(a,b)["lost"],1)
        b[0]["prompt_sha256"]="changed"
        with self.assertRaises(ValueError):compare_math(a,b)
if __name__=="__main__":unittest.main()
