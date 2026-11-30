# Strategic independent intelligence assessment — v2 candidate protocol

Owner directive: 29 November 2026, supplements the autonomous engineering directive. Preserve ACIE v1, the canonical 119 parent requirements, 30-case handset rubric and supplemental challenges. Never recalculate historical v1 results using v2.

The owner-defined ten-domain weights are fixed in `evaluate_acie_strategic_v2.py`: general/abstract 20, multistep 15, language 10, mathematics 10, context 10, cross-domain 10, factual 10, memory/knowledge 5, verification 5, planning 5. Each independent form contains 200 cases, twice the weight in each domain; integer reviewer credits 0/1/2, points = credits/4. Missing/failed attempts remain zero. Two independently authored private forms A/B per route, six routes: unmodified model, optimized model-only, adaptive model-only, neural-symbolic, complete host cognitive engine, and complete physical Android. The conservative separate rating is min(A,B); no combined rating. Thresholds 80 and 90 are numerical, not release approval; existing v1 acceptance floors and release criteria are not waived.

Freeze exact commit, base GGUF, adapter, runtime, policy, context, environment/device and APK hashes before evaluation. Host comparisons require same base, runtime, context and hardware; unmodified/optimized model-only routes must have identical policy hashes; adapted routes use the same learned parameters. Android has its own runtime/APK identity. The independent reviewer matches difficulty using distinct variants within each family, with completely disjoint families across A/B. Each prompt and rubric is private; preserve 2,400 globally distinct variant IDs and rubric digests, 400 family IDs shared only across routes within a form. No case used in training or tuning. Do not treat family pairing as identical prompt comparison or causal ablation. Reviewer retains exact rubric bytes and externally timestamps canonical manifest SHA-256 before inference. Independent authorship, blind grading where feasible, uncertainty and rubric quality must be audited outside code.

The manifest contains protocol ACIE-strategic-v2-freeze, configurations keyed by route, and runs with form/route/cases; each case has variant_id, family_id, dimension, rubric_sha256. The private record contains protocol ACIE-strategic-v2 and twelve runs, with matching configuration, attestations and reviewed case metadata. See executable fixture in scripts/tests/test_acie_strategic_v2.py for exact shapes. Do not use fixture data as intelligence evidence. Compute commitment using manifest_digest and strict read_json. Run:
```sh
python scripts/quality/evaluate_acie_strategic_v2.py private-record.json --freeze-manifest private-freeze.json --expected-freeze-sha256 REVIEWER_RETAINED_DIGEST
```

A completed record returns separate scores, domain breakdown, resource distributions, paired family credit changes and threshold gaps. It cannot certify independent ratings or physical behavior, prove pre-run custody, enforce a route or approve release. Independent reviewer and actual inference harness execution remain dependencies. Do not commit private cases or answers. The protocol is a candidate for external freeze; no assessment has been run.

## Strategic engineering governance

Both owner directives remain active: intelligence first; offline Android Qwen3 1.7B only, zero recurring cost; minimum independent 80, preferred 90. Approximate effort: neural 40%, cognitive/adaptive 25%, Android runtime 15%, memory/retrieval 10%, independent evaluation 10%. Adjust based on measured bottlenecks, record actual allocations rather than fabricate time accounting. Workstreams A neural research, B cognitive systems, C runtime, D independent evaluation, E integration/governance. Before changes inspect active branches, CI and issue #308; assign nonoverlapping scope, avoid redundant experiments, record hypotheses, control, success/failure criteria, actual artifacts, retention, cost and decision. Maintain experiment registry in docs/acie-session-checklist.md and issue #308, including negative results. Freeze source and evaluation artifacts, retain rollback, prohibit private evaluation leakage and unrestricted self-modification. Investigate only legally usable verified training material; distinguish memory from weight learning. Defer AUKE, education and human development expansion until core gates. Preserve 119 parent rows, security, offline and signed-release gates. Reconcile Release Readiness Page after each session.

