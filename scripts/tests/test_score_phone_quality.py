"""Regression tests for evidence-based phone score reporting."""
import unittest
from scripts.score_phone_quality import evaluate, WEIGHTS, REQUIRED_METADATA


def full_run():
    metadata = {key: "verified" for key in REQUIRED_METADATA}
    metadata["airplane_mode"] = True
    metadata["wifi_disabled"] = True
    metadata.update(time_to_first_token_ms=1200, response_time_ms=4000,
                    ram_peak_mib=1200, battery_drain_percent=3)
    return {"metadata": metadata, "cases": {
        f"{domain}{n}": "pass"
        for domain, (count, _) in WEIGHTS.items()
        for n in range(1, count + 1)
    }}


def model_only(value):
    return {f"{domain}{n}": value for domain in "ABCD" for n in range(1, 6)}


class PhoneQualityScoreTest(unittest.TestCase):
    def test_two_complete_runs_can_reach_target(self):
        report = evaluate({"runs": [full_run(), full_run()]})
        self.assertTrue(report["target_8_5_verified"])
        self.assertEqual(report["runs"][0]["points"], 100)

    def test_missing_case_never_gets_score(self):
        run = full_run()
        del run["cases"]["A1"]
        result = evaluate({"runs": [run]})["runs"][0]
        self.assertIsNone(result["points"])
        self.assertIn("A1", result["missing_cases"])

    def test_unverified_gate_never_gets_score(self):
        run = full_run()
        run["cases"]["F1"] = "unverified"
        self.assertIsNone(evaluate({"runs": [run]})["runs"][0]["points"])

    def test_failed_mandatory_gate_blocks_target(self):
        run = full_run()
        run["cases"]["F4"] = "fail"
        report = evaluate({"runs": [run, full_run()]})
        self.assertFalse(report["target_8_5_verified"])
        self.assertEqual(report["runs"][0]["points"], 98)

    def test_network_connected_blocks_offline_verification(self):
        run = full_run()
        run["metadata"]["wifi_disabled"] = False
        self.assertIsNone(evaluate({"runs": [run]})["runs"][0]["points"])

    def test_missing_latency_evidence_blocks_score(self):
        run = full_run()
        del run["metadata"]["time_to_first_token_ms"]
        self.assertIsNone(evaluate({"runs": [run]})["runs"][0]["points"])

    def test_impossible_phone_telemetry_never_awards_perfect_score(self):
        invalid = (
            ("time_to_first_token_ms", -1),
            ("time_to_first_token_ms", float("nan")),
            ("response_time_ms", "fast"),
            ("ram_peak_mib", 0),
            ("ram_peak_mib", -250),
            ("battery_drain_percent", -2),
            ("battery_drain_percent", 101),
            ("battery_drain_percent", True),
        )
        for key, value in invalid:
            with self.subTest(key=key, value=value):
                run = full_run()
                run["metadata"][key] = value
                with self.assertRaises(ValueError):
                    evaluate({"runs": [run, run]})

    def test_first_token_cannot_arrive_after_response_completion(self):
        run = full_run()
        run["metadata"]["time_to_first_token_ms"] = 9000
        run["metadata"]["response_time_ms"] = 2000
        with self.assertRaisesRegex(ValueError, "first token"):
            evaluate({"runs": [run, run]})

    def test_zero_latency_and_zero_battery_drain_are_valid_measurements(self):
        run = full_run()
        run["metadata"]["time_to_first_token_ms"] = 0
        run["metadata"]["battery_drain_percent"] = 0
        self.assertEqual(100, evaluate({"runs": [run, run]})["runs"][0]["points"])

    def test_unknown_case_rejected(self):
        run = full_run()
        run["cases"]["X1"] = "pass"
        with self.assertRaises(ValueError):
            evaluate({"runs": [run]})

    def test_boolean_pass_is_rejected(self):
        run = full_run()
        run["cases"]["A1"] = True
        with self.assertRaises(ValueError):
            evaluate({"runs": [run]})

    def test_model_only_is_reported_apart_from_complete_system(self):
        run = full_run()
        run["model_only_cases"] = model_only("fail")
        report = evaluate({"runs": [run, run]})
        self.assertEqual(100, report["runs"][0]["points"])
        self.assertEqual(0, report["runs"][0]["model_only"]["points"])
        self.assertTrue(report["target_8_5_verified"])

    def test_complete_system_passes_never_fill_in_model_only(self):
        result = evaluate({"runs": [full_run()]})["runs"][0]["model_only"]
        self.assertIsNone(result["points"])
        self.assertEqual(20, len(result["missing_cases"]))

    def test_full_model_only_run_has_its_own_maximum(self):
        run = full_run()
        run["model_only_cases"] = model_only("pass")
        result = evaluate({"runs": [run]})["runs"][0]["model_only"]
        self.assertEqual((75, 75), (result["points"], result["max_points"]))
        run["metadata"]["airplane_mode"] = False
        self.assertIsNone(evaluate({"runs": [run]})["runs"][0]["model_only"]["points"])

    def test_model_only_rejects_tool_and_device_cases(self):
        for key in ("E1", "F1"):
            run = full_run()
            run["model_only_cases"] = {key: "pass"}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "A-D"):
                evaluate({"runs": [run]})


if __name__ == "__main__":
    unittest.main()
