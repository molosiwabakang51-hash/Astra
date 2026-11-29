import pathlib,sys,unittest,struct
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
    def test_metadata_name_contract(self):
        expected=q.expected_tensors(tuple(range(24,28)))
        def st(x):
            b=x.encode();return struct.pack("<Q",len(b))+b
        def fixture(name):
            raw=bytearray(b"GGUF"+struct.pack("<IQQ",3,len(expected),len(q.EXPECTED_METADATA)))
            for k,(kind,v) in q.EXPECTED_METADATA.items():
                raw.extend(st(k)+struct.pack("<I",kind))
                if k=="general.name":v=name
                raw.extend(st(v) if kind==8 else struct.pack("<f" if kind==6 else "<I",v))
            offset=0
            for k,(_,shape) in expected.items():
                raw.extend(st(k)+struct.pack("<IQQIQ",2,*reversed(shape),0,offset))
                offset+=4*shape[0]*shape[1]
            raw.extend(bytes((-len(raw))%32+offset))
            return bytes(raw)
        metadata,tensors=q.parse(fixture("Peft"),expected)
        self.assertEqual(metadata["general.name"],"Peft")
        self.assertEqual(len(tensors),16)
        with self.assertRaisesRegex(ValueError,"Wrong metadata value"):
            q.parse(fixture("Residual"),expected)
    def test_paired_math(self):
        a=[dict(ident="1",domain="quantity",expected="7",prompt_sha256="x",correct=True)]
        b=[dict(a[0],correct=False)]
        self.assertEqual(compare_math(a,b)["lost"],1)
        b[0]["prompt_sha256"]="changed"
        with self.assertRaises(ValueError):compare_math(a,b)
if __name__=="__main__":unittest.main()
