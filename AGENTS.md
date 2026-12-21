# Astra — Agent Engineering Instructions

## Project identity
- Product: Astra, an offline-first Android personal AI assistant.
- Repository: `molosiwabakang51-hash/Astra`.
- Application ID: `com.astra.agent`.
- Stack: Kotlin, Android, Jetpack Compose, native llama.cpp inference.
- Primary model direction: Qwen3 1.7B only. Do not reintroduce the 0.6B model as a primary target.

## Non-negotiable priorities
1. General AI quality is the primary product objective.
2. Improve measurable model behaviour before adding peripheral features.
3. Preserve offline-first operation, privacy, zero recurring runtime cost, and manual model import in LITE.
4. Keep the 300,000,000-byte LITE APK ceiling.
5. Preserve the five workstreams and effort allocation:
   - Neural optimization: 40%
   - Cognitive architecture: 25%
   - Android inference/runtime: 15%
   - Memory and retrieval: 10%
   - Evaluation and QA: 10%

## Evidence and acceptance
- Never invent benchmark scores, neural gains, test results, device results, or completion claims.
- Keep separate evidence for unmodified Qwen3 1.7B, optimized/adaptive engine, complete engine, and physical-device behaviour.
- The independent intelligence targets are at least 80/100, with 90/100 preferred. They are targets, not current scores.
- Maintain the canonical 119-requirement release checklist and the Intelligence Validation Tracker. Update only with reproducible evidence.
- Distinguish proposed, implemented, compiled, automated-test-passed, and physical-device-verified work.
- A passing CI build is not a physical-device benchmark or proof of general intelligence.

## Repository safety
- Never commit credentials, API keys, signing material, private model weights, personal data, or local machine configuration.
- Never change signing identity, package identity, release version, model-bundling policy, or release channel without an explicit project requirement and supporting tests.
- Never delete user data or recommend uninstalling Astra to bypass a signature mismatch.
- Do not rewrite unrelated files or revert owner changes.
- Work on a dedicated branch. Do not push directly to `main`, force-push, or merge a pull request.
- Keep commits focused and open a pull request for owner review.
- Do not mark an item complete because code was generated; run the relevant validation.

## Existing validation
Use the repository's established workflows as the source of truth:
- `.github/workflows/android.yml` — FULL/debug/native Android validation and weekly smoke run.
- `.github/workflows/lite.yml` — standard model-free LITE validation and main-branch artifact publication.
- Android project directory: `android/`.
- Hosted Gradle version: 8.13; Java: 17.
- Android unit-test/build commands used by CI:
  - From `android/`: `gradle --no-daemon testDebugUnitTest assembleDebug`
  - LITE: `gradle --no-daemon testDebugUnitTest :app:assembleDebug`
- Run relevant Python validation scripts under `scripts/` and `scripts/tests/` when changing the corresponding native/runtime behaviour.
- Do not claim a local build passed unless the command actually ran successfully.

## Work protocol
For every task:
1. Inspect the current branch, recent commits, related issues/PRs, and affected implementation before editing.
2. Identify the smallest high-impact task consistent with the priorities above.
3. Record the expected behaviour and regression risks.
4. Implement the change with focused tests.
5. Run targeted tests first, then relevant Android/native CI checks.
6. Inspect the diff for unrelated changes, secrets, privacy regressions, and accidental model/signing changes.
7. Commit to the task branch and report exact commit, files, commands, results, and remaining blockers.
8. Update the 119-item tracker only when evidence satisfies the existing acceptance criterion.

## Autonomous execution boundaries
- Continue independent, reversible engineering tasks without waiting for routine confirmation.
- Stop before destructive operations, release publication, signing-key changes, permission expansion, external communications, paid services, or changes that can expose user data.
- If tests fail, investigate and attempt bounded repairs; do not hide or weaken the test.
- If a physical handset, owner credential, proprietary signing key, or manual approval is required, record the blocker and continue with independent work.
