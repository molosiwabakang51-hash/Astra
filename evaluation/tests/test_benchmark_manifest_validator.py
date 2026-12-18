import importlib.util
import json
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "validate_benchmark_manifest.py"
SPEC = importlib.util.spec_from_file_location("manifest_validator", SCRIPT)
validator = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(validator)

EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[1] / "benchmark_cases.example.json")
    .read_text(encoding="utf-8")
)


def strict_fixture():
    manifest = json.loads(json.dumps(EXAMPLE))
    manifest["cases"] = []
    domains = sorted(validator.ALLOWED_DOMAINS)
    for i in range(120):
        domain = domains[i % len(domains)]
        domain_index = i // len(domains)
        manifest["cases"].append({
            "case_id": f"STRICT-{i:03}",
            "domain": domain,
            "split": "held_out" if domain_index < 4 else "development",
            "prompt": f"Evaluate this reasoning problem carefully and state the answer for item {i}.",
            "scoring": {"type": "rubric", "max_points": 4},
            "answer_key": {"criteria": [f"Criterion {i}: independently authored and answerable task-specific requirement."]},
        })
    manifest["dialogues"] = [
        {
            "dialogue_id": f"D-{i:02}",
            "split": "held_out" if (i * 5) // len(domains) < 4 else "development",
            "case_ids": [f"STRICT-{i * 5:03}"],
            "turns": [f"Dialogue {i}, turn {j}: continue discussing a reasoning question." for j in range(5)],
        }
        for i in range(24)
    ]
    return manifest