Immediate bottlenecks: catastrophic forgetting (prior targeted 17/20 to 12/20); broad native 15/32, paired 3/16; native knowledge 26/32; underdetermined deduction, inverse reasoning and output contract; actual Android import/ANR and thermal evidence missing. Current #570/#571/#572 are distinct experiments; no new promotion before evidence. The independent reviewer must freeze v2 and collect actual results; numerical ratings remain unestablished. No new paid services.


## Private model-only execution harness

The reviewer can run `scripts/quality/run_acie_private_model_only.py` on an isolated Linux/host CPU against a locally available pinned llama-server and GGUF. No downloading, remote API, answer substitution, grading or CI upload. The unmodified route does not load an adapter. The optimized route requires the exact adapter SHA-256. Policy bytes and native executable hash must match the commitment. The policy JSON has system, max_new_tokens, temperature, top_k, top_p, min_p, seed, enable_thinking and threads; use identical bytes for these two routes. The reviewer must also independently verify dynamic runtime dependencies and host isolation.

Each private rubric file is named VARIANT_ID.json and has exactly variant_id, user_turns (ordered strings, maximum 32), and rubric (private grading criteria). Its complete raw-byte hash must equal the committed rubric digest. The runner projects only user turns into the actual model; rubric text is not sent. It executes real preceding assistant responses, never substitutes expected answers, rejects over-context/incomplete output and preserves failed attempts. It starts an authenticated loopback server with logging disabled, no redirects, no proxy, no remote model download, no prompt caching; the private output directory is newly created with restricted permissions. It cannot certify machine isolation, reviewer independence or OS-level access control. Do not use a shared or Internet-connected machine for private test data.

```sh
python scripts/quality/run_acie_private_model_only.py private-freeze.json private-rubrics policy.json base.gguf llama-server private-output --expected-freeze-sha256 REVIEWER_RETAINED_DIGEST --form A --route unmodified
```

For optimized, use a new output directory, `--route optimized --adapter candidate.gguf`. The runner records actual output text, completion status, token counts, elapsed time, case identifiers, transcript hash and frozen configuration. Reviewer collects resource evidence (including per-attempt peak RAM), independently grades all attempts and creates the separately validated record. Unreviewed outputs are never scores. The remaining four execution routes need separate controlled implementations and actual physical-device evidence. Public smoke tests exercise infrastructure, not independent intelligence.

## Exact transcript-to-review binding (model-only)

Before scoring, the reviewer independently retains the SHA-256 of the completed private-transcripts.jsonl file. Review file: form, route, freeze_sha256, transcript_sha256, all named independent attestations, and 200 cases containing variant_id, SHA-256 of the exact corresponding JSONL line including LF, credits (0/1/2), and independently measured peak_ram_bytes. Run `python scripts/quality/bind_acie_private_evidence.py private-freeze.json private-rubrics private-output review.json bound-run.json --expected-freeze-sha256 DIGEST --expected-transcript-sha256 TRANSCRIPT_DIGEST --form A --route unmodified`. The binder verifies every committed rubric, exact ordered transcript and line digest, actual turn/completion structure, failed-attempt zero credits, resource declarations and no assistance. Output is one model-only run compatible with the v2 evaluator, not a rating. No raw prompts or output text copied into the bound run. Reviewer must retain private evidence, independently grade and measure RAM; this does not authenticate attestations or prove execution/custody. Other four routes still require real execution and evidence binding.


### Optional local Linux resource observations

For model-only routes, add `--sample-rss` to the existing private runner command. This records a permission-0600 `sampled-rss.jsonl` sidecar with per-case native server VmRSS samples at nominal 20 ms intervals, exact transcript-line hashes, status, count and maximum observed RSS. The execution metadata binds the sidecar SHA256. No raw private prompts or answers are copied into the sidecar; all data remain local. Process identity is checked using procfs start time; missing data or PID changes mark observations unavailable. These are sampled lower bounds for one server process, not exact peak RAM, device energy, total host use, or physical Android evidence. The independent reviewer must still verify and supply the required resource declarations; the v2 scoring and transcript binding schemas are unchanged. Use the same sampling configuration across compared routes, and account for observation overhead. Default is disabled.


