"""Score paired benchmark outputs without model-based judging."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any


def _validate_arm(arm: Any, name: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(arm, dict):
        return [f"{name} must be an object"]
    if not isinstance(arm.get("track"), str) or not arm["track"].strip():
        errors.append(f"{name}.track must be a non-empty string")
    if not isinstance(arm.get("run_id"), str) or not arm["run_id"].strip():
        errors.append(f"{name}.run_id must be a non-empty string")
    responses = arm.get("responses")
    if not isinstance(responses, list) or not responses:
        errors.append(f"{name}.responses must be a non-empty array")
        return errors
    seen: set[str] = set()
    for i, response in enumerate(responses):
        prefix = f"{name}.responses[{i}]"
        if not isinstance(response, dict):
            errors.append(f"{prefix} must be an object")
            continue
        case_id = response.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            errors.append(f"{prefix}.case_id must be non-empty")
        elif case_id != case_id.strip():
            errors.append(f"{prefix}.case_id must not have leading or trailing whitespace")
        elif case_id in seen:
            errors.append(f"{name} has duplicate case_id {case_id}")
        else:
            seen.add(case_id)
        status = response.get("status")
        if not isinstance(status, str) or status not in {"scored", "failed", "missing"}:
            errors.append(f"{prefix}.status must be scored, failed, or missing")
        if status == "scored":
            score, maximum = response.get("score"), response.get("max_score")
            if (isinstance(score, bool) or not isinstance(score, (int, float))
                    or isinstance(maximum, bool) or not isinstance(maximum, (int, float))
                    or not math.isfinite(score) or not math.isfinite(maximum)
                    or maximum <= 0 or score < 0 or score > maximum):
                errors.append(f"{prefix} needs finite score/max_score with 0 <= score <= max_score and max_score > 0")
    return errors


def validate(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["root must be an object"]
    errors = []
    schema_version = data.get("schema_version")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != 1:
        errors.append("schema_version must equal integer 1")
    digest = data.get("dataset_sha256")
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest.lower()):
        errors.append("dataset_sha256 must be a 64-character hexadecimal SHA-256")
    errors.extend(_validate_arm(data.get("baseline"), "baseline"))
    errors.extend(_validate_arm(data.get("candidate"), "candidate"))
    baseline, candidate = data.get("baseline"), data.get("candidate")
    if (isinstance(baseline, dict) and isinstance(candidate, dict)
            and isinstance(baseline.get("responses"), list)
            and isinstance(candidate.get("responses"), list)):
        # Cross-check only valid, unique response IDs; malformed rows must not
        # mask a paired-rubric mismatch or trigger a secondary exception.
        baseline_scored, candidate_scored = {}, {}
        for arm, destination in ((baseline, baseline_scored), (candidate, candidate_scored)):
            seen_ids = set()
            for response in arm["responses"]:
                if not isinstance(response, dict):
                    continue
                case_id, status = response.get("case_id"), response.get("status")
                if (not isinstance(case_id, str) or not case_id.strip()
                        or case_id != case_id.strip() or case_id in seen_ids):
                    continue
                seen_ids.add(case_id)
                if status != "scored":
                    continue
                maximum = response.get("max_score")
                if (isinstance(maximum, bool) or not isinstance(maximum, (int, float))
                        or not math.isfinite(maximum) or maximum <= 0):
                    continue
                destination[case_id] = maximum
        for case_id in baseline_scored.keys() & candidate_scored.keys():
            if baseline_scored[case_id] != candidate_scored[case_id]:
                errors.append(
                    f"paired case {case_id} must use the same max_score in baseline and candidate"
                )
    review = data.get("independent_review")
    if not isinstance(review, dict):
        errors.append("independent_review must be an object")
    else:
        raters = review.get("human_raters")
        if isinstance(raters, bool) or not isinstance(raters, int) or raters < 0:
            errors.append("independent_review.human_raters must be a non-negative integer")
        for key in ("blind", "adjudicated"):
            if not isinstance(review.get(key), bool):
                errors.append(f"independent_review.{key} must be boolean")
    return errors


def score(data: dict[str, Any]) -> dict[str, Any]:
    arms = {name: {r["case_id"]: r for r in data[name]["responses"]}
            for name in ("baseline", "candidate")}
    ids = sorted(set(arms["baseline"]) | set(arms["candidate"]))
    paired: list[tuple[float, float]] = []
    missing = {"baseline": 0, "candidate": 0}
    failures = {"baseline": 0, "candidate": 0}
    unpaired = {"baseline_only": 0, "candidate_only": 0}
    for case_id in ids:
        values = []
        for name in ("baseline", "candidate"):
            item = arms[name].get(case_id)
            if item is None:
                missing[name] += 1
                values.append(None)
            elif item["status"] != "scored":
                missing[name] += 1
                if item["status"] == "failed":
                    failures[name] += 1
                values.append(None)
            else:
                values.append(item["score"] / item["max_score"])
        if all(v is not None for v in values):
            paired.append((values[0], values[1]))
        elif values[0] is not None and values[1] is None:
            unpaired["baseline_only"] += 1
        elif values[0] is None and values[1] is not None:
            unpaired["candidate_only"] += 1
    deltas = [candidate - baseline for baseline, candidate in paired]
    mean_delta = sum(deltas) / len(deltas) if deltas else None
    if len(deltas) > 1:
        variance = sum((d - mean_delta) ** 2 for d in deltas) / (len(deltas) - 1)
        standard_error = math.sqrt(variance / len(deltas))
        ci = [mean_delta - 1.96 * standard_error, mean_delta + 1.96 * standard_error]
    elif len(deltas) == 1:
        ci = [mean_delta, mean_delta]
    else:
        ci = None
    baseline_mean = sum(a for a, _ in paired) / len(paired) if paired else None
    candidate_mean = sum(b for _, b in paired) / len(paired) if paired else None
    review = data["independent_review"]
    return {
        "dataset_sha256": data["dataset_sha256"],
        "baseline_track": data["baseline"]["track"],
        "candidate_track": data["candidate"]["track"],
        "baseline_run_id": data["baseline"]["run_id"],
        "candidate_run_id": data["candidate"]["run_id"],
        "union_case_count": len(ids),
        "paired_scored_count": len(paired),
        "baseline_mean_fraction_paired": baseline_mean,
        "candidate_mean_fraction_paired": candidate_mean,
        "paired_mean_delta_fraction": mean_delta,
        "approximate_normal_95_percent_ci_delta": ci,
        "missing_or_unscored": missing,
        "failed_responses": failures,
        "unpaired_scored_cases": unpaired,
        "independent_review_metadata_present": (
            review["human_raters"] >= 2 and review["blind"] and review["adjudicated"]
        ),
        "independent_rating": None,
        "promotion_decision": "not_decided",
        "limitations": [
            "Scores are supplied by answer-key checks or human raters; this tool does not judge response quality.",
            "The approximate normal confidence interval may be unreliable for small samples or non-normal paired deltas.",
            "No cases with a missing or failed response enter the paired mean; failures are counted and must be reviewed, not ignored.",
            "Human-review metadata is not proof that raters were actually independent or blinded.",
            "A percentage of points is not a validated 100-point intelligence rating."
        ]
    }


def canonical_sha256(report: dict[str, Any]) -> str:
    encoded = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and summarize paired benchmark scores; no model judging.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, help="Optional path for JSON report.")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: unable to read valid JSON: {exc}")
        return 2
    errors = validate(data)
    if errors:
        print("\n".join(f"ERROR: {error}" for error in errors))
        return 1
    report = score(data)
    report["report_sha256"] = canonical_sha256(report)
    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        try:
            args.output.write_text(rendered, encoding="utf-8")
        except OSError as exc:
            print(f"ERROR: unable to write report: {exc}")
            return 2
    print(rendered, end="")
    print("Scope: paired-score arithmetic and data validation only; no model judging or official intelligence rating.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
