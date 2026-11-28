import pathlib
import sys
import unittest
from collections import Counter
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_neural_rehearsal as q
from qwen_rationale_curriculum import curriculum,controls

class RehearsalTests(unittest.TestCase):
    def test_balanced_training_only(self):
        a=q.replay_examples()
        self.assertEqual(len(a),64)
        self.assertEqual(a,q.replay_examples())
        self.assertEqual(len({e.question for e in a}),64)
        self.assertTrue(set(a)<=set(curriculum(True,16)))
        self.assertFalse({e.question for e in a}&{e.question for e in curriculum(False,8)+controls()})
        counts=Counter(e.domain for e in a)
        self.assertEqual(set(counts),set(q.DOMAINS))
        self.assertLessEqual(max(counts.values())-min(counts.values()),1)
        for n in (0,97,True):
            with self.assertRaises(ValueError):q.replay_examples(n)
    def test_rehearsal_target(self):
        class Tok:
            eos_token_id=1000
            def apply_chat_template(self,messages,**kw):return [1,2,3]
            def encode(self,s,**kw):return list(map(ord,s))
            def __call__(self,s,**kw):return {"input_ids":self.encode(s),"offset_mapping":[(i,i+1) for i in range(len(s))]}
        for e in q.replay_examples():
            ids,pre,mask=q.encode_replay(Tok(),e)
            self.assertEqual(ids[:len(pre)],pre)
            self.assertEqual(len(ids)-len(pre),len(mask))
            self.assertEqual(sum(mask),len(e.answer)+1)
            self.assertEqual(mask[-1],1)
    def test_individual_loss(self):
        a=[dict(ident=str(i),domain="quantity",expected="1",prompt_sha256=str(i),complete=True,correct=i%2==0) for i in range(20)]
        b=[dict(x) for x in a];b[0]["correct"]=False;b[1]["correct"]=True;b[3]["correct"]=True
        p=q.compare_retention(a,b)
        self.assertEqual((p["improved"],p["regressed"]),(2,1))
        self.assertFalse(p["all_prior_answers_retained"])
        self.assertFalse(p["production_approved"])
        self.assertTrue(q.compare_retention(a,a)["all_prior_answers_retained"])
        b[0]["expected"]="2"
        with self.assertRaises(ValueError):q.compare_retention(a,b)
if __name__=="__main__":unittest.main()
