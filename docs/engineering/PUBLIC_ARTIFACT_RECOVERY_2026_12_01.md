# Public development artifact recovery — 2026-12-01

Limitation L-003: independent acceptance material/custodian unavailable. Mitigation: recover and audit existing public inference instead of restarting expensive inference. New utility is read-only; no acceptance status or production changes.

Run 46527486539: https://github.com/molosiwabakang51-hash/Astra/actions/runs/46527486539. Archives A 15431750080 (SHA256 fcec3f37ca961b716627f0eee70f53bb4bf88848c038be2e1b5a80f1f2bb81ed) and B 15431795794 (7b2e95c54d8c03d6394d3e68ac2f4a8bd6afc4f3fdcccda28a9c65f18f902379). Audited 200 unique native outputs and 20 replays: A ARC 25/50, BoolQ 37/50; B ARC 29/50, BoolQ 42/50. All complete, all ten replays exact per form. Different CPU/kernel profiles and policy hashes, no pooling. Execution records name commit ec4f7c5e74226762c7c329d3589aba20789796ff; workflow head is b5af9f874b8b87338f266dc52f7e2523bb89c69f. Preserve both; do not assume identity without confirming workflow checkout provenance. RSS maxima sampled lower bounds 3948457984 and 4072169472 bytes, not phone evidence. ARC format violations A 9/50, B 12/50; leading expected choice with period and space A 4, B 6 (descriptive only, not rescoring). Next experiment: freeze a fresh disjoint diagnostic partition, compare constrained output vs unconstrained and reason-then-label vs bare label on identical host profile, retaining strict original results.

L-005 neural adaptation: recovered #637 run 46478653919 archive 15410677570; baseline 26/32, SFT and contrastive each 19/32, UNKNOWN 4/8 to 0/8, retention 8/8. Reject activation. #641 run 46520752367 archive 15432522213: same diagnostic base 26/32; SFT scales 0.25 and 0.5 each 26/32, 0.75 22/32, 1.0 19/32; no total gain at any scale. #636 run 46477932879 archive 15420957409: base and answer adapter 2/16 at 768 tokens; trace adapter 1/16; all 0/16 at 256. Do not promote. Next neural hypothesis: balanced signed-label/UNKNOWN rehearsal with baseline-logit retention constraint, paired fresh disjoint evaluation; no claims of execution. Retain raw artifacts through authorised archive before expiry.

Reproduction:
```sh
python scripts/quality/audit_acie_public_artifact.py form-A.zip form-B.zip
ACIE_PUBLIC_ARCHIVE_A=/absolute/form-A.zip ACIE_PUBLIC_ARCHIVE_B=/absolute/form-B.zip python scripts/quality/test_audit_acie_public_artifact.py
```

Six opt-in regression tests passed locally using the actual recovered archives (duplicate form, transcript mutation, grade mutation, summary mutation, false acceptance, real forms). Archive self-consistency is not cryptographic attestation by an independent custodian; missing source dataset bytes and private acceptance remain external dependencies. No canonical requirement marked accepted. Preserve zero recurring cost, model identity and physical-device gate.