## Reviewer-local full-suite preflight

Before starting any of the twelve runs, put all 2,400 committed rubric JSON files in a dedicated private directory. Execute on the reviewer's isolated machine:

```sh
python scripts/quality/preflight_acie_private_v2.py private-freeze.json private-rubrics private-preflight.json --expected-freeze-sha256 REVIEWER_RETAINED_DIGEST
```

The audit validates every committed raw rubric digest, exact directory coverage, valid user turns and globally distinct complete ordered user-turn sequences after conservative Unicode, case and whitespace normalization. Matched cross-route families still need distinct variants. The summary includes counts and the freeze commitment, but no raw prompts, answers, individual prompt hashes or rubric hashes; its output is created exclusively with mode 0600. A failure does not change the frozen manifest. The reviewer must resolve issues and, if needed, make a new externally timestamped freeze before inference. This detects cosmetic duplicates, not semantic paraphrases, contamination against training data, external authorship or custody. It does not change the frozen scoring rules or constitute independent evaluation. Synthetic tests must never be used as private evidence.


### Extended conversation execution

The model-only runner and binder accept up to 32 user turns per committed case, preserving the raw rubric byte limit, context checks and frozen policy. No truncation or reference-answer injection is used; any context exhaustion or incomplete response ends the attempt and must receive zero credit. Public native smoke adds a separate 24-turn conversation in both model-only routes, retaining actual generated responses, counts and failures without accuracy grading. These smoke outputs are public synthetic material only; private acceptance output must never be uploaded to CI. This is transport evidence, not independent long-context or handset acceptance.


## Optional prospective batch execution for model-only routes

For a 200-case form, the reviewer may choose ten contiguous 20-case batches in original manifest order. This changes the execution condition to a fresh native process per batch, not the rubric, route or credits. Freeze this choice for all compared model-only routes before inference. Use a private dedicated batch directory on isolated reviewer hardware. The plan command outputs a canonical JSON SHA-256 that the reviewer must retain externally before running:

```sh
python scripts/quality/run_acie_private_batches.py private-freeze.json --expected-freeze-sha256 MANIFEST_DIGEST plan --form A --route unmodified private-batch-plan.json
```

For each index 0 through 9, execute the same verified policy, runtime and base model. For the optimized route use its separately committed plan and supply `--adapter` with the exact frozen adapter. In the examples BATCH_INDEX is an integer and PLAN_DIGEST is the externally retained plan commitment.

```sh
python scripts/quality/run_acie_private_batches.py private-freeze.json --expected-freeze-sha256 MANIFEST_DIGEST run private-batch-plan.json --expected-plan-sha256 PLAN_DIGEST private-rubrics private-batches --index BATCH_INDEX --policy private-policy.json --model qwen.gguf --binary llama-server
python scripts/quality/run_acie_private_batches.py private-freeze.json --expected-freeze-sha256 MANIFEST_DIGEST seal private-batch-plan.json --expected-plan-sha256 PLAN_DIGEST private-rubrics private-batches --index BATCH_INDEX private-seal.json
```

Externally retain each seal immediately after execution, before grading. A seal records hashes of exact execution metadata and transcript bytes, number of attempts and failures, and the plan digest. Preserve the ten seals in index order in a separate private ledger JSON with keys `protocol` (ACIE-strategic-v2-model-only-batches-v1), `plan_sha256`, `sealed_batches` (array of the ten seal objects). Externally commit its canonical JSON digest (sorted keys, compact separators, SHA-256). Assemble only after all ten batches are sealed:

```sh
python scripts/quality/run_acie_private_batches.py private-freeze.json --expected-freeze-sha256 MANIFEST_DIGEST assemble private-batch-plan.json --expected-plan-sha256 PLAN_DIGEST private-rubrics private-batches private-ledger.json --expected-ledger-sha256 LEDGER_DIGEST private-assembled
```

