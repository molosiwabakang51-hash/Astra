"""Public, prospectively defined algorithmic transfer suite.

Six distinct problem families, four numerical variants each. No training
use or private acceptance claim. Expected results computed outside inference.
"""
from itertools import combinations,permutations
from random import Random
from fractions import Fraction
from hashlib import sha256
import json

SEED=839271
SYSTEM=("Solve using only the stated information. You may give a brief derivation. "
        "On the final line write Answer: followed by the actual integer result, without punctuation or Markdown. Do not write a placeholder.")

def shortest(edges):
    def paths(node,seen):
        if node==4:return [0]
        return [cost+tail for a,b,cost in edges if a==node and b not in seen for tail in paths(b,seen|{b})]
    return min(paths(0,{0}))

def assignment(rows):
    return min(sum(rows[i][p[i]] for i in range(3)) for p in permutations(range(3)))

def subset_count(values,threshold):
    return sum(sum(c)<=threshold for c in combinations(values,3))

def congruence(a,b,p,q):
    solutions=[x for x in range(p*q) if x%p==a and x%q==b]
    if len(solutions)!=1:raise ValueError("not uniquely determined")
    return solutions[0]

def integer_plan(a,b,c,d,m,n):
    return max(3*x+5*y for x in range(m+1) for y in range(n+1) if a*x+b*y<=m and c*x+d*y<=n)

def recurrence(x,y,n,m):
    for _ in range(n):x,y=(x+2*y)%m,(2*x+y+1)%m
    return y

def suite():
    rng=Random(SEED);rows=[]
    def add(f,i,question,answer,parameters):
        rows.append(dict(id=f"{f}-{i}",family=f,question=question,answer=str(answer),parameters=parameters))
    for i in range(4):
        edges=[(a,b,rng.randrange(2,16)) for a,b in ((0,1),(0,2),(0,3),(1,2),(1,3),(1,4),(2,3),(2,4),(3,4))]
        desc=", ".join(f"{chr(65+a)} to {chr(65+b)} costs {w}" for a,b,w in edges)
        add("shortest_path",i,"A directed network has exactly these edges: "+desc+". What is the minimum total cost of a path from A to E?",shortest(edges),edges)
        cost=[[rng.randrange(3,24) for _ in range(3)] for _ in range(3)]
        add("assignment",i,"Three workers A, B, C must each perform one different job 1, 2, 3. Costs for jobs 1, 2, 3 are "+", ".join(f"{chr(65+j)}: {', '.join(map(str,row))}" for j,row in enumerate(cost))+". What is the minimum total cost?",assignment(cost),cost)
        values=sorted(rng.sample(range(2,26),7));threshold=sum(values[1:4])+5
        add("subset_count",i,f"Choose exactly three distinct items from the seven items with weights {', '.join(map(str,values))}. Order does not matter. How many different selections have a total weight at most {threshold}?",subset_count(values,threshold),[values,threshold])
        p,q=((5,7),(7,11),(8,9),(9,11))[i];a=rng.randrange(p);b=rng.randrange(q)
        add("congruence",i,f"Find the least nonnegative integer whose remainder is {a} when divided by {p} and {b} when divided by {q}.",congruence(a,b,p,q),[a,b,p,q])
        a,b,c,d=[rng.randrange(2,7) for _ in range(4)];m,n=rng.randrange(15,34),rng.randrange(15,34)
        add("integer_plan",i,f"Choose nonnegative integers x and y subject to {a}x + {b}y <= {m} and {c}x + {d}y <= {n}. What is the maximum possible value of 3x + 5y?",integer_plan(a,b,c,d,m,n),[a,b,c,d,m,n])
        m=rng.randrange(9,18);x,y=rng.randrange(m),rng.randrange(m);n=rng.randrange(4,8)
        add("simultaneous_recurrence",i,f"Start with x={x}, y={y}. At each step update both simultaneously: new x is the remainder of old x + 2 times old y divided by {m}; new y is the remainder of 2 times old x + old y + 1 divided by {m}. After exactly {n} steps, what is y?",recurrence(x,y,n,m),[x,y,n,m])
    rng.shuffle(rows)
    if len(rows)!=24 or len({r["question"] for r in rows})!=24:raise ValueError("invalid suite")
    return rows

def digest(rows):
    return sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode()).hexdigest()
