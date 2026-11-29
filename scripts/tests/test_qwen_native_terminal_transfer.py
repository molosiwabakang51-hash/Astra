import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_native_terminal_transfer as q
from qwen_native_candidate_export import expected_tensors,validate_bytes
from unittest.mock import patch
class TerminalTransferTests(unittest.TestCase):
    def test_pinned_weights_and_shapes(self):
        self.assertEqual(set(q.TERMINAL_PINS),{"residual","sft_only","with_margin"})
        for path,raw,param,layers in q.TERMINAL_PINS.values():
            self.assertEqual(len(raw),64);self.assertEqual(len(param),64)
            s=expected_tensors(layers)
            self.assertEqual(len(s),32)
            self.assertEqual(sum(a*b for _,(a,b) in s.values()),458752)
    def test_frozen_factor_integrity(self):
        original={"old":b"1234"}
        with patch("qwen_native_candidate_export.parse",return_value=({},{"old":b"1234","new":b"5678"})):
            self.assertTrue(validate_bytes(b"file",{},{"old":b"1234","new":b"5678"},original,lambda k:True)["bitwise_equal"])
            with self.assertRaises(ValueError):validate_bytes(b"file",{},{"old":b"1234","new":b"5678"},{"old":b"wrong"},lambda k:True)
    def test_live_pair_rejects_mismatched_identity(self):
        from qwen_live_context import paired
        a=[dict(ident="x",form=0,turns=[dict(expected="1",correct=True)])]
        self.assertEqual(paired(a,a),dict(gains=0,losses=0))
        with self.assertRaises(ValueError):paired(a,[dict(a[0],form=1)])
if __name__=="__main__":unittest.main()
