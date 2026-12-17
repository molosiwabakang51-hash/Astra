import importlib.util
from datetime import datetime, timezone
from pathlib import Path
import json
import tempfile
import unittest

PATH = Path(__file__).resolve().parents[1] / "quality" / "orchestrate_acie.py"
spec = importlib.util.spec_from_file_location("orchestrate_acie", PATH)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
REPO = "owner/Astra"
SHA = "a" * 40

def run(**changes):
    r = dict(id=12, workflow_id=420365515, event="push", head_branch="main",
             head_sha=SHA, head_repository={"full_name": REPO}, status="completed",
             conclusion="timed_out", run_attempt=1)
    r.update(changes)
    return r

class OrchestrationTests(unittest.TestCase):
    def test_transient_main_retry(self):
        self.assertTrue(m.retry_eligible(run(), REPO, "main", SHA))
        self.assertTrue(m.retry_eligible(run(conclusion="startup_failure"), REPO, "main", SHA))

    def test_retry_rejects_regression_and_duplicate(self):
        for changes in ({"conclusion":"failure"}, {"run_attempt":2},
                        {"workflow_id":435999034}, {"head_branch":"feature"},
                        {"event":"pull_request"}, {"head_sha":"b"*40},
                        {"head_repository":{"full_name":"fork/Astra"}},
                        {"status":"in_progress"}, {"id":True}, {"run_attempt":None}):
            with self.subTest(changes=changes):
                self.assertFalse(m.retry_eligible(run(**changes), REPO, "main", SHA))

    def test_stable_digest(self):
        self.assertEqual(m.canonical_hash({"a":1,"b":2}), m.canonical_hash({"b":2,"a":1}))
        self.assertNotEqual(m.canonical_hash({"a":1}), m.canonical_hash({"a":2}))

    def test_queue_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(m.queue_snapshot(Path(tmp), datetime.now(timezone.utc))["available"])

    def test_queue_dependencies_and_stalls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"engineering").mkdir()
            tasks=[{"id":"A","status":"done","dependencies":[]},
                   {"id":"B","status":"queued","dependencies":["A"]},
                   {"id":"C","status":"active","dependencies":[],"updated_at":"2026-11-29T00:00:00Z"},
                   {"id":"D","status":"queued","dependencies":["C"]},
                   {"id":"E","status":"blocked","dependencies":[]}]
            (root/"engineering/task_queue.json").write_text(json.dumps({"tasks":tasks}))
            q=m.queue_snapshot(root, datetime(2026,12,1,tzinfo=timezone.utc))
            self.assertEqual(q["ready"],["B"])
            self.assertEqual([r["id"] for r in q["attention"]],["C","E"])

    def test_snapshot_dedup_and_retry_candidates(self):
        class FakeAPI:
            def request(self,path,query=None):
                if path == "actions/artifacts":
                    return {"artifacts":[]}
                if path.endswith("/runs"):
                    return {"workflow_runs":[run()]} if "420365515" in path else {"workflow_runs":[]}
                raise AssertionError(path)
        with tempfile.TemporaryDirectory() as tmp:
            a=m.inspect(FakeAPI(), REPO,"main",SHA,Path(tmp))
            b=m.inspect(FakeAPI(), REPO,"main",SHA,Path(tmp))
            self.assertEqual(a,b)
            self.assertFalse(a[3])
            self.assertTrue(a[4])
            self.assertEqual(a[5],12)

    def test_existing_artifact_skips_upload(self):
        class FakeAPI:
            def request(self,path,query=None):
                if path=="actions/artifacts":
                    return {"artifacts":[{"name":query["name"],"expired":False}]}
                return {"workflow_runs":[]}
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(m.inspect(FakeAPI(), REPO,"main",SHA,Path(tmp))[4])

if __name__ == "__main__":
    unittest.main()
