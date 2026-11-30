# Event-driven engineering orchestration

This supplements PR #648 and the five hourly ChatGPT workstreams without changing their schedules. The default-branch workflow is triggered by a five-minute cron, manual dispatch, and completion of the allowlisted Python, Android and two existing Qwen3 experiment workflows. GitHub schedule delivery is best effort; concurrency serializes orchestration, and pending events can be coalesced. Polls recover the latest five runs per allowlisted workflow and explicitly process the triggering run when outside that window. Add new experiment workflow IDs and names through review; no arbitrary command or model invocation is accepted.

## Executable behavior

- Inspect queue readiness, dependency status and active/blocked tasks with missing/old timestamps. These are escalation signals, not automatic status changes.
- Collect recent same-repository workflow metadata and experimental artifact manifests (IDs, size, available digest, expiry). No raw artifact download or content execution; raw evidence remains in the originating workflow for authorized retrieval. Metadata is not independently verified neural accuracy.
- Deduplicate identical snapshot uploads with stable content hashes and GitHub artifact lookup; keep snapshots seven days. Run canonical queue validation and its regression suite on each newly observed main revision after PR #648 is merged, deduplicated by a seven-day marker. Expired markers permit revalidation. Failed validation is not marked successful.
- Retry at most one first-attempt timeout/startup failure per poll, only for allowlisted standard CI workflows on the current default-branch SHA; recheck latest run and branch immediately before requesting failed-job rerun. No deterministic test failure, PR run, stale SHA, cancelled workflow or neural experiment is retried automatically. Subsequent attempts are excluded. No paid/large runner, GPU, third-party API or automatic training is introduced.
- Use default-branch code on workflow completion, never check out or execute the triggering PR's code/artifacts with elevated permissions. The read-only observer and separately scoped retry job use minimal permissions. The workflow jobs are gated to public repositories and use standard Ubuntu runners. Existing repository Actions settings and GitHub service limits remain applicable.
- No production promotion, scoring, branch mutation, automatic requirement acceptance or independent evaluation claims. An agent must still implement open-ended engineering and resolve code failures. Existing task ownership and coordination remain authoritative; this is not an atomic task lease service.

## Activation and verification

After merging this workflow into the default branch, manually dispatch once from Actions, then inspect the scheduled and workflow-completion runs, job summaries and changed-evidence artifacts. Merge PR #648 to activate queue validation. Confirm no duplicate artifact on an unchanged snapshot, no retry of a deterministic failure, and correct recorded activity for a genuine transient failure. Do not manufacture such a failure just to test production. The regression suite uses fake metadata to exercise the retry guard, dependency state, deduplication and missing queue handling.

To stop the poll, disable the workflow in Actions or remove its cron through a reviewed change. No private data or model weights are downloaded. Actual independent evaluation and handset measurements remain external dependencies.
