# Prospective ACIE strategic v2 statistical acceptance supplement

30 November 2026 — owner directive requires the lower 95% confidence bound and minimum domain coverage before intelligence acceptance. This supplement preserves v2 scores, weights, rubric credits and all historical evidence. It is a **candidate for external freeze**, not a declaration of acceptance.

## Method

Each of 200 distinct problem families per form contributes one bounded observation, credits/2 in [0,1]. The domain-stratified allocation is proportional to the original weights, so the unweighted mean times 100 exactly equals the existing weighted score. For independent bounded observations (not necessarily identically distributed), invert the Bernoulli KL Chernoff bound: D(q || p) = log(1/alpha)/n, lower root p <= q, upper root by symmetry. This is conservative relative to normal approximations and handles perfect/zero scores. The coverage is conditional on defensible independent, representative sampling of families; it does not account for reviewer bias or shared template dependence. If family independence is not credible, collect a revised externally frozen suite with independently sampled clusters or use an externally justified analysis; do not accept these intervals as valid.

Report marginal two-sided 95% intervals for each of twelve form-route scores and adjacent paired route effects (400 families, transformed differences in [-1,1] to [0,1]). Paired matched variants are not identical prompts or causal comparisons. For threshold decisions use one-sided lower bounds with alpha=.05/4 on the four form means for complete host (E) and physical Android (F). Bonferroni gives at least 95% simultaneous coverage without assuming independence between routes. Both forms in both routes must clear the applicable threshold. Other routes receive separate scores and marginal intervals, not E/F acceptance decisions. Domain floors are observed percentages, not confidence bounds.

Proposed minimum per-domain floors in **each** form: 70% for target 80; 80% for target 90. These preserve the stricter proposed floors in the Astra Intelligence Validation Tracker; reviewer/owner review and prospective external commitment are required. The tracker also proposes a family bootstrap; the conservative KL bound is an alternative primary gate, not a retrospectively selected method. A predeclared bootstrap can be reported separately for sensitivity. Existing stricter requirements remain active. A conditional numerical pass is not independent validation, physical-device acceptance or production promotion. No retrospective scoring changes.

## Reviewer-local execution

Before any inference, externally retain the canonical v2 manifest digest and the statistical policy digest (canonical JSON sorted keys, compact separators, SHA-256). Generate the prospective policy:

```sh
python scripts/quality/evaluate_acie_statistical_acceptance.py private-freeze.json private-statistical-policy.json
```

After independent grading and custody verification:

```sh
python scripts/quality/evaluate_acie_statistical_acceptance.py private-freeze.json private-statistical-result.json --record private-record.json --policy private-statistical-policy.json --expected-freeze-sha256 EXTERNAL_MANIFEST_DIGEST --expected-policy-sha256 EXTERNAL_POLICY_DIGEST
```

No raw prompts or individual scores exported by this supplement. Output is local mode 0600 and cannot overwrite a prior result. Input must pass the existing 12-run v2 validation. The output cannot prove independence, timestamp custody, valid sampling or hardware operation. Preserve original v2 reports. Synthetic fixtures are tests only; no official score exists.
