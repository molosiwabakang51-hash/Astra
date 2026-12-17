"""Small, dependency-free validator for Astra benchmark case manifests.

This checks protocol structure and dataset hygiene only. It does not run Qwen,
score answers, or claim an intelligence result. Usage:
    python evaluation/validate_benchmark_manifest.py evaluation/benchmark_cases.example.json
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REQUIRED_TOP_LEVEL = {"schema_version", "track", "dataset_id", "cases"}
REQUIRED_CASE_FIELDS = {"case_id", "domain", "split", "prompt", "scoring", "answer_key"}
ALLOWED_SPLITS = {"development", "held_out"}
ALLOWED_TRACKS = {
    "base_qwen3_1_7b",
    "optimized_model",
    "adaptive_inference",
    "complete_astra_engine",
    "physical_android",
}
ALLOWED_DOMAINS = {
    "reasoning",
    "instruction_adherence",
    "math_logic",
    "factuality_calibration",
    "multi_turn_coherence",
    "correction_recovery",
    "multilingual",
    "tutoring",
}


def validate(manifest: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest root must be a JSON object"]
    missing = REQUIRED_TOP_LEVEL - set(manifest)
    if missing:
        errors.append(f"missing top-level fields: {sorted(missing)}")
    if manifest.get("schema_version") != 1:
        errors.append("schema_version must equal 1")
    if manifest.get("track") not in ALLOWED_TRACKS:
        errors.append(f"track must be one of: {sorted(ALLOWED_TRACKS)}")
    if not isinstance(manifest.get("dataset_id"), str) or not manifest.get("dataset_id", "").strip():
        errors.append("dataset_id must be a non-empty string")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        errors.append("cases must be a non-empty array")
        return errors

    ids: set[str] = set()
    held_out = 0
    for index, case in enumerate(cases):
        prefix = f"cases[{index}]"
        if not isinstance(case, dict):
            errors.append(f"{prefix} must be an object")
            continue
        missing_case = REQUIRED_CASE_FIELDS - set(case)
        if missing_case:
            errors.append(f"{prefix} missing fields: {sorted(missing_case)}")
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            errors.append(f"{prefix}.case_id must be a non-empty string")
        elif case_id in ids:
            errors.append(f"duplicate case_id: {case_id}")
        else:
            ids.add(case_id)
        if case.get("domain") not in ALLOWED_DOMAINS:
            errors.append(f"{prefix}.domain is invalid")
        split = case.get("split")
        if split not in ALLOWED_SPLITS:
            errors.append(f"{prefix}.split must be development or held_out")
        elif split == "held_out":
            held_out += 1
        if not isinstance(case.get("prompt"), str) or not case.get("prompt", "").strip():
            errors.append(f"{prefix}.prompt must be a non-empty string")
        if not isinstance(case.get("scoring"), dict) or not case.get("scoring"):
            errors.append(f"{prefix}.scoring must be a non-empty object")
        if "answer_key" not in case:
            errors.append(f"{prefix}.answer_key is required (use null only for rubric-scored tasks)")
    if held_out == 0:
        errors.append("at least one held_out case is required")
    return errors


def canonical_sha256(manifest: Any) -> str:
    payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {Path(sys.argv[0]).name} MANIFEST.json", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read valid JSON manifest: {exc}", file=sys.stderr)
        return 2
    errors = validate(manifest)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print(f"PASS: {len(manifest['cases'])} cases; "
          f"{sum(c['split'] == 'held_out' for c in manifest['cases'])} held out")
    print(f"Manifest SHA-256: {canonical_sha256(manifest)}")
    print("Scope: schema/dataset hygiene only; no model evaluation or intelligence score.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
