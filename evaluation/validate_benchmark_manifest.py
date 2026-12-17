"""Small, dependency-free validator for Astra benchmark case manifests.

Checks structure and dataset hygiene only; it does not run Qwen, score answers,
or claim an intelligence result.
Usage:
    python evaluation/validate_benchmark_manifest.py MANIFEST.json
    python evaluation/validate_benchmark_manifest.py MANIFEST.json --strict
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

REQUIRED_TOP_LEVEL = {"schema_version", "track", "dataset_id", "cases"}
REQUIRED_CASE_FIELDS = {"case_id", "domain", "split", "prompt", "scoring", "answer_key"}
ALLOWED_SPLITS = {"development", "held_out"}
ALLOWED_TRACKS = {
    "base_qwen3_1_7b", "optimized_model", "adaptive_inference",
    "complete_astra_engine", "physical_android",
}
ALLOWED_DOMAINS = {
    "reasoning", "instruction_adherence", "math_logic",
    "factuality_calibration", "multi_turn_coherence",
    "correction_recovery", "multilingual", "tutoring",
}

PLACEHOLDER_PATTERN = re.compile(r"\b(?:todo|tbd)\b|\bplaceholder(?:\s+(?:prompt|task|turn|example|text|data|answer|question|dialogue)|\s*:)|\breplace\s+with\b|\blorem\s+ipsum\b", re.IGNORECASE)


def contains_placeholder_marker(text: str) -> bool:
    return PLACEHOLDER_PATTERN.search(text) is not None


def validate(manifest: Any, strict: bool = False) -> list[str]:
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest root must be a JSON object"]
    missing = REQUIRED_TOP_LEVEL - set(manifest)
    if missing:
        errors.append(f"missing top-level fields: {sorted(missing)}")
    if isinstance(manifest.get("schema_version"), bool) or not isinstance(manifest.get("schema_version"), int) or manifest.get("schema_version") != 1:
        errors.append("schema_version must equal integer 1")
    if not isinstance(manifest.get("track"), str) or manifest.get("track") not in ALLOWED_TRACKS:
        errors.append(f"track must be one of: {sorted(ALLOWED_TRACKS)}")
    if not isinstance(manifest.get("dataset_id"), str) or not manifest.get("dataset_id", "").strip():
        errors.append("dataset_id must be a non-empty string")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        errors.append("cases must be a non-empty array")
        return errors

    ids: set[str] = set()
    held_out = 0
    domain_counts = {domain: 0 for domain in ALLOWED_DOMAINS}
    held_out_domain_counts = {domain: 0 for domain in ALLOWED_DOMAINS}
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
        elif case_id != case_id.strip():
            errors.append(f"{prefix}.case_id must not have leading or trailing whitespace")
        elif case_id in ids:
            errors.append(f"duplicate case_id: {case_id}")
        else:
            ids.add(case_id)
        domain = case.get("domain")
        if not isinstance(domain, str) or domain not in ALLOWED_DOMAINS:
            errors.append(f"{prefix}.domain is invalid")
        else:
            domain_counts[domain] += 1
        split = case.get("split")
        if not isinstance(split, str) or split not in ALLOWED_SPLITS:
            errors.append(f"{prefix}.split must be development or held_out")
        elif split == "held_out":
            held_out += 1
            if isinstance(domain, str) and domain in ALLOWED_DOMAINS:
                held_out_domain_counts[domain] += 1
        if not isinstance(case.get("prompt"), str) or not case.get("prompt", "").strip():
            errors.append(f"{prefix}.prompt must be a non-empty string")
        if (not isinstance(case.get("scoring"), dict) or not case.get("scoring")
                or not isinstance(case.get("scoring", {}).get("type"), str)
                or case.get("scoring", {}).get("type") not in {"rubric", "exact_match"}
                or isinstance(case.get("scoring", {}).get("max_points"), bool)
                or not isinstance(case.get("scoring", {}).get("max_points"), int)
                or case.get("scoring", {}).get("max_points") <= 0):
            errors.append(f"{prefix}.scoring must have type rubric/exact_match and positive integer max_points")
        if "answer_key" not in case:
            errors.append(f"{prefix}.answer_key is required (use null only for rubric-scored tasks)")
        elif case.get("scoring", {}).get("type") == "exact_match" and not isinstance(case.get("answer_key"), (str, int, float, bool)):
            errors.append(f"{prefix}.answer_key must be a scalar for exact_match scoring")
        elif case.get("scoring", {}).get("type") == "rubric" and case.get("answer_key") is not None and not isinstance(case.get("answer_key"), (str, dict, list)):
            errors.append(f"{prefix}.answer_key must be null or rubric criteria")

    if held_out == 0:
        errors.append("at least one held_out case is required")
    if strict:
        for index, case in enumerate(cases):
            if isinstance(case, dict) and isinstance(case.get("prompt"), str):
                prompt_lower = case["prompt"].lower()
                if contains_placeholder_marker(prompt_lower):
                    errors.append(f"cases[{index}].prompt contains a placeholder marker")
        if len(cases) < 120:
            errors.append(f"strict mode requires at least 120 cases; found {len(cases)}")
        for domain in sorted(ALLOWED_DOMAINS):
            if domain_counts[domain] < 8:
                errors.append(f"strict mode requires at least 8 cases in domain {domain}; found {domain_counts[domain]}")
            if held_out_domain_counts[domain] < 2:
                errors.append(f"strict mode requires at least 2 held_out cases in domain {domain}; found {held_out_domain_counts[domain]}")
        if held_out / len(cases) < 0.25:
            errors.append(f"strict mode requires at least 25% held_out; found {held_out}/{len(cases)}")
        dialogues = manifest.get("dialogues")
        if not isinstance(dialogues, list):
            errors.append("strict mode requires a dialogues array")
        else:
            qualifying = 0
            dialogue_ids: set[str] = set()
            for index, dialogue in enumerate(dialogues):
                if not isinstance(dialogue, dict):
                    errors.append(f"dialogues[{index}] must be an object")
                    continue
                dialogue_id = dialogue.get("dialogue_id")
                turns = dialogue.get("turns")
                if not isinstance(dialogue_id, str) or not dialogue_id.strip():
                    errors.append(f"dialogues[{index}].dialogue_id must be non-empty")
                elif dialogue_id in dialogue_ids:
                    errors.append(f"duplicate dialogue_id: {dialogue_id}")
                else:
                    dialogue_ids.add(dialogue_id)
                if not isinstance(turns, list) or any(
                    not isinstance(turn, str) or not turn.strip() for turn in (turns or [])
                ):
                    errors.append(f"dialogues[{index}].turns must be a list of non-empty strings")
                elif any(contains_placeholder_marker(turn) for turn in turns):
                    errors.append(f"dialogues[{index}].turns contain a placeholder marker")
                elif len(turns) >= 5:
                    qualifying += 1
            if qualifying < 24:
                errors.append(f"strict mode requires 24 dialogues with 5+ turns; found {qualifying}")
    return errors


def canonical_sha256(manifest: Any) -> str:
    payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Astra benchmark manifest structure (not model quality).")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--strict", action="store_true",
                        help="enforce proposed 120-case, per-domain coverage, 25%% held-out and 24×5-turn dialogue minimums")
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read valid JSON manifest: {exc}")
        return 2
    errors = validate(manifest, strict=args.strict)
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
