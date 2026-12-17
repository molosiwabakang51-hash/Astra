import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "score_paired_benchmark.py"
SPEC = importlib.util.spec_from_file_location("paired_scorer", SCRIPT)
scorer = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(scorer)


def fixture():
    return {
        "schema_version": 1,
        "dataset_sha256": "a" * 64,
        "baseline": {"track": "base_qwen3_1_7b", "run_id": "b1", "responses": [
            {"case_id": "A", "score": 2, "max_score": 4, "status": "scored"},
            {"case_id": "B", "score": 4, "max_score": 4, "status": "scored"},
            {"case_id": "C", "status": "failed"},
        ]},
        "candidate": {"track": "optimized_model", "run_id": "c1", "responses": [
            {"case_id": "A", "score": 3, "max_score": 4, "status": "scored"},
            {"case_id": "B", "score": 3, "max_score": 4, "status": "scored"},
            {"case_id": "C", "score": 4, "max_score": 4, "status": "scored"},
        ]},
        "independent_review": {"human_raters": 2, "blind": True, "adjudicated": True},
    }


class PairedScorerTests(unittest.TestCase):
    def test_valid_manifest(self):
        self.assertEqual([], scorer.validate(fixture()))

    def test_paired_delta_calculated_on_normalized_scores(self):
        result = scorer.score(fixture())
        self.assertEqual(2, result["paired_scored_count"])
        self.assertAlmostEqual(0.0, result["paired_mean_delta_fraction"])
        self.assertAlmostEqual(0.75, result["baseline_mean_fraction_paired"])
        self.assertAlmostEqual(0.75, result["candidate_mean_fraction_paired"])

    def test_missing_and_failed_responses_counted_but_not_paired(self):
        result = scorer.score(fixture())
        self.assertEqual({"baseline": 1, "candidate": 0}, result["missing_or_unscored"])
        self.assertEqual({"baseline": 1, "candidate": 0}, result["failed_responses"])

    def test_dataset_hash_required(self):
        data = fixture()
        data["dataset_sha256"] = "invalid"
        self.assertTrue(any("SHA-256" in e for e in scorer.validate(data)))

    def test_paired_case_requires_same_max_score_in_both_arms(self):
        data = fixture()
        data["candidate"]["responses"][0]["max_score"] = 5
        errors = scorer.validate(data)
        self.assertTrue(any("paired case A must use the same max_score" in e
                            for e in errors))

    def test_unpaired_cases_may_have_different_max_score(self):
        data = fixture()
        data["candidate"]["responses"][0]["max_score"] = 5
        data["candidate"]["responses"][0]["case_id"] = "CANDIDATE_ONLY"
        self.assertFalse(any("same max_score" in e for e in scorer.validate(data)))


    def test_non_string_status_values_are_rejected_without_crashing(self):
        for invalid_status in ([], {}, 1, True, None):
            with self.subTest(status=invalid_status):
                data = fixture()
                data["baseline"]["responses"][0]["status"] = invalid_status
                errors = scorer.validate(data)
                self.assertTrue(any(".status must be scored, failed, or missing" in e
                                    for e in errors))

    def test_duplicate_case_ids_rejected(self):
        data = fixture()
        data["baseline"]["responses"].append(data["baseline"]["responses"][0])
        self.assertTrue(any("duplicate case_id" in e for e in scorer.validate(data)))

    def test_case_ids_with_surrounding_whitespace_rejected(self):
        data = fixture()
        data["baseline"]["responses"][0]["case_id"] = "A "
        self.assertTrue(any("leading or trailing whitespace" in e
                            for e in scorer.validate(data)))

    def test_out_of_range_score_rejected(self):
        data = fixture()
        data["candidate"]["responses"][0]["score"] = 5
        self.assertTrue(any("0 <= score <= max_score" in e for e in scorer.validate(data)))

    def test_bool_is_not_valid_numeric_score(self):
        data = fixture()
        data["baseline"]["responses"][0]["score"] = True
        self.assertTrue(any("finite score/max_score" in e for e in scorer.validate(data)))

    def test_boolean_schema_version_rejected(self):
        data = fixture()
        data["schema_version"] = True
        self.assertTrue(any("integer 1" in e for e in scorer.validate(data)))

    def test_float_schema_version_rejected(self):
        data = fixture()
        data["schema_version"] = 1.0
        self.assertTrue(any("integer 1" in e for e in scorer.validate(data)))

    def test_one_paired_case_has_degenerate_interval(self):
        data = fixture()
        data["baseline"]["responses"] = data["baseline"]["responses"][:1]
        data["candidate"]["responses"] = data["candidate"]["responses"][:1]
        result = scorer.score(data)
        self.assertEqual(result["approximate_normal_95_percent_ci_delta"][0],
                         result["approximate_normal_95_percent_ci_delta"][1])

    def test_no_paired_cases_has_no_delta(self):
        data = fixture()
        data["baseline"]["responses"][0]["status"] = "failed"
        data["candidate"]["responses"][0]["status"] = "missing"
        data["baseline"]["responses"][1]["status"] = "missing"
        data["candidate"]["responses"][1]["status"] = "failed"
        result = scorer.score(data)
        self.assertEqual(0, result["paired_scored_count"])
        self.assertIsNone(result["paired_mean_delta_fraction"])
        self.assertIsNone(result["approximate_normal_95_percent_ci_delta"])

    def test_review_metadata_not_a_rating(self):
        result = scorer.score(fixture())
        self.assertTrue(result["independent_review_metadata_present"])
        self.assertIsNone(result["independent_rating"])
        self.assertEqual("not_decided", result["promotion_decision"])


    def test_unpaired_scored_cases_reported_separately(self):
        data = fixture()
        data["baseline"]["responses"].append({
            "case_id": "BASE_ONLY", "score": 4, "max_score": 4, "status": "scored"
        })
        data["candidate"]["responses"].append({
            "case_id": "CANDIDATE_ONLY", "score": 0, "max_score": 4, "status": "scored"
        })
        result = scorer.score(data)
        self.assertEqual({"baseline_only": 1, "candidate_only": 2},
                         result["unpaired_scored_cases"])
        self.assertEqual(2, result["paired_scored_count"])
        self.assertEqual(5, result["union_case_count"])

    def test_report_hash_stable(self):
        result = scorer.score(fixture())
        self.assertEqual(scorer.canonical_sha256(result), scorer.canonical_sha256(json.loads(json.dumps(result))))

    def test_cli_emits_parseable_json_with_real_newline(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.json"
            input_path.write_text(json.dumps(fixture()), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(input_path)],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(0, result.returncode, result.stderr)
        report_text = result.stdout.split("\nScope:", 1)[0]
        report = json.loads(report_text)
        self.assertEqual("not_decided", report["promotion_decision"])
        self.assertIn("\nScope:", result.stdout)

    def test_cli_validation_errors_are_separate_lines(self):
        data = fixture()
        data["schema_version"] = True
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.json"
            input_path.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(input_path)],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(1, result.returncode)
        self.assertIn("ERROR: schema_version must equal integer 1\n", result.stdout)
        self.assertNotIn("\\n", result.stdout)

    def test_malformed_status_and_duplicate_id_do_not_mask_pair_max_mismatch(self):
        data = fixture()
        data["baseline"]["responses"][0]["status"] = []
        data["baseline"]["responses"].append({"case_id": "A", "score": 1, "max_score": 4, "status": "scored"})
        data["baseline"]["responses"][1]["status"] = "scored"
        data["baseline"]["responses"][1]["score"] = 1
        data["baseline"]["responses"][1]["max_score"] = 4
        data["candidate"]["responses"][0]["max_score"] = 5
        data["candidate"]["responses"][0]["score"] = 3
        errors = scorer.validate(data)
        self.assertTrue(any(".status must be scored" in e for e in errors))
        self.assertTrue(any("duplicate case_id A" in e for e in errors))
        self.assertTrue(any("paired case A must use the same max_score" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
