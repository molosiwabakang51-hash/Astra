import pathlib
import struct
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import verify_qwen_gguf_tensor_export as q

def pack(fmt,v):return struct.pack("<"+fmt,v)
def string(s):
    b=s.encode();return pack("Q",len(b))+b

def fixture(change=None):
    expected=q.expected_tensors()
    meta=dict(q.EXPECTED_METADATA)
    if change=="alpha":meta["adapter.lora.alpha"]=(6,8.)
    h=b"GGUF"+pack("I",3)+pack("Q",len(expected))+pack("Q",len(meta))
    for name,(kind,val) in meta.items():
        h+=string(name)+pack("I",kind)
        h+=string(val) if kind==8 else pack("f" if kind==6 else "I",val)
    refs={};offset=0
    for i,(name,(_,shape)) in enumerate(expected.items()):
        data=pack("f",float(i+1))*(shape[0]*shape[1])
        refs[name]=data
        actual=name if i!=1 or change!="duplicate" else next(iter(expected))
        dims=tuple(reversed(shape))
        if i==0 and change=="shape":dims=tuple(reversed(dims))
        pos=offset+32 if i==1 and change=="gap" else offset
        if i==1 and change=="overlap":pos=0
        if i==1 and change=="unaligned":pos+=1
        h+=string(actual)+pack("I",2)+pack("Q",dims[0])+pack("Q",dims[1])+pack("I",1 if i==0 and change=="dtype" else 0)+pack("Q",pos)
        offset+=len(data)
    raw=h+b"\0"*((-len(h))%32)+b"".join(refs.values())
    return raw,refs

class ExactExportTests(unittest.TestCase):
    def test_exact_match(self):
        raw,refs=fixture()
        r=q.verify_payloads(raw,refs)
        self.assertEqual((r["tensor_count"],r["parameter_count"],r["maximum_absolute_difference"]),(16,229376,0.))
        self.assertTrue(all(x["bitwise_equal"] for x in r["tensors"]))
    def test_invalid_metadata_and_descriptors(self):
        for fault in ("alpha","duplicate","shape","gap","overlap","unaligned","dtype"):
            with self.subTest(fault=fault):
                with self.assertRaises(ValueError):q.parse(fixture(fault)[0])
    def test_corruption_and_boundaries(self):
        raw,refs=fixture()
        for b in (raw[:3],raw[:-1],raw+b"\0",b"BAD!"+raw[4:]):
            with self.assertRaises(ValueError):q.parse(b)
        with self.assertRaises(ValueError):q.verify_payloads(raw[:-1]+bytes([raw[-1]^1]),refs)
        refs.pop(next(iter(refs)))
        with self.assertRaises(ValueError):q.verify_payloads(raw,refs)
    def test_reference_bytes_not_approximate(self):
        raw,refs=fixture()
        k=next(iter(refs));v=refs[k]
        refs[k]=bytes([v[0]^1])+v[1:]
        with self.assertRaises(ValueError):q.verify_payloads(raw,refs)
if __name__=="__main__":unittest.main()
