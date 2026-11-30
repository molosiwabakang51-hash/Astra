import hashlib,struct,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_native_history_layers as q
from verify_qwen_gguf_tensor_export import EXPECTED_METADATA

def fixture():
    pack=lambda f,v:struct.pack("<"+f,v)
    string=lambda s:pack("Q",len(s.encode()))+s.encode()
    expected=q.exports.expected_tensors(tuple(range(20,28)))
    header=b"GGUF"+pack("I",3)+pack("Q",len(expected))+pack("Q",len(EXPECTED_METADATA))
    for k,(kind,value) in EXPECTED_METADATA.items():
        header+=string(k)+pack("I",kind)+(string(value) if kind==8 else pack("f" if kind==6 else "I",value))
    offset=0;payload=[]
    for i,(k,(_,shape)) in enumerate(expected.items()):
        n=shape[0]*shape[1]*4
        header+=string(k)+pack("I",2)+pack("Q",shape[1])+pack("Q",shape[0])+pack("I",0)+pack("Q",offset)
        payload.append(pack("f",i+1.)*(n//4));offset+=n
    return header+bytes((-len(header))%32)+b"".join(payload)

class LayerIsolationTests(unittest.TestCase):
    def test_exact_selected_factors_and_disabled_b(self):
        raw=fixture();expected=q.exports.expected_tensors(tuple(range(20,28)))
        meta,a=q.exports.parse(raw,expected)
        for keep in (tuple(range(20,24)),tuple(range(24,28))):
            result,proof=q.masked(raw,keep)
            meta2,b=q.exports.parse(result,expected)
            self.assertEqual(meta,meta2)
            self.assertEqual(len(proof["changed_factors"]),8)
            self.assertEqual(proof["sha256"],hashlib.sha256(result).hexdigest())
            for k,v in a.items():
                self.assertEqual(b[k],bytes(len(v)) if int(k.split(".")[1]) not in keep and k.endswith(".lora_b") else v)
    def test_invalid_layers_and_corrupt_format(self):
        raw=fixture()
        for layers in ((),(20,),tuple(range(20,28))):
            with self.assertRaises(ValueError):q.masked(raw,layers)
        with self.assertRaises(ValueError):q.masked(raw[:-1],tuple(range(20,24)))
    def test_pair_rejects_mismatched_identity(self):
        a=[dict(ident="a",domain="math",expected="1",prompt_sha256="p",correct=True)]
        b=[dict(a[0],correct=False)]
        self.assertEqual(q.pair(a,b),dict(gains=0,losses=1))
        with self.assertRaises(ValueError):q.pair(a,[dict(b[0],prompt_sha256="q")])
    def test_projection_factorial_preserves_early_and_other_factors(self):
        raw=fixture();expected=q.exports.expected_tensors(tuple(range(20,28)))
        meta,a=q.exports.parse(raw,expected)
        for keep in ("attn_q","attn_v"):
            buf,proof=q.projection_mask(raw,keep)
            meta2,tensors=q.exports.parse(buf,expected)
            self.assertEqual(meta,meta2)
            self.assertEqual(len(proof["changed_factors"]),4)
            self.assertEqual(proof["sha256"],hashlib.sha256(buf).hexdigest())
            for k,v in a.items():
                disabled=int(k.split(".")[1])>=24 and k.split(".")[2]!=keep and k.endswith(".lora_b")
                self.assertEqual(tensors[k],bytes(len(v)) if disabled else v)
    def test_projection_rejects_bad_group_and_truncated_file(self):
        raw=fixture()
        for keep in ("", "attn_k", None):
            with self.assertRaises(ValueError):q.projection_mask(raw,keep)
        with self.assertRaises(ValueError):q.projection_mask(raw[:-1],"attn_q")
if __name__=="__main__":unittest.main()
