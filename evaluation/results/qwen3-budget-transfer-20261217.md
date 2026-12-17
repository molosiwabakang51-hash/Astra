# Qwen3 1.7B thinking-budget paired diagnostic — 2026-12-17

## Provenance

- GitHub Actions run: [50082131238](https://github.com/molosiwabakang51-hash/Astra/actions/runs/50082131238)
- Artifact: [qwen3-thinking-budget-results](https://github.com/molosiwabakang51-hash/Astra/actions/runs/50082131238/artifacts/17128819047)
- Artifact SHA-256: `944b5c41b3ac03d09afef84dfcf8a1aeec97d5eac4f7116480cca5c4acb06982`
- Reported model SHA-256: `d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5` (Qwen3 1.7B Q4_K_M)
- Seed: `83712049`
- Context: 4,096 tokens
- Platform: GitHub-hosted Linux CPU build of pinned llama.cpp; **not Android JNI, ARM64 handset, or physical-device inference**
- Scope: 12 paired synthetic single-turn logic, quantity, context and strategy cases; matched prompts and generation settings apart from output token cap.

## Hypothesis

Increasing Qwen3's thinking output cap from the existing 768-token benchmark arm to a larger 1,792-token budget might reduce incomplete answers and improve task correctness on cases requiring longer constraint reasoning.

## Results

| Metric | 768-token baseline | 1,792-token candidate |
|---|---:|---:|
| Correct | 8/12 | 8/12 |
| Complete | 11/12 | 12/12 |
| Incomplete due to cap | 1 | 0 |
| Both arms correct | 8 | — |
| Candidate-only correct | 0 | — |
| Baseline-only correct | 0 | — |
| Neither correct | 4 | — |
| Generated tokens | 3,661 | 4,059 |
| Elapsed generation time | 256,293 ms | 280,735 ms |

By domain, correctness remained unchanged:
- Logic: 3/3 vs 3/3
- Quantity: 2/3 vs 2/3
- Context: 2/3 vs 2/3
- Strategy: 1/3 vs 1/3

The larger cap allowed the strategy-ordering answer that had hit the baseline limit to finish, but the candidate response was classified `noncanonical_ungraded`, not correct. It therefore increases completion in this small sample, not measured accuracy.

## Interpretation

- **Accuracy gain: none observed.**
- **Completion gain: one additional complete response out of 12**, due to avoiding one cap-hit.
- **Cost:** 398 more generated tokens and about 24.4 seconds more aggregate generation time in this run.
- Four cases were wrong or ungraded in both arms.
- No statistically meaningful general-intelligence claim is justified by 12 synthetic tasks.
- This diagnostic does not establish production answer-budget choice, native Android sampler behavior, model fine-tuning benefit, or 80/100 or 90/100 independent quality.

## Promotion decision

**Research-only; do not promote as an intelligence improvement.** Keep the current production generation policy unchanged pending broader, pre-registered held-out evaluation and ARM64 device measurements. The output cap may be studied as a completeness/latency trade-off separately from accuracy.

## Next controlled follow-up

Expand a fixed held-out paired set with canonical grading for long constraint-reasoning answers, add an independent rubric for noncanonical responses before running the experiment, then compare cap 768 vs 1,792 with same prompts, seed policy, system template, context and sampler. Report accuracy, completion, refusal/uncertainty, hallucination and latency separately. Avoid post-hoc grading after viewing arm outputs.
