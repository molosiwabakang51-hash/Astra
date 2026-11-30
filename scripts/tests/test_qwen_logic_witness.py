import itertools,pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_logic_witness as q
from train_qwen_logic_witness import paired
class WitnessTests(unittest.TestCase):
    def test_known_worlds(self):
        self.assertEqual(q.worlds("AND",(0,1,2,3),((0,1),(1,1))),((1,1,1,1),))
        self.assertEqual(q.label(q.worlds("OR",(0,1,2,3),((2,1),)),0),"UNKNOWN")
        self.assertEqual(q.label(q.worlds("XOR",(0,1,2,3),((0,1),(1,1))),2),"NO")
        with self.assertRaises(ValueError):q.label((),1)
    def test_curriculum_and_teacher(self):
        rows=q.suite();self.assertEqual(q.digest(rows),q.digest(q.suite()))
        self.assertEqual(len(rows),24)
        for label in q.LABELS:self.assertEqual(sum(r["answer"]==label for r in rows),8)
        for r in rows:
            a,b,c,d=r["gate"];op=r["op"]
            # Independently enumerate via an explicit gate truth table.
            table={"AND":(0,0,0,1),"OR":(0,1,1,1),"XOR":(0,1,1,0)}[op]
            legal=[w for w in itertools.product((0,1),repeat=4) if w[c]==table[2*w[a]+w[b]] and (w[c],w[d])!=(1,0) and all(w[i]==v for i,v in r["facts"])]
            self.assertEqual(tuple(legal),r["worlds"])
            vals={w[r["query"]] for w in legal}
            self.assertEqual(r["answer"],"YES" if vals=={1} else "NO" if vals=={0} else "UNKNOWN")
            if len(vals)==2:
                self.assertIn("".join(map(str,next(w for w in legal if w[r["query"]]==0))),r["rationale"])
                self.assertIn("".join(map(str,next(w for w in legal if w[r["query"]]==1))),r["rationale"])
    def test_supervision_boundary(self):
        class T:
            eos_token_id=99
            def apply_chat_template(self,*args,**kw):return [1,2,3]
            def encode(self,text,**kw):return list(text.encode())
        r=q.suite()[0];a=q.encode(T(),r,False);b=q.encode(T(),r,True)
        self.assertEqual(a[2],b[2]);self.assertEqual(a[1][:3],[-100]*3)
        self.assertGreater(len(b[0]),len(a[0]));self.assertEqual(b[0][-1],99)
    def test_paired_losses(self):
        row=dict(id="x",group="logic",expected="YES",prompt_sha256="a",correct=True,complete=True)
        self.assertEqual(paired([row],[dict(row,correct=False)])["logic"]["losses"],1)
        with self.assertRaises(ValueError):paired([row],[dict(row,prompt_sha256="b")])
if __name__=="__main__":unittest.main()
