import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"quality"))
import evaluate_qwen_signed_retention_dose as q
class SignedRetentionDoseTests(unittest.TestCase):
    def test_scales(self):
        self.assertEqual(q.SCALES,(0.25,0.5,0.75,1.0))
    def test_negative_and_unknown_not_pooled(self):
        a=[dict(id="no",group="logic_NO",expected="NO",prompt_sha256="x",correct=True,complete=True,label_best="UNKNOWN"),
           dict(id="unk",group="logic_UNKNOWN",expected="UNKNOWN",prompt_sha256="y",correct=True,complete=True,label_best="UNKNOWN")]
        b=[dict(a[0],label_best="NO"),dict(a[1],correct=False,label_best="NO")]
        result=q.compare(a,b)
        self.assertEqual(result["logic_NO"]["label_gains"],1)
        self.assertEqual(result["logic_UNKNOWN"]["losses"],1)
        self.assertEqual(result["logic_NO"]["gains"],0)
        with self.assertRaises(ValueError):q.compare(a,list(reversed(b)))
if __name__=="__main__":unittest.main()
