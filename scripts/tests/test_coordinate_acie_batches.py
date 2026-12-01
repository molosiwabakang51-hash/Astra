"""Governance regressions: these fixtures are never model intelligence evidence."""
import copy
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("coordinate_acie_batches", ROOT / "scripts/quality/coordinate_acie_batches.py")
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        self.canonical = MOD.read_canonical((ROOT / "docs/acie-session-checklist.md").read_text(encoding="utf-8"))
        self.queue = json.loads((ROOT / "engineering/task_queue.json").read_text(encoding="utf-8"))

    def test_actual_ledger_and_queue(self):
        result = MOD.plan(self.queue, self.canonical, "E")
        self.assertEqual(result["canonical_count"], 119)
        self.assertEqual(sum(t["scope_count"] for t in result["tasks"]), 119)
        self.assertEqual(result["formal_acceptance"], "not inferred from this ledger")

    def test_exclusive_ownership(self):
        for owner in "ABCD":
            result = MOD.plan(self.queue, self.canonical, owner)
            self.assertTrue(result["tasks"])
            self.assertTrue(all(t["owner"] == owner for t in result["tasks"]))

    def test_seven_workstream_view_keeps_exclusive_coverage(self):
        ids = []
        for stream in "ABCDEF":
            result = MOD.plan(self.queue, self.canonical, "E", stream)
            self.assertTrue(result["tasks"])
            self.assertTrue(all(t["workstream"] == stream for t in result["tasks"]))
            ids.extend(r for t in result["tasks"] for r in t["requirements"])
        self.assertEqual(len(ids), 119)
        self.assertEqual(set(ids), set(self.canonical))
        self.assertEqual(len(MOD.plan(self.queue, self.canonical, "E", "G")["tasks"]), len(self.queue["tasks"]))
        with self.assertRaises(ValueError):
            MOD.plan(self.queue, self.canonical, "A", "B")

    def test_duplicate_assignment_fails(self):
        q = copy.deepcopy(self.queue)
        q["tasks"][1]["requirements"].append(q["tasks"][0]["requirements"][0])
        with self.assertRaises(ValueError):
            MOD.validate(q, self.canonical)

    def test_missing_assignment_fails(self):
        q = copy.deepcopy(self.queue)
        q["tasks"][0]["requirements"].pop()
        with self.assertRaises(ValueError):
            MOD.validate(q, self.canonical)

    def test_cycle_fails(self):
        q = copy.deepcopy(self.queue)
        a, b = q["tasks"][:2]
        a["dependencies"], b["dependencies"] = [b["id"]], [a["id"]]
        with self.assertRaisesRegex(ValueError, "cycle"):
            MOD.validate(q, self.canonical)

    def test_missing_evidence_fails(self):
        q = copy.deepcopy(self.queue)
        q["tasks"][0]["status"] = "done"
        with self.assertRaisesRegex(ValueError, "requires evidence"):
            MOD.validate(q, self.canonical)

    def test_dependency_wait_and_handoff(self):
        q = copy.deepcopy(self.queue)
        tasks = {t["id"]: t for t in q["tasks"]}
        by_id = lambda: {t["id"]: t for t in MOD.plan(q, self.canonical, "B")["tasks"]}
        self.assertEqual(by_id()["B-knowledge"]["state"], "dependency_wait")
        tasks["B-memory"]["status"] = "done"
        tasks["B-memory"]["evidence"] = ["fixture-only handoff"]
        self.assertEqual(by_id()["B-knowledge"]["state"], "ready")

    def test_canonical_duplicate_fails(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            MOD.read_canonical("- [ ] ACIE-001 A\n- [ ] ACIE-001 B\n")


if __name__ == "__main__":
    unittest.main()