class ManifestValidatorTests(unittest.TestCase):
    def test_example_manifest_is_structurally_valid(self):
        self.assertEqual([], validator.validate(EXAMPLE))

    def test_duplicate_case_ids_are_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["cases"][1]["case_id"] = manifest["cases"][0]["case_id"]
        self.assertTrue(any("duplicate case_id" in e for e in validator.validate(manifest)))

    def test_duplicate_prompts_ignoring_case_and_whitespace_are_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["cases"][1]["prompt"] = "  " + manifest["cases"][0]["prompt"].upper() + "  "
        self.assertTrue(any("duplicates normalized prompt" in e for e in validator.validate(manifest)))

    def test_invalid_track_is_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["track"] = "cloud_fallback"
        self.assertTrue(any("track must be one of" in e for e in validator.validate(manifest)))

    def test_missing_held_out_split_is_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        for case in manifest["cases"]:
            case["split"] = "development"
        self.assertTrue(any("at least one held_out" in e for e in validator.validate(manifest)))

    def test_missing_prompt_is_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["cases"][0]["prompt"] = " "
        self.assertTrue(any("prompt must be a non-empty string" in e for e in validator.validate(manifest)))

    def test_canonical_hash_is_stable(self):
        self.assertEqual(
            validator.canonical_sha256(EXAMPLE),
            validator.canonical_sha256(json.loads(json.dumps(EXAMPLE))),
        )

    def test_strict_fixture_meets_proposed_minimums(self):
        self.assertEqual([], validator.validate(strict_fixture(), strict=True))

    def test_strict_mode_rejects_small_example(self):
        self.assertTrue(any("requires at least 120 cases" in e for e in validator.validate(EXAMPLE, strict=True)))

    def test_strict_mode_rejects_insufficient_dialogues(self):
        manifest = strict_fixture()
        manifest["dialogues"] = manifest["dialogues"][:23]
        self.assertTrue(any("requires 24 dialogues" in e for e in validator.validate(manifest, strict=True)))

    def test_strict_mode_rejects_missing_rubric_criteria(self):
        manifest = strict_fixture()
        manifest["cases"][0]["answer_key"] = None
        self.assertTrue(any("requires non-empty rubric criteria" in e
                            for e in validator.validate(manifest, strict=True)))

    def test_strict_mode_rejects_placeholder_answer_key(self):
        manifest = strict_fixture()
        manifest["cases"][0]["answer_key"] = {"criteria": ["REPLACE_WITH_REAL_SCORING_KEY"]}
        self.assertTrue(any("answer_key contains a placeholder marker" in e
                            for e in validator.validate(manifest, strict=True)))

    def test_strict_mode_rejects_domain_concentration(self):
        manifest = strict_fixture()
        for case in manifest["cases"]:
            case["domain"] = "reasoning"
        errors = validator.validate(manifest, strict=True)
        self.assertTrue(any("requires at least 8 cases in domain" in e for e in errors))
        self.assertTrue(any("requires at least 2 held_out cases in domain" in e for e in errors))

    def test_strict_mode_rejects_placeholder_prompts_and_dialogue_turns(self):
        manifest = strict_fixture()
        manifest["cases"][0]["prompt"] = "TODO: replace with a real task"
        manifest["dialogues"][0]["turns"][0] = "placeholder dialogue turn"
        errors = validator.validate(manifest, strict=True)
        self.assertTrue(any("prompt contains a placeholder marker" in e for e in errors))
        self.assertTrue(any("turns contain a placeholder marker" in e for e in errors))

    def test_strict_dialogue_rejects_unknown_case_reference(self):
        manifest = strict_fixture()
        manifest["dialogues"][0]["case_ids"] = ["MISSING-CASE"]
        self.assertTrue(any("references unknown case_id" in e
                            for e in validator.validate(manifest, strict=True)))

    def test_strict_dialogue_rejects_duplicate_case_references(self):
        manifest = strict_fixture()
        ref = manifest["dialogues"][0]["case_ids"][0]
        manifest["dialogues"][0]["case_ids"] = [ref, ref]
        self.assertTrue(any("duplicate reference" in e
                            for e in validator.validate(manifest, strict=True)))

    def test_strict_dialogue_rejects_split_mismatch(self):
        manifest = strict_fixture()
        manifest["dialogues"][0]["split"] = "development"
        self.assertTrue(any("split does not match referenced case split" in e
                            for e in validator.validate(manifest, strict=True)))

    def test_strict_dialogue_rejects_mixed_split_references(self):
        manifest = strict_fixture()
        manifest["dialogues"][0]["case_ids"] = ["STRICT-000", "STRICT-035"]
        self.assertTrue(any("must not mix development and held_out" in e
                            for e in validator.validate(manifest, strict=True)))

    def test_strict_mode_rejects_duplicate_dialogue_sequences(self):
        manifest = strict_fixture()
        manifest["dialogues"][1]["turns"] = list(manifest["dialogues"][0]["turns"])
        self.assertTrue(any("duplicates normalized turn sequence" in e
                            for e in validator.validate(manifest, strict=True)))

    def test_placeholder_detection_uses_word_boundaries(self):
        for legitimate_text in (
            "The student obtained the answer after checking the work.",
            "Discuss the methodology and document its assumptions.",
            "A prompt asks whether a placeholder concept is useful in software design.",
        ):
            with self.subTest(text=legitimate_text):
                self.assertFalse(validator.contains_placeholder_marker(legitimate_text))
        for marker_text in ("TODO: author a real task", "TBD", "lorem ipsum", "replace with a verified question"):
            with self.subTest(text=marker_text):
                self.assertTrue(validator.contains_placeholder_marker(marker_text))

    def test_boolean_schema_version_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["schema_version"] = True
        self.assertTrue(any("integer 1" in e for e in validator.validate(manifest)))

    def test_float_schema_version_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["schema_version"] = 1.0
        self.assertTrue(any("integer 1" in e for e in validator.validate(manifest)))

    def test_non_string_domain_and_split_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["cases"][0]["domain"] = []
        manifest["cases"][1]["split"] = True
        errors = validator.validate(manifest)
        self.assertTrue(any("domain is invalid" in e for e in errors))
        self.assertTrue(any("split must be development or held_out" in e for e in errors))

    def test_scoring_requires_known_type_and_positive_integer_max(self):
        for scoring in (
            {"type": "unknown", "max_points": 4},
            {"type": "rubric", "max_points": True},
            {"type": "exact_match", "max_points": 0},
            {"type": "rubric", "max_points": 4.0},
        ):
            with self.subTest(scoring=scoring):
                manifest = json.loads(json.dumps(EXAMPLE))
                manifest["cases"][0]["scoring"] = scoring
                self.assertTrue(any("positive integer max_points" in e
                                    for e in validator.validate(manifest)))

    def test_exact_match_requires_scalar_answer_key(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["cases"][2]["answer_key"] = {"wrong": "shape"}
        self.assertTrue(any("scalar for exact_match" in e for e in validator.validate(manifest)))

    def test_case_ids_trimmed_and_unique(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["cases"][0]["case_id"] = "EX-001 "
        self.assertTrue(any("leading or trailing whitespace" in e
                            for e in validator.validate(manifest)))

    def test_non_string_track_rejected(self):
        manifest = json.loads(json.dumps(EXAMPLE))
        manifest["track"] = []
        self.assertTrue(any("track must be one of" in e for e in validator.validate(manifest)))


if __name__ == "__main__":
    unittest.main()
