# Paired benchmark score utility

The `score_paired_benchmark.py` script validates two run-result arms and computes
normalized means on case IDs that have scored responses in **both** arms, a paired
mean delta, and an explicitly approximate normal 95% interval for that delta.

## Safety and interpretation

- Input scores must already have been assigned by answer-key tests or a documented
  human scoring procedure. This utility does not run Qwen or judge text.
- Failed, missing, and unscored responses are counted, never silently included as
  zero or silently dropped from the report; paired means use complete pairs only.
- For any case scored in both arms, `max_score` must match so a paired comparison
  cannot silently compare different answer-key rubrics. Unpaired cases may have
  distinct maxima because they are reported only as coverage, not paired outcomes.
  Scored cases present in just one arm are reported as unpaired coverage. Review
  coverage and failure rates alongside the paired metric.
- The confidence interval is an approximation, especially weak for small samples
  and non-normal distributions. For official small-sample evaluation, prefer a
  predeclared paired bootstrap or randomization method and report it.
- Two-rater/blind/adjudicated fields are metadata, not proof of independent review.
- Output intentionally sets `independent_rating: null` and
  `promotion_decision: not_decided`. A normalized point fraction is not a
  validated intelligence rating.
- This tool does not satisfy the held-out dataset minimums in the proposed
  benchmark protocol; it is an arithmetic/reporting helper only.

## Input

See `evaluation/paired_results.example.json`. Use a frozen manifest SHA-256,
unique trimmed case IDs (no leading/trailing whitespace), explicit run IDs and separate tracks. A response has
`status=scored` with finite `score` and positive `max_score`, or
`status=failed|missing` without a score requirement.

## Run

```sh
python evaluation/score_paired_benchmark.py evaluation/paired_results.example.json
python evaluation/score_paired_benchmark.py evaluation/paired_results.example.json --output paired-report.json
python -m unittest discover -s evaluation/tests -p 'test_paired_benchmark_scorer.py' -v
```

The example is synthetic test fixture data, not an Astra benchmark result.
