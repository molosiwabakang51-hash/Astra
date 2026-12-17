import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts/quality"))
import audit_acie_dependencies as a
class DependencyAuditTests(unittest.TestCase):
    def setUp(self):
        self.ledger=(ROOT/"docs/acie-session-checklist.md").read_text()
        self.graph=json.loads((ROOT/"docs/acie-requirement-dependencies.json").read_text())
        self.register=json.loads((ROOT/"docs/acie-limitation-register.json").read_text())
    def test_full_graph_and_external_acceptance(self):
        out=a.audit(self.ledger,self.graph,self.register)
        self.assertEqual(out["nodes"],119)
        self.assertEqual(len(set(out["topological_order"])),119)
        self.assertEqual(out["edges"],254)
        self.assertEqual(out["active_limitations"],8)
        self.assertIn("ACIE-119",out["external_dependencies"]["physical_android"])
        self.assertIn("ACIE-119",out["external_dependencies"]["independent_custodian"])
        self.assertNotIn("ACIE-119",out["engineering_frontier"])
    def test_cycle_and_missing_node_fail_closed(self):
        bad=copy.deepcopy(self.graph);bad["nodes"][0]["prerequisites"]=["ACIE-002"]
        with self.assertRaises(ValueError):a.audit(self.ledger,bad,self.register)
        bad=copy.deepcopy(self.graph);bad["nodes"].pop()
        with self.assertRaises(ValueError):a.audit(self.ledger,bad,self.register)
    def test_external_and_limitation_integrity(self):
        bad=copy.deepcopy(self.graph);bad["nodes"][118]["external"]=[]
        with self.assertRaises(ValueError):a.audit(self.ledger,bad,self.register)
        bad=copy.deepcopy(self.register);bad["limitations"][0]["requirements"]=["ACIE-120"]
        with self.assertRaises(ValueError):a.audit(self.ledger,self.graph,bad)
        bad=copy.deepcopy(self.register);bad["limitations"][0]["evidence"]=""
        with self.assertRaises(ValueError):a.audit(self.ledger,self.graph,bad)
if __name__=="__main__":unittest.main()
