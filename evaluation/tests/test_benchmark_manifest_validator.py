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
    for i in range(120):
        manifest["cases"].append({
            "case_id": f"STRICT-{i:03}",
            "domain": "reasoning",
            "split": "held_out" if i < 30 else "development",
            "prompt": f"Placeholder prompt {i}; replace with independently authored task.",
            "scoring": {"type": "rubric", "max_points": 4},
            "answer_key": None,
        })
    manifest["dialogues"] = [
        {"dialogue_id": f"D-{i:02}", "turns": [f"placeholder turn {j}" for j in range(5)]}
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


if __name__ == "__main__":
    unittest.main()