The assembled transcript preserves every original line byte, ordered case and failure, and is compatible with the existing review binder. Retain the lineage JSON and externally commit the assembled transcript before grading. No partial run receives a rating. Existing batch directories cannot be overwritten or retried. If a process is interrupted mid-batch, retain the incomplete evidence and stop acceptance for that form; the independent reviewer must prospectively resolve the interruption policy or establish a new freeze, never select a favourable retry. Other untouched batches may continue but cannot make the interrupted form complete. This wrapper intentionally disables optional sampled RSS; collect required per-case resource evidence independently. No custody, reviewer independence, grading or physical-device certification is established by the wrapper. Do not upload private artifacts to CI.


## Experimental Route C: bounded intrinsic revision

The adaptive host route uses the same pinned base, runtime, context, device and adapter as the optimized route. Freeze the complete policy file before execution, with the same ordinary policy fields plus `"strategy":"bounded-intrinsic-revision-v1"`, thinking disabled, greedy sampling, and a 96 or 256 generated-token cap per user turn. Draft cap is one quarter of the total; at most one revision can use the remaining three quarters. Trigger on incomplete output, control markers, repeated consecutive lines or draft length reaching half the draft cap. A healthy short draft is not revised. Select a healthy revision, otherwise retain a healthy draft. If no healthy response exists, retain an incomplete failure or fail closed. Unhealthy draft text is never inserted into revision history. Subsequent user turns see only the selected response. This is heuristic intrinsic revision, not independent verification.

Use the existing reviewer-local runner with `--route adaptive --adapter PATH` and the frozen adaptive policy JSON. The transcript includes every draft/revision result, trigger, selection and failure for each attempted turn. The binder requires the exact frozen policy file through `--adaptive-policy PATH` for this route, validates the trace and budget, and binds the independently reviewed credits to the entire transcript line, not just the selected answer. The optional ten-batch wrapper remains restricted to Routes A/B. The adaptive route is not a deployed Android feature and no accuracy improvement is presumed. Keep private evidence local. Public smoke uses only synthetic prompts, reports execution and resource observations, and must not count as independent acceptance.


## Experimental Route D: bounded production calculator

Compile the exact pinned repository source locally with Kotlin/JDK: `kotlinc android/app/src/main/java/com/astra/agent/AstraCalculationAssist.kt android/app/src/main/java/com/astra/agent/AstraInterruptedReply.kt scripts/quality/AcieCalculatorProbe.kt -include-runtime -d calculator-bridge.jar`. Independently verify the source and compiler/runtime provenance, then commit the resulting JAR hash inside the policy before inference. The reviewer-local policy uses the same ordinary fields as Route C, strategy `bounded-calculator-v1` and `bridge_sha256`; greedy non-thinking, 96 or 256 total generated tokens per turn. Questions with at least two numeric occurrences and length at most 650 enter bounded planning (quarter cap). A model-proposed expression is parsed by the existing production Kotlin exact arithmetic engine; only its accepted result and synthesis prompt are passed back to the model. No shell or external service. Rejected, NONE or incomplete plans use the remaining cap for direct inference; bridge failures fail closed. Unselected plans never become conversation history. Non-eligible questions receive the ordinary total cap. The numeric eligibility rule is a preliminary heuristic, not semantic comprehension. Exact arithmetic does not certify the proposed expression's relevance or final answer correctness.

Use the existing native runner with `--route symbolic --adapter PATH --calculator-bridge calculator-bridge.jar` and frozen policy. For evidence binding use `--route symbolic --route-policy PATH --calculator-bridge calculator-bridge.jar`; the binder independently re-executes accepted/rejected calculator proposals with the exact frozen JAR, checks the trace, flags actual tool assistance, and binds credits to the complete raw line. Private transcripts stay local. The public comparison uses ten developer-authored families, 12 user turns per arm, direct/symbolic/repeated direct, and strict downstream grading. No automatic private credits or independent certification. Sampled RSS covers the native process only, not the separate JVM or total system peak; reviewer must measure actual full resources. The optional resumable batch wrapper remains A/B-only. Route D here is a bounded host experiment, not complete cognitive engine or Android integration.
