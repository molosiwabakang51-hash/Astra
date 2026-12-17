import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"quality"))
import qwen_compact_algorithm as q
from train_qwen_compact_algorithm import paired

class CompactAlgorithmTests(unittest.TestCase):
    def test_disjoint_ranges_and_exact_teachers(self):
        train,dev=q.suite(True),q.suite(False)
        self.assertEqual((len(train),len(dev)),(24,16))
        self.assertEqual(q.digest(train),q.digest(q.suite(True)))
        self.assertFalse({x["question"] for x in train}&{x["question"] for x in dev})
        for group in ("congruence","simultaneous_recurrence"):
            self.assertEqual(sum(x["group"]==group for x in train),12)
            self.assertEqual(sum(x["group"]==group for x in dev),8)
        for row in train+dev:
            p=row["params"]
            if row["group"]=="congruence":
                a,b,m,n=p
                matches=[x for x in range(m*n) if x%m==a and x%n==b]
                self.assertEqual(matches,[int(row["answer"])])
                self.assertEqual(int(row["answer"]),a+m*((b-a)*pow(m,-1,n)%n))
                self.assertIn("x="+row["answer"]+".",row["trace"])
            else:
                x,y,n,m=p
                matrix=((1,2,0),(2,1,1),(0,0,1))
                def mul(a,b):
                    return tuple(tuple(sum(a[i][k]*b[k][j] for k in range(3))%m for j in range(3)) for i in range(3))
                power=((1,0,0),(0,1,0),(0,0,1))
                for _ in range(n):power=mul(power,matrix)
                self.assertEqual(int(row["answer"]),sum(a*b for a,b in zip(power[1],(x,y,1)))%m)
                states=row["trace"].removeprefix("Simultaneous states: ").removesuffix(".").split(" -> ")
                self.assertEqual(len(states),n+1)
                for i,s in enumerate(states):
                    self.assertEqual(s,f"({x},{y})")
                    oldx=x; x=(x+2*y)%m;y=(2*oldx+y+1)%m
        for group,index in (("congruence",2),("simultaneous_recurrence",3)):
            self.assertFalse({x["params"][index] for x in train if x["group"]==group}&{x["params"][index] for x in dev if x["group"]==group})
    def test_same_prefix_mask_and_eos(self):
        class Tok:
            eos_token_id=151645
            def apply_chat_template(self,*a,**kw):return [1,2,3]
            def encode(self,s,**kw):return list(s.encode())
        r=q.suite(True)[0]
        a,b=q.encode(Tok(),r,False),q.encode(Tok(),r,True)
        self.assertEqual(a[2],b[2])
        for ids,labels,pr in (a,b):
            self.assertEqual(labels,[-100]*len(pr)+ids[len(pr):])
            self.assertEqual(ids[-1],151645)
        self.assertGreater(len(b[0]),len(a[0]))
    def test_pair_counts_and_identity(self):
        a=dict(id="x",group="congruence",expected="1",prompt_sha256="x",correct=True,complete=True)
        b=dict(a,correct=False)
        self.assertEqual(paired([a],[b])["congruence"]["losses"],1)
        with self.assertRaises(ValueError):paired([a],[dict(b,prompt_sha256="y")])
if __name__=="__main__":unittest.main()
