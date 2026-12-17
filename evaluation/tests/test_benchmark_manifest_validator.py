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


if __name__ == "__main__":
    unittest.main()
