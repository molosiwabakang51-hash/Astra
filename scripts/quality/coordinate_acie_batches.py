#!/usr/bin/env python3
"""Validate the canonical ACIE work queue; emit a read-only next-task plan.

No network, model inference, branch mutation, automatic acceptance or scoring.
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ID_RE = re.compile(r"^- \[([ xX])\] (ACIE-\d{3}) (.+)$", re.MULTILINE)
OWNERS = frozenset("ABCD")
WORKSTREAMS = frozenset("ABCDEFG")
# Existing automation owner IDs and stable task IDs stay unchanged. Seven
# strategic workstreams are a disjoint operational view, not new scheduled jobs.
STREAM_BY_TASK = {"A-neural-reasoning":"A","A-neural-adaptation":"A",
    "B-semantics":"B","B-control-reasoning":"B","B-tools":"B","B-conversation":"B",
    "B-memory":"C","B-knowledge":"C","C-native-runtime":"D","C-physical-runtime":"D",
    "B-verification":"E","D-domain-validation":"F","D-evaluation":"F","D-physical-acceptance":"F"}
STATUSES = {"queued", "active", "blocked", "done"}
EXPECTED = {f"ACIE-{i:03}" for i in range(1, 120)}


def read_canonical(markdown):
    rows = {}
    for mark, key, title in ID_RE.findall(markdown):
        if key in rows:
            raise ValueError(f"duplicate canonical ID: {key}")
        rows[key] = {"title": title, "engineering_checked": mark.lower() == "x"}
    if set(rows) != EXPECTED:
        raise ValueError(f"canonical coverage mismatch: missing={sorted(EXPECTED - set(rows))}, extra={sorted(set(rows) - EXPECTED)}")
    return rows


def validate(queue, canonical):
    if queue.get("schema_version") != 1 or queue.get("canonical_source") != "docs/acie-session-checklist.md":
        raise ValueError("unsupported queue schema or canonical source")
    tasks = {}
    assignment = {}
    for task in queue["tasks"]:
        key = task["id"]
        if not isinstance(key, str) or not re.fullmatch(r"[A-D]-[a-z][a-z0-9-]*", key) or key in tasks:
            raise ValueError(f"duplicate or invalid task ID: {key}")
        owner = task["owner"]
        if owner not in OWNERS or not key.startswith(owner + "-"):
            raise ValueError(f"invalid task owner: {key}")
        if type(task["priority"]) is not int or task["priority"] not in (0, 1, 2):
            raise ValueError(f"invalid priority: {key}")
        if task["status"] not in STATUSES:
            raise ValueError(f"invalid status: {key}")
        for field in ("objective", "continuation"):
            if not isinstance(task[field], str) or not task[field].strip():
                raise ValueError(f"missing {field}: {key}")
        for field in ("requirements", "dependencies", "evidence"):
            if not isinstance(task[field], list) or any(not isinstance(item, str) or not item.strip() for item in task[field]):
                raise ValueError(f"invalid {field}: {key}")
            if len(set(task[field])) != len(task[field]):
                raise ValueError(f"duplicate {field}: {key}")
        if not task["requirements"]:
            raise ValueError(f"empty requirement scope: {key}")
        if task["status"] in {"active", "blocked", "done"} and not task["evidence"]:
            raise ValueError(f"state requires evidence or blocker reference: {key}")
        for req in task["requirements"]:
            if req not in canonical or req in assignment:
                raise ValueError(f"unknown or multiply assigned requirement: {req}")
            assignment[req] = key
        tasks[key] = task
    if set(assignment) != set(canonical):
        raise ValueError(f"unassigned requirements: {sorted(set(canonical) - set(assignment))}")
    for key, task in tasks.items():
        for dep in task["dependencies"]:
            if dep not in tasks or dep == key:
                raise ValueError(f"invalid dependency: {key} -> {dep}")
    visiting, visited = set(), set()

    def visit(key):
        if key in visiting:
            raise ValueError(f"dependency cycle at {key}")
        if key in visited:
            return
        visiting.add(key)
        for dep in tasks[key]["dependencies"]:
            visit(dep)
        visiting.remove(key)
        visited.add(key)

    for key in tasks:
        visit(key)
    # Structural cycle errors take precedence over readiness errors. Both
    # constraints remain mandatory; never classify cyclic work as ready.
    for key, task in tasks.items():
        for dep in task["dependencies"]:
            if task["status"] in {"active", "done"} and tasks[dep]["status"] != "done":
                raise ValueError(f"unfinished dependency for {key}: {dep}")
    return tasks


def plan(queue, canonical, owner, workstream=None):
    if owner not in OWNERS | {"E"}:
        raise ValueError("unknown owner")
    tasks = validate(queue, canonical)
    if workstream is not None and (workstream not in WORKSTREAMS or owner != "E"):
        raise ValueError("workstream selection requires integration-owner view")
    if set(tasks) != set(STREAM_BY_TASK):
        raise ValueError("strategic workstream mapping requires reconciliation")
    selected = []
    for key, task in tasks.items():
        if owner != "E" and task["owner"] != owner:
            continue
        stream = STREAM_BY_TASK[key]
        if workstream not in (None, "G", stream):
            continue
        waiting = [d for d in task["dependencies"] if tasks[d]["status"] != "done"]
        state = task["status"]
        if state == "queued":
            state = "dependency_wait" if waiting else "ready"
        selected.append({
            "id": key, "owner": task["owner"], "workstream": stream, "priority": task["priority"],
            "state": state, "waiting_for": waiting,
            "scope_count": len(task["requirements"]),
            "engineering_checked_in_scope": sum(canonical[r]["engineering_checked"] for r in task["requirements"]),
            "requirements": task["requirements"],
            "objective": task["objective"], "continuation": task["continuation"],
            "evidence": task["evidence"],
        })
    rank = {"active": 0, "ready": 1, "blocked": 2, "dependency_wait": 3, "done": 4}
    selected.sort(key=lambda x: (rank[x["state"]], x["priority"], x["id"]))
    return {
        "owner": owner, "workstream": workstream, "canonical_count": len(canonical),
        "workstream_note": "G is coordination across A-F; existing automation owner E is retained. No duplicate task ownership or additional scheduling.",
        "engineering_checked": sum(r["engineering_checked"] for r in canonical.values()),
        "formal_acceptance": "not inferred from this ledger",
        "note": "Task scope and dependency handoff are not completed capability or acceptance. Review live branches, PRs and artifacts before acting.",
        "tasks": selected,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", choices=list("ABCDE"), default="E")
    parser.add_argument("--workstream", choices=list("ABCDEFG"), help="Seven-workstream operational view; use with default integration owner E")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    try:
        canonical = read_canonical((args.root / "docs/acie-session-checklist.md").read_text(encoding="utf-8"))
        queue = json.loads((args.root / "engineering/task_queue.json").read_text(encoding="utf-8"))
        print(json.dumps(plan(queue, canonical, args.owner, args.workstream), indent=2))
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(2, f"coordination validation failed: {error}\n")


if __name__ == "__main__":
    main()
