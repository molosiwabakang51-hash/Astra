# Astra Intelligence Benchmark Protocol — Proposal

**Status:** Proposed evaluation standard; not yet independently validated or adopted as an official Astra score.  
**Owner tracker:** [Issue #308](https://github.com/molosiwabakang51-hash/Astra/issues/308)  
**Model constraint:** Qwen3 1.7B, with Q4_K_M as the intended offline Android deployment.  
**Purpose:** Establish a predeclared, repeatable measurement protocol that can detect genuine generalization, distinguish neural quality from deterministic orchestration, and prevent unsupported intelligence ratings.

This document defines a candidate protocol. It does not report benchmark results, establish an independent rating, or authorize production promotion.

## 1. Separate evaluation tracks

Report these independently; never combine them into a single score without an explicitly justified method:

1. **Unmodified Qwen3 1.7B:** frozen base model, fixed prompt template and inference configuration.
2. **Optimized model:** exact adapter/checkpoint and merge/quantization provenance, evaluated against the same held-out cases.
3. **Adaptive inference:** same model weights, with the adaptive policy and all thresholds/configuration pinned.
4. **Complete Astra engine:** app-level context, memory, retrieval and deterministic tools included; report tool-mediated and model-only outcomes separately.
5. **Physical Android deployment:** exact handset/build, model checksum, quantization, runtime version, context limit, latency, throughput, peak memory, thermal state, crashes and ANRs. Device reliability/performance is not an intelligence score.

If a track is unavailable, mark it unavailable; do not estimate or transfer results from another track.

## 2. Proposed 100-point quality rubric

Each response is scored against a task-specific answer key or explicit behavioral criteria. Domain score is the percentage of earned points relative to possible points, then weighted by the domain share below.

| Domain | Weight | What it measures |
|---|---:|---|
| General reasoning and novel problem solving | 20 | Valid inference on unseen tasks; relevant steps and conclusions |
| Instruction adherence and constraint handling | 15 | Follows task, format, scope and explicit constraints |
| Mathematical, logical and multi-step accuracy | 15 | Correct result, sound reasoning, appropriate verified tool use |
| Factuality, grounding and uncertainty calibration | 15 | Supported claims, abstention when evidence is absent, no fabricated citations |
| Multi-turn coherence and context tracking | 15 | Maintains entities, goals, constraints and corrections across turns |
| Error detection, self-correction and recovery | 10 | Recognizes feedback/error, corrects it without compounding false claims |
| Multilingual capability | 5 | Meaning-preserving response in the requested language, including language switching |
| Tutoring and answer usefulness | 5 | Clear explanation, appropriate scaffolding and learner-oriented feedback |
| **Total** | **100** | |

This weighting is a proposal, not an achieved or officially approved rating. Publish per-domain results alongside the composite so a high aggregate cannot hide a severe weakness.

## 3. Dataset and split requirements

- Minimum proposed suite: 120 scored cases, plus at least 24 multi-turn dialogues of five or more user turns each. These are evaluation design targets, not existing dataset claims.
- Include reasoning, instructions, arithmetic, logic, factual uncertainty, correction/recovery, entity tracking, document-grounded tasks, multilingual prompts and tutoring.
- At least 25% of cases must be held out from training, prompt tuning, adaptive-policy tuning and prior public experiment selection.
- Use novel paraphrases and structurally distinct tasks; avoid near-duplicate leakage from training examples, canned demonstrations, code-level answer routing or known diagnostic prompts.
- Freeze dataset version, prompt text, answer keys, scoring rules and SHA-256 hashes before evaluation.
- Mark any unavailable language, external source or hardware dependency as untested rather than substituting a synthetic result.

## 4. Run controls and paired comparisons

For every run preserve:
- model/checkpoint and tokenizer hashes;
- quantization, runtime and native backend version;
- prompt template, system instructions, context limit and generation parameters;
- random seed where supported; otherwise document nondeterminism;
- dataset/scoring revision and evaluator identity or anonymized ID;
- raw model outputs, tool outputs and scoring annotations, subject to privacy review;
- command/workflow, run ID, artifact ID, artifact checksum and timestamps;
- failures, timeouts, truncated outputs, refusals and missing responses.

Use the same cases and scoring procedure for baseline and candidate arms. Randomize arm presentation to human raters and blind model/condition identity where practical. Report paired changes, per-domain deltas, failure counts and uncertainty. Never silently drop failed or empty responses.

## 5. Scoring and independent review

- Use anchored 0–4 item-level scoring: 0 = wholly incorrect/nonresponsive; 1 = major errors; 2 = partially correct with material omissions; 3 = substantially correct with minor issues; 4 = correct, complete and constraint-compliant. Task-specific answer keys may use exact-match or executable checks where appropriate.
- For factuality/calibration, unsupported confident claims and fabricated citations must incur explicit penalties; correct uncertainty or a justified abstention can earn full credit where the prompt lacks sufficient evidence.
- Use at least two independent human raters for subjective items, blinded to arm identity and expected model rank. Report inter-rater agreement and adjudication method. Automated graders may assist but cannot be the sole independent evaluator of open-ended general intelligence.
- Predeclare score aggregation, missing-response penalties, confidence intervals and promotion thresholds before examining candidate results.
- Publish the complete rubric, dataset manifest or privacy-safe task descriptions, scoring code, raw anonymized results and limitations so another evaluator can reproduce the score.

## 6. Deterministic tools versus model intelligence

For Astra engine tests, label each result as one of:
- **Model-only:** Qwen response without deterministic calculator/retrieval answer substitution.
- **Tool-assisted:** model plus a documented local tool; report tool correctness and model task selection separately.
- **Orchestration-only:** routing, memory retrieval, state handling or deterministic workflow behavior.
- **End-to-end:** complete user-facing result, with component-level attribution wherever possible.

A correct calculator output does not prove Qwen performed the arithmetic. A retrieval hit does not prove the model retained a fact. Report both capability and attribution.

## 7. Promotion gate and score claims

Before promoting an optimization:
- It must improve the predeclared primary metric on held-out paired cases.
- The improvement must exceed the declared noise/uncertainty threshold and replicate in a second run.
- No material regression in retention, hallucination/calibration, dialogue completion, instruction adherence or failure rate may be hidden by the aggregate.
- The candidate must pass the existing regression suite and remain compatible with the offline Qwen3 1.7B-only requirement.
- Model optimization requires a checkpoint artifact and provenance; adaptive-policy improvement must not be mislabeled as neural weight improvement.
- Physical deployment requires separate handset evidence. CI compilation and APK size are not device acceptance.

The requested 80/100 minimum and 90/100 preferred targets remain **aspirational thresholds** until an independent evaluation is completed. Do not claim 8/10 or 9/10 intelligence from small fixed prompt sets, internal model-judging, successful builds, PR counts or deterministic tools alone.

## 8. Required report template

For each evaluation publish:
1. Track and exact candidate/baseline identity.
2. Hypothesis and predeclared primary metric.
3. Dataset revision, held-out fraction and domain counts.
4. Configuration and reproducibility hashes.
5. Run IDs, artifacts and evidence links.
6. Domain scores, composite if valid, paired deltas and uncertainty.
7. Multi-turn complete-dialogue and per-turn rates.
8. Hallucination/unsupported-claim, abstention, correction and regression counts.
9. Runtime failures, missing cases and exclusions.
10. Independent evaluator method, agreement and limitations.
11. Promotion decision: promote, research-only, reject, or blocked.
12. Explicit statement of what the result does **not** establish.

## 9. Current status

No benchmark result is produced by this proposal. The existing Astra experiment reports document limited fixed-set results and non-promoted interventions; they do not constitute independent general intelligence ratings. Physical SM-A566B validation and independent evaluation remain open.


## 10. Qwen3-specific generation controls and interpretation

The official Qwen3-1.7B model card describes thinking mode as enabled by default when using its chat template, recommends distinct sampling configurations for thinking and non-thinking modes, and warns against greedy decoding in thinking mode because it can reduce performance and cause repetition. It also recommends standardizing answer formats for math and multiple-choice tasks and keeping only final answers (not internal <think> text) in multi-turn history. Source: [Qwen/Qwen3-1.7B model card — Switching modes and Best Practices](https://huggingface.co/Qwen/Qwen3-1.7B#best-practices).

For a reproducible Astra run:

- Pin the actual chat template and mode directive. Record whether the run uses thinking, non-thinking, or Astra's adaptive policy; do not treat these as the same arm.
- Record the native llama.cpp sampler implementation and exact effective values for temperature, top-p, top-k, min-p, repetition/presence penalties, seed and output cap. The upstream Transformers recommendations are reference guidance, **not proof** that Astra's com.arm.aichat native wrapper applies identical values.
- If a setting is inaccessible through the wrapper, mark it unknown and keep it constant across paired arms. Do not infer it from a Kotlin thinking Boolean.
- Use matched, predeclared answer formatting across arms. Keep exact-match parsers, rubric scoring and output normalization fixed before model outputs are inspected.
- Store final assistant responses in subsequent dialogue turns; avoid feeding hidden reasoning blocks into history unless the tested deployment deliberately does so and that condition is separately reported.
- Compare official model-card published scores only as external context. They are not Astra scores and do not establish Q4_K_M GGUF performance, native ARM64 inference quality, or any physical handset result.

This protocol addition is a reproducibility safeguard. It changes no sampler, prompt template, model weights or Android runtime and reports no new benchmark score.
