# Astra continuous-development operating protocol

## Purpose
Keep routine engineering moving while the owner is unavailable, without confusing scheduled CI with an autonomous coding agent.

## Current repository automation
- `.github/workflows/android.yml` runs the FULL Android validation for pull requests to `main`, manual dispatch, and a weekly smoke run.
- `.github/workflows/lite.yml` builds and validates the standard model-free LITE APK on pushes to `main` and manual dispatch.
- These workflows build and test code. **They do not independently choose engineering tasks, write code, or guarantee 24/7 Codex execution.**
- The bootstrap branch is `automation/continuous-development-bootstrap`. Keep work isolated from `main`.

## Operating loop for Codex or another authorized coding agent
1. Read `AGENTS.md`, this document, the current release checklist, and the latest engineering checkpoint.
2. Inspect the live repository and open issues before choosing work.
3. Choose one highest-priority, independently testable task. General AI quality and Qwen3 1.7B reliability take precedence over feature accumulation.
4. Create a task branch from the latest `main`; never work directly on `main`.
5. Implement, test, inspect the diff, and record evidence.
6. Commit focused changes and open a pull request. Do not merge it or publish a release.
7. On failure, diagnose and retry bounded fixes. Preserve failing evidence and do not weaken tests to manufacture a pass.
8. Update the canonical 119-item checklist and validation tracker only when their actual acceptance criteria are met.
9. Select the next independent task. Escalate only genuine blockers or actions requiring owner approval.

## Approval boundaries
Autonomous by default: repository inspection, issue triage, code reading, focused implementation, tests, static analysis, documentation, branch commits, and draft pull requests.

Owner approval required: destructive migrations, deleting or overwriting user data, changing package/signing identity, releasing or publishing artifacts, changing secrets/permissions, paid infrastructure, external messages, or relaxing security controls.

## Validation and evidence
- CI success means only that the specified hosted checks passed.
- Physical-device inference, install/update compatibility, thermal behaviour, latency, and sustained multi-turn use require actual device evidence.
- Keep baseline Qwen3 1.7B, optimized engine, adaptive reasoning, complete engine, and physical-device scores separate.
- Never claim the 80/100 minimum or 90/100 preferred intelligence target has been met without independent benchmark evidence.

## Availability and limits
GitHub Actions can run hosted validation while the owner's PC is off. It is not a persistent coding agent. Codex Cloud execution depends on the account's current plan, usage allowance, repository authorization, and task availability. On Free, use available local/editor-based Codex sessions and GitHub-hosted CI; do not promise unattended cloud coding that the account cannot run.

## Session report format
Report: task selected; branch and commit; files changed; commands executed; exact test/build results; checklist rows changed (or none); unresolved blockers; next task.
