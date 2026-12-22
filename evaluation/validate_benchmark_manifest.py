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

PLACEHOLDER_PATTERN = re.compile(r"\b(?:todo|tbd)\b|\bplaceholder(?:\s+(?:prompt|task|turn|example|text|data|answer|question|dialogue)|\s*:)|\breplace[\s_]+with|\blorem\s+ipsum\b", re.IGNORECASE)


def contains_placeholder_marker(text: str) -> bool:
    return PLACEHOLDER_PATTERN.search(text) is not None


def normalize_text(text: str) -> str:
    """Normalize case and whitespace for conservative exact-duplicate detection."""
    return " ".join(text.casefold().split())


def contains_placeholder_value(value: Any) -> bool:
    """Detect obvious template markers recursively in answer/rubric data."""
    if isinstance(value, str):
        return contains_placeholder_marker(value)
    if isinstance(value, dict):
        return any(contains_placeholder_value(item) for item in value.values())
    if isinstance(value, list):
        return any(contains_placeholder_value(item) for item in value)
    return False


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
    normalized_prompts: dict[str, int] = {}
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
        prompt = case.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            errors.append(f"{prefix}.prompt must be a non-empty string")
        else:
            normalized = normalize_text(prompt)
            previous = normalized_prompts.get(normalized)
            if previous is not None:
                errors.append(f"{prefix}.prompt duplicates normalized prompt in cases[{previous}]")
            else:
                normalized_prompts[normalized] = index
        scoring = case.get("scoring")
        if (not isinstance(scoring, dict) or not scoring
                or not isinstance(scoring.get("type"), str)
                or scoring.get("type") not in {"rubric", "exact_match"}
                or isinstance(scoring.get("max_points"), bool)
                or not isinstance(scoring.get("max_points"), int)
                or scoring.get("max_points") <= 0):
            errors.append(f"{prefix}.scoring must have type rubric/exact_match and positive integer max_points")
        if "answer_key" not in case:
            errors.append(f"{prefix}.answer_key is required (use null only for rubric-scored tasks)")
        elif isinstance(scoring, dict) and scoring.get("type") == "exact_match" and not isinstance(case.get("answer_key"), (str, int, float, bool)):
            errors.append(f"{prefix}.answer_key must be a scalar for exact_match scoring")
        elif isinstance(scoring, dict) and scoring.get("type") == "rubric" and case.get("answer_key") is not None and not isinstance(case.get("answer_key"), (str, dict, list)):
            errors.append(f"{prefix}.answer_key must be null or rubric criteria")

    if held_out == 0:
        errors.append("at least one held_out case is required")
    if strict:
        for index, case in enumerate(cases):
            if not isinstance(case, dict):
                continue
            prompt = case.get("prompt")
            if isinstance(prompt, str) and contains_placeholder_marker(prompt):
                errors.append(f"cases[{index}].prompt contains a placeholder marker")
            scoring = case.get("scoring")
            answer_key = case.get("answer_key")
            if isinstance(scoring, dict) and scoring.get("type") == "rubric":
                if not isinstance(answer_key, (str, dict, list)) or not answer_key:
                    errors.append(f"cases[{index}].answer_key requires non-empty rubric criteria in strict mode")
                elif contains_placeholder_value(answer_key):
                    errors.append(f"cases[{index}].answer_key contains a placeholder marker")
            elif isinstance(scoring, dict) and scoring.get("type") == "exact_match":
                if answer_key is None or contains_placeholder_value(answer_key):
                    errors.append(f"cases[{index}].answer_key must contain a real expected answer in strict mode")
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
            dialogue_sequences: dict[tuple[str, ...], int] = {}
            for index, dialogue in enumerate(dialogues):
                if not isinstance(dialogue, dict):
                    errors.append(f"dialogues[{index}] must be an object")
                    continue
                dialogue_id = dialogue.get("dialogue_id")
                turns = dialogue.get("turns")
                if not isinstance(dialogue_id, str) or not dialogue_id.strip():
                    errors.append(f"dialogues[{index}].dialogue_id must be non-empty")
                elif dialogue_id != dialogue_id.strip():
                    errors.append(f"dialogues[{index}].dialogue_id must not have leading or trailing whitespace")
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
                else:
                    normalized_turns = tuple(normalize_text(turn) for turn in turns)
                    previous = dialogue_sequences.get(normalized_turns)
                    if previous is not None:
                        errors.append(f"dialogues[{index}] duplicates normalized turn sequence in dialogues[{previous}]")
                    else:
                        dialogue_sequences[normalized_turns] = index
                    if len(turns) >= 5:
                        qualifying += 1
                if strict:
                    case_refs = dialogue.get("case_ids")
                    dialogue_split = dialogue.get("split")
                    if not isinstance(dialogue_split, str) or dialogue_split not in ALLOWED_SPLITS:
                        errors.append(f"dialogues[{index}].split must be development or held_out in strict mode")
                    if not isinstance(case_refs, list) or not case_refs:
                        errors.append(f"dialogues[{index}].case_ids must be a non-empty case-ID list in strict mode")
                    else:
                        seen_refs: set[str] = set()
                        referenced_splits: set[str] = set()
                        for ref_index, case_ref in enumerate(case_refs):
                            if not isinstance(case_ref, str) or not case_ref.strip():
                                errors.append(f"dialogues[{index}].case_ids[{ref_index}] must be a non-empty string")
                                continue
                            if case_ref in seen_refs:
                                errors.append(f"dialogues[{index}].case_ids contains duplicate reference: {case_ref}")
                                continue
                            seen_refs.add(case_ref)
                            if case_ref not in ids:
                                errors.append(f"dialogues[{index}].case_ids references unknown case_id: {case_ref}")
                                continue
                            matched = next((item for item in cases if isinstance(item, dict) and item.get("case_id") == case_ref), None)
                            if matched is not None and matched.get("split") in ALLOWED_SPLITS:
                                referenced_splits.add(matched["split"])
                        if len(referenced_splits) > 1:
                            errors.append(f"dialogues[{index}].case_ids must not mix development and held_out cases")
                        if dialogue_split in ALLOWED_SPLITS and referenced_splits and dialogue_split not in referenced_splits:
                            errors.append(f"dialogues[{index}].split does not match referenced case split")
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
