import json,pathlib,sys,unittest
from itertools import product
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"quality"))
import qwen_symbolic_entailment as q
def raw(v,c,query):return json.dumps(dict(variables=v,clauses=c,query=query))
class SymbolicTests(unittest.TestCase):
    def test_truth_statuses(self):
        for c,label in (([["A"]],"YES"),([["!A"]],"NO"),([["A","!A"]],"UNKNOWN"),([["A"],["!A"]],"INCONSISTENT")):
            self.assertEqual(q.solve(q.parse(raw(["A"],c,"A"))),label)
    def test_untrusted_program_rejection(self):
        for text in ('{"variables":["A"],"variables":["B"],"clauses":[["A"]],"query":"A"}',raw(["A"],[["!!A"]],"A"),raw(["A"],[[True]],"A"),raw(["A"],[["B"]],"A"),raw(["A","A"],[["A"]],"A"),raw(["A"],[["A"]],"B"),raw(["A"],[[]],"A"),raw(["A"],[["A","A"]],"A"),"["*9000):
            with self.assertRaises(ValueError):q.parse(text)
            self.assertEqual(q.execute(text,True)["status"],"invalid_program")
        self.assertEqual(q.execute(raw(["A"],[["A"]],"A"),False)["status"],"incomplete")
    def test_exact_world_fidelity_all_cases(self):
        for c in q.suite():
            clauses=[]
            for op,a,b in c.rules:
                if op=="fact":clauses.append([a if b else "!"+a])
                elif op=="imp":clauses.append(["!"+a,b])
                elif op=="iff":clauses.extend([["!"+a,b],[a,"!"+b]])
                elif op=="xor":clauses.extend([[a,b],["!"+a,"!"+b]])
                elif op=="or":clauses.append([a,b])
                elif op=="nand":clauses.append(["!"+a,"!"+b])
            p=q.parse(raw(c.variables,clauses,c.query));result=q.execute(raw(c.variables,clauses,c.query),True)
            self.assertEqual(result["answer"],q.reference_answer(c))
            self.assertTrue(q.fidelity(result["program"],c))
            self.assertEqual(set(q.worlds(p)),set(q.reference_worlds(c)))
        self.assertEqual(len(q.suite()),12)
    def test_correct_answer_can_hide_wrong_translation(self):
        c=q.suite()[0];result=q.execute(raw(c.variables,[[c.query]],c.query),True)
        self.assertEqual(result["answer"],q.reference_answer(c));self.assertFalse(q.fidelity(result["program"],c))
    def test_bitset_against_enumeration(self):
        for ca in ([["A","!B"],["C"]],[["!A","B"],["A","!B"]],[["A","B"],["!B","C"]]):
            p=q.parse(raw(["C","B","A"],ca,"A"));expected=set()
            for bits in product((0,1),repeat=3):
                w=dict(zip(p.variables,bits))
                if all(any(bool(w[x.lstrip("!")])!=x.startswith("!") for x in clause) for clause in ca):expected.add(bits)
            self.assertEqual(set(q.worlds(p)),expected)
if __name__=="__main__":unittest.main()
