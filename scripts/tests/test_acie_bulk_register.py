import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"/"quality"))
import audit_acie_bulk_register as a

class BulkStageTests(unittest.TestCase):
    def setUp(self):
        self.ledger=(ROOT/"docs"/"acie-session-checklist.md").read_text()
        self.register=json.loads((ROOT/"docs"/"acie-bulk-register.json").read_text())
    def test_real_canonical_denominator_and_scope(self):
        result=a.audit(self.ledger,self.register)
        self.assertEqual(result["denominator"],119)
        self.assertEqual(len(result["categories"]),10)
        self.assertEqual(result["legacy_engineering_checked"],sum(c["legacy_engineering_checked"] for c in result["categories"]))
        self.assertEqual(result["explicit_stage_claims"],dict.fromkeys(a.STAGES,0))
        self.assertGreater(result["legacy_engineering_checked"],0)
        self.assertEqual(result["unknown_or_not_documented"]["implemented"],119)
        self.assertGreater(result["scope_advanced"],20)
        self.assertEqual(result["formal_acceptance"],"separate R-register; not inferred")
    def test_explicit_stage_claims_do_not_promote_legacy_checks(self):
        reg=copy.deepcopy(self.register)
        reg["requirement_stage_evidence"]["ACIE-012"]={
            "implemented":{"scope":"fixture only: full requirement","evidence":["fixture"]},
            "integrated":{"scope":"fixture only: full requirement","evidence":["fixture"]},
            "testing_passed":{"scope":"fixture only: full requirement","evidence":["fixture"]},
            "verified":{"scope":"fixture only: full requirement","evidence":["fixture"]}}
        result=a.audit(self.ledger,reg)
        self.assertEqual(result["explicit_stage_claims"],dict.fromkeys(a.STAGES,1))
        self.assertEqual(result["unknown_or_not_documented"]["implemented"],118)
        self.assertEqual(result["formal_acceptance"],"separate R-register; not inferred")

    def test_duplicate_or_noncanonical_rows_rejected(self):
        with self.assertRaises(ValueError):a.audit(self.ledger.replace("ACIE-002 ","ACIE-001 ",1),self.register)
        bad=copy.deepcopy(self.register);bad["batches"][0]["requirements"].append("ACIE-120")
        with self.assertRaises(ValueError):a.audit(self.ledger,bad)
    def test_no_unsupported_verification_claim(self):
        bad=copy.deepcopy(self.register)
        bad["requirement_stage_evidence"]["ACIE-012"]={"verified":{"scope":"physical device","evidence":["unverified build"]}}
        with self.assertRaises(ValueError):a.audit(self.ledger,bad)
        bad["requirement_stage_evidence"]["ACIE-012"]={"implemented":{"scope":"device runner","evidence":[]}}
        with self.assertRaises(ValueError):a.audit(self.ledger,bad)
    def test_critical_deferral_rejected(self):
        bad=copy.deepcopy(self.register)
        critical=next(d for d in bad["defects"] if d["id"]=="D-ACIE-INDEPENDENCE")
        critical["status"]="deferred"
        with self.assertRaises(ValueError):a.audit(self.ledger,bad)
if __name__=="__main__":unittest.main()
