#!/usr/bin/env python3
"""Bounded, metadata-only engineering orchestration on trusted default branch."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

WORKFLOWS = {
    420365515: ("python", True),
    417923089: ("android", True),
    435999034: ("budget_experiment", False),
    436003010: ("logic_experiment", False),
}
SHA = re.compile(r"[0-9a-f]{40}\Z")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
ROOT = Path(__file__).resolve().parents[2]


class API:
    def __init__(self, repo, token):
        if not REPO.fullmatch(repo) or not token:
            raise ValueError("valid repository and GitHub token required")
        self.repo = repo
        self.token = token

    def request(self, path, query=None, method="GET"):
        # All paths are assembled from constants and validated numeric IDs.
        url = "https://api.github.com/repos/" + self.repo + "/" + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        req = urllib.request.Request(url, method=method, headers={
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "astra-orchestration",
        })
        with urllib.request.urlopen(req, timeout=20) as response:
            data = response.read(4_000_001)
            if len(data) > 4_000_000:
                raise ValueError("API response exceeds bound")
            return json.loads(data) if data else {}


def retry_eligible(run, repo, branch, sha):
    # No retries of experiments, deterministic failures, PRs, or old revisions.
    return (
        run.get("workflow_id") in WORKFLOWS
        and WORKFLOWS[run["workflow_id"]][1]
        and run.get("event") in {"push", "workflow_dispatch", "schedule"}
        and run.get("head_branch") == branch
        and run.get("head_sha") == sha
        and (run.get("head_repository") or {}).get("full_name") == repo
        and run.get("status") == "completed"
        and run.get("conclusion") in {"timed_out", "startup_failure"}
        and run.get("run_attempt") == 1
        and type(run.get("id")) is int and run["id"] > 0
    )


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


def artifact_exists(api, name):
    return any(a.get("name") == name and not a.get("expired", True)
               for a in api.request("actions/artifacts", {"name": name, "per_page": 10})
               .get("artifacts", []))


def artifact_manifest(api, run_id):
    # Metadata only: never download, unpack, execute or expose untrusted artifacts.
    if type(run_id) is not int or run_id <= 0:
        raise ValueError("invalid run ID")
    rows = api.request(f"actions/runs/{run_id}/artifacts", {"per_page": 30}).get("artifacts", [])
    return sorted([{"id": a.get("id"), "name": a.get("name"),
                    "size_bytes": a.get("size_in_bytes"), "digest": a.get("digest"),
                    "expired": a.get("expired")} for a in rows], key=lambda a: str(a["id"]))


def queue_snapshot(root, now):
    path = root / "engineering/task_queue.json"
    if not path.is_file():
        return {"available": False, "reason": "coordination queue not merged"}
    data = json.loads(path.read_text(encoding="utf-8"))
    tasks = data["tasks"]
    statuses = {t["id"]: t["status"] for t in tasks}
    ready = sorted(t["id"] for t in tasks if t["status"] == "queued"
                   and all(statuses.get(d) == "done" for d in t["dependencies"]))
    attention = []
    for t in tasks:
        if t["status"] not in {"active", "blocked"}:
            continue
        timestamp = t.get("updated_at")
        if not timestamp:
            attention.append({"id": t["id"], "reason": "missing activity timestamp"})
            continue
        try:
            updated = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if updated.tzinfo is None or updated > now + timedelta(minutes=5):
                raise ValueError("invalid activity timestamp")
            if now - updated > timedelta(hours=2):
                attention.append({"id": t["id"], "reason": "stalled >2h; owner review"})
        except (ValueError, TypeError, AttributeError):
            attention.append({"id": t["id"], "reason": "invalid activity timestamp"})
    return {"available": True, "count": len(tasks), "ready": ready,
            "status_counts": {s: sum(v == s for v in statuses.values())
                              for s in sorted(set(statuses.values()))},
            "attention": sorted(attention, key=lambda a: a["id"]),
            "queue_digest": canonical_hash(data)}


def inspect(api, repo, branch, sha, root, event_id=0):
    if not SHA.fullmatch(sha):
        raise ValueError("invalid revision")
    queue = queue_snapshot(root, datetime.now(timezone.utc))
    summary = []
    candidates = []
    for workflow_id, (label, _) in WORKFLOWS.items():
        runs = api.request(f"actions/workflows/{workflow_id}/runs",
                           {"per_page": 5}).get("workflow_runs", [])
        if event_id and not any(r.get("id") == event_id for r in runs):
            # Event metadata is handled separately below, never executed.
            pass
        for run in runs:
            if (run.get("head_repository") or {}).get("full_name") != repo:
                continue
            row = {k: run.get(k) for k in ("id", "head_sha", "head_branch",
                    "event", "status", "conclusion", "run_attempt", "updated_at")}
            row["workflow"] = label
            if run.get("status") == "completed" and label.endswith("experiment"):
                row["artifacts"] = artifact_manifest(api, run["id"])
            summary.append(row)
        # Retry only the newest matching run; never retry superseded attempts.
        main_runs = [r for r in runs if r.get("head_branch") == branch
                     and r.get("head_sha") == sha and
                     (r.get("head_repository") or {}).get("full_name") == repo]
        if main_runs and retry_eligible(main_runs[0], repo, branch, sha):
            candidates.append(main_runs[0]["id"])
    if event_id and not any(r["id"] == event_id for r in summary):
        run = api.request(f"actions/runs/{event_id}")
        if (run.get("head_repository") or {}).get("full_name") == repo and run.get("workflow_id") in WORKFLOWS:
            label = WORKFLOWS[run["workflow_id"]][0]
            row = {k: run.get(k) for k in ("id", "head_sha", "head_branch",
                    "event", "status", "conclusion", "run_attempt", "updated_at")}
            row["workflow"] = label
            if run.get("status") == "completed" and label.endswith("experiment"):
                row["artifacts"] = artifact_manifest(api, run["id"])
            summary.append(row)
    snapshot = {"schema": 1, "main_sha": sha, "queue": queue,
                "runs": sorted(summary, key=lambda x: (x["workflow"], x["id"])),
                "retry_candidates": sorted(candidates),
                "scope": "metadata and queue diagnostics; no acceptance or intelligence score"}
    digest = canonical_hash(snapshot)
    evidence_name = f"astra-orchestration-{sha[:12]}-{digest[:20]}"
    marker = f"astra-queue-validation-{sha}"
    verify = (queue["available"] and
              not artifact_exists(api, marker))
    return snapshot, evidence_name, marker, verify, bool(not artifact_exists(api, evidence_name)), min(candidates, default=0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["inspect", "retry"])
    p.add_argument("--event-id", type=int, default=0)
    p.add_argument("--run-id", type=int, default=0)
    p.add_argument("--branch", default="main")
    p.add_argument("--output", type=Path, default=Path("orchestration-evidence.json"))
    args = p.parse_args()
    if args.event_id < 0:
        p.error("invalid event run ID")
    repo = os.environ["GITHUB_REPOSITORY"]
    api = API(repo, os.environ["GH_TOKEN"])
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if not SHA.fullmatch(sha):
        p.error("invalid checked-out SHA")
    if args.mode == "retry":
        if args.run_id <= 0:
            p.error("invalid retry run ID")
        # Verify the latest trusted branch revision and run status again before mutation.
        branch = api.request("branches/" + urllib.parse.quote(args.branch, safe=""))
        run = api.request(f"actions/runs/{args.run_id}")
        if branch.get("commit", {}).get("sha") != sha or not retry_eligible(run, repo, args.branch, sha):
            print("Retry no longer eligible; no action.")
            return
        latest = api.request(f"actions/workflows/{run['workflow_id']}/runs",
                             {"branch": args.branch, "head_sha": sha, "per_page": 5}).get("workflow_runs", [])
        if not latest or latest[0].get("id") != args.run_id:
            print("Superseded run; no action.")
            return
        api.request(f"actions/runs/{args.run_id}/rerun-failed-jobs", method="POST")
        print(f"Requested bounded infrastructure retry: {args.run_id}")
        return
    snapshot, name, marker, verify, changed, retry_id = inspect(
        api, repo, args.branch, sha, ROOT, args.event_id)
    args.output.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    outputs = {"evidence_name": name, "marker": marker,
               "verify": str(verify).lower(), "changed": str(changed).lower(),
               "retry_id": str(retry_id) if retry_id else ""}
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            for key, value in outputs.items():
                f.write(f"{key}={value}\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        q = snapshot["queue"]
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"### Astra coordination\nRevision: {sha}\n\n"
                    f"Queue available: {q['available']}; ready batches: {len(q.get('ready', []))}; "
                    f"attention records: {len(q.get('attention', []))}; "
                    f"workflow records: {len(snapshot['runs'])}.\n\n"
                    "No capability acceptance or intelligence score inferred.\n")
    print(json.dumps(outputs))


if __name__ == "__main__":
    main()
