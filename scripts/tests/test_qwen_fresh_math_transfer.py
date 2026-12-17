import pathlib,sys,unittest
from itertools import product
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_fresh_math_transfer as q
from evaluate_qwen_fresh_math_transfer import score,paired

class FreshMathTests(unittest.TestCase):
    def test_suite_oracle_independent_algorithms(self):
        rows=q.suite();self.assertEqual(len(rows),24)
        self.assertEqual(q.digest(rows),q.digest(q.suite()))
        self.assertEqual(len({r["question"] for r in rows}),24)
        for f in {r["family"] for r in rows}:self.assertEqual(sum(r["family"]==f for r in rows),4)
        for r in rows:
            p=r["parameters"];f=r["family"]
            if f=="shortest_path":
                dist=[0,10**9,10**9,10**9,10**9]
                for a,b,c in sorted(p):dist[b]=min(dist[b],dist[a]+c)
                ans=dist[-1]
            elif f=="assignment":
                ans=min(sum(p[i][v] for i,v in enumerate(choices)) for choices in product(range(3),repeat=3) if len(set(choices))==3)
            elif f=="subset_count":
                vals,t=p
                ans=sum(sum(vals[i] for i in range(7) if mask>>i&1)<=t for mask in range(128) if mask.bit_count()==3)
            elif f=="congruence":
                a,b,m,n=p;ans=a+m*((b-a)*pow(m,-1,n)%n)
            elif f=="integer_plan":
                a,b,c,d,m,n=p
                ans=max(3*x+5*min((m-a*x)//b,(n-c*x)//d) for x in range(min(m//a,n//c)+1))
            else:
                x,y,n,m=p
                # Homogeneous matrix acts on [x,y,1]; compute power separately.
                a=((1,2,0),(2,1,1),(0,0,1));v=((1,0,0),(0,1,0),(0,0,1))
                def mult(l,r):return tuple(tuple(sum(l[i][k]*r[k][j] for k in range(3))%m for j in range(3)) for i in range(3))
                while n:
                    if n&1:v=mult(v,a)
                    a=mult(a,a);n//=2
                ans=sum(v[1][j]*z for j,z in enumerate((x,y,1)))%m
            self.assertEqual(int(r["answer"]),ans,r["id"])
    def test_strict_output_and_failure(self):
        def row(text,stop="eos"):return dict(outputs=[dict(text=text,tokens=3,stop=stop,truncated=False)],elapsed_ms=12)
        self.assertTrue(score(row("Reason.\nAnswer: 12"),"12")["correct"])
        self.assertFalse(score(row("Answer: VALUE. 12"),"12")["correct"])
        self.assertFalse(score(row("Answer: 12","limit"),"12")["correct"])
        self.assertFalse(score(row("<think>\nAnswer: 12"),"12")["correct"])
    def test_paired_regression(self):
        a=dict(id="a",family="f",expected="12",question_sha256="x",complete=True,correct=True,tokens=3,elapsed_ms=12)
        self.assertEqual(paired([a],[dict(a,correct=False)])["all"]["losses"],1)
        with self.assertRaises(ValueError):paired([a],[dict(a,question_sha256="y")])
if __name__=="__main__":unittest.main()
