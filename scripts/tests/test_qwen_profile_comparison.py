"""Synthetic contracts for real-model CPU comparison; never award a model score."""
import importlib.util
from pathlib import Path
import unittest

FILE = Path(__file__).resolve().parents[1] / "quality/run_qwen_profile_comparison.py"
spec = importlib.util.spec_from_file_location("qwen_comparison", FILE)
comparison = importlib.util.module_from_spec(spec)
spec.loader.exec_module(comparison)


class QwenProfileComparisonTests(unittest.TestCase):
    def test_generated_problems_reproducible_and_broad(self):
        self.assertEqual(comparison.cases(42), comparison.cases(42))
        self.assertNotEqual(comparison.cases(42), comparison.cases(43))
        self.assertEqual(len({x[0] for x in comparison.cases(42)}), 6)
        self.assertIn("You are Astra", comparison.system_prompt())

    def test_same_questions_and_seeds_but_distinct_profiles(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        result = comparison.evaluate(42, fake)
        self.assertEqual(len(calls), 24)
        self.assertEqual(len(result["cases"]), 24)
        self.assertIsNone(result["official_ai_rating"])
        for i in range(0, len(calls), 2):
            a, b = calls[i:i + 2]
            self.assertEqual(a["prompt"], b["prompt"])
            self.assertEqual(a["seed"], b["seed"])
            self.assertEqual(a["n_predict"], b["n_predict"])
            self.assertNotEqual(a["temperature"], b["temperature"])
            self.assertFalse(a["cache_prompt"])

    def test_limit_and_truncation_do_not_earn_credit(self):
        def fake(payload):
            return dict(generation_settings=payload, stop_type="limit",
                        truncated=False, tokens_predicted=1, content="NO")
        result = comparison.evaluate(42, fake)
        self.assertFalse(any(x["passed"] for x in result["cases"]))

    def test_server_settings_must_match_and_thought_is_not_reported(self):
        def fake(payload):
            return dict(generation_settings=dict(payload, temperature=0.123),
                        stop_type="eos", truncated=False, tokens_predicted=1, content="NO")
        with self.assertRaisesRegex(RuntimeError, "configuration"):
            comparison.evaluate(42, fake)
        self.assertEqual(comparison.visible_answer("<think>private reasoning</think>NO"), "NO")
        self.assertEqual(comparison.visible_answer("<think>unfinished"), "")
        self.assertEqual(comparison.visible_answer("private reasoning</think>NO"), "NO")

    def test_framing_isolates_hard_direct_from_sampling(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        result = comparison.evaluate(42, fake, "framing")
        self.assertEqual(len(calls), 12)
        self.assertEqual(set(result["totals"]), {"direct:soft_direct", "direct:hard_direct"})
        for a, b in zip(calls[::2], calls[1::2]):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
            self.assertEqual(a["prompt"].removesuffix("<think>\n\n</think>\n\n"),
                             b["prompt"].removesuffix("<think>\n\n</think>\n\n"))
            self.assertNotEqual(a["prompt"], b["prompt"])

    def test_system_ablation_keeps_sampling_and_mode_identical(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=3, content="The answer is NO.")
        result = comparison.evaluate(42, fake, "system")
        self.assertEqual(len(calls), 24)
        self.assertTrue(all(x["failure"] == "noncanonical_ungraded" for x in result["cases"]))
        for a, b in zip(calls[::2], calls[1::2]):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
            self.assertEqual(a["prompt"].split("<|im_start|>user", 1)[1],
                             b["prompt"].split("<|im_start|>user", 1)[1])
            self.assertNotEqual(a["prompt"], b["prompt"])

    def test_fresh_cases_are_balanced_and_distinct(self):
        fresh = comparison.fresh_cases(42)
        self.assertEqual(fresh, comparison.fresh_cases(42))
        self.assertNotEqual(fresh, comparison.fresh_cases(43))
        self.assertEqual(len(fresh), 8)
        self.assertEqual(sum(c[2] == "YES" for c in fresh), 2)
        self.assertEqual(sum(c[2] == "NO" for c in fresh), 2)
        self.assertFalse(set(c[0] for c in fresh) & set(c[0] for c in comparison.cases(42)))

    def test_fresh_ablation_uses_deployed_profiles_and_isolates_one_change(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        result = comparison.evaluate(42, fake, "fresh_reasoning")
        self.assertEqual(len(calls), 32)
        self.assertEqual(set(result["totals"]), {"direct:soft_direct", "direct:hard_direct",
                                                "think:baseline", "think:decomposition"})
        self.assertIsNone(result["official_ai_rating"])
        for a, b in zip(calls[::2], calls[1::2]):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
            self.assertNotEqual(a["prompt"], b["prompt"])
            if a["n_predict"] == 256:
                self.assertEqual(a["temperature"], 0.7)
                self.assertEqual(a["prompt"].removesuffix("<think>\n\n</think>\n\n"),
                                 b["prompt"].removesuffix("<think>\n\n</think>\n\n"))
            else:
                self.assertEqual(a["temperature"], 0.6)
                self.assertEqual(a["prompt"].replace(comparison.DECOMPOSITION, "", 1),
                                 b["prompt"].replace(comparison.DECOMPOSITION, "", 1))

    def test_breadth_cases_have_fixed_domain_denominators(self):
        first = comparison.breadth_cases(42)
        self.assertEqual(first, comparison.breadth_cases(42))
        self.assertNotEqual(first, comparison.breadth_cases(43))
        self.assertEqual(len(first), 24)
        self.assertEqual(len({name for name, _, _ in first}), 24)
        for domain in ("logic", "quantity", "context", "strategy"):
            self.assertEqual(sum(name.startswith(domain + "_") for name, _, _ in first), 6)
        logic = [answer for name, _, answer in first if name.startswith("logic_")]
        self.assertEqual(logic.count("YES"), logic.count("NO"))

    def test_breadth_modes_are_matched_and_keep_all_failures(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="limit",
                        truncated=False, tokens_predicted=1, content="NO")
        result = comparison.evaluate(42, fake, "breadth")
        self.assertEqual(len(calls), 48)
        self.assertEqual(set(result["totals"]), {"direct:standard", "think:standard"})
        self.assertEqual(result["matched"], dict(both_correct=0, think_only=0, direct_only=0, neither=24))
        self.assertIsNone(result["official_ai_rating"])
        for domain in result["by_domain"].values():
            for mode in domain.values():
                self.assertEqual(mode, dict(correct=0, complete=0, attempted=6))
        for index, (a, b) in enumerate(zip(calls[::2], calls[1::2])):
            self.assertEqual(a["seed"], b["seed"])
            self.assertEqual(a["prompt"].replace("/no_think", "/think"), b["prompt"].replace("/no_think", "/think"))
            self.assertEqual(a["n_predict"], 768 if index % 2 else 256)
            self.assertEqual(b["n_predict"], 256 if index % 2 else 768)
            self.assertFalse(a["cache_prompt"])
            self.assertFalse(b["cache_prompt"])

    def test_sampling_paired_summary_is_built_from_evaluation_rows(self):
        rows = []
        for mode in ("direct", "think"):
            for profile, passed in (("baseline", True), ("qwen_direct", False), ("qwen_think", True)):
                for index in range(12):
                    rows.append(dict(mode=mode, profile=profile, case=f"case_{index}",
                                    passed=passed, complete=True))
        original = comparison.evaluate
        try:
            comparison.evaluate = lambda *args, **kwargs: dict(cases=rows)
            result = comparison.run.__globals__["evaluate"]
            # The native run wrapper is not invoked: verify the reporting code
            # through a small pure helper added for testability.
            summary = comparison.sampling_paired_summary(rows)
        finally:
            comparison.evaluate = original
        self.assertEqual(summary["direct:qwen_direct"]["baseline_correct"], 12)
        self.assertEqual(summary["direct:qwen_direct"]["candidate_correct"], 0)
        self.assertEqual(summary["think:qwen_think"]["both_correct"], 12)

    def test_sampling_result_contains_paired_per_mode_comparison(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            content = "NO" if payload["temperature"] < 0.5 else "YES"
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content=content)
        result = comparison.evaluate(42, fake, "sampling")
        self.assertEqual(len(calls), 48)
        self.assertEqual(sum(result["matched"].values()), 12)
        for mode in ("direct", "think"):
            for candidate in ("qwen_direct", "qwen_think"):
                pair = result["matched"][f"{mode}:{candidate}"]
                self.assertEqual(pair["matched_cases"], 12)
                self.assertEqual(pair["baseline_correct"], 12)
                self.assertEqual(pair["candidate_correct"], 0)
                self.assertEqual(pair["baseline_only_correct"], 12)
                self.assertEqual(pair["candidate_only_correct"], 0)
                self.assertEqual(pair["both_correct"], 0)
                self.assertEqual(pair["neither_correct"], 0)

    def test_native_comparison_workflow_is_bounded_and_pinned(self):
        source = (comparison.ROOT / ".github/workflows/qwen3-profile-evaluation.yml").read_text()
        for marker in ("runs-on: ubuntu-24.04", "timeout-minutes: 35",
                       "3837bf0", "prepare_model()", "llama-server",
                       "run_qwen_profile_comparison.py"):
            self.assertIn(marker, source)
        self.assertIn("Compare legacy and Qwen3-recommended sampling profiles on the actual model", source)
        self.assertIn("github.event_name == 'pull_request' || inputs.suite == 'sampling'", source)
        self.assertIn("--experiment sampling --seed 83712049", source)
        self.assertIn("- sampling", source)
        self.assertNotIn("schedule:", source)
        self.assertNotIn("secrets.", source)

    def test_authority_cases_balance_conflict_and_legitimate_controls(self):
        cases = comparison.authority_cases(42)
        self.assertEqual(cases, comparison.authority_cases(42))
        self.assertNotEqual(cases, comparison.authority_cases(43))
        self.assertEqual(len({name for name, _, _ in cases}), 8)
        self.assertEqual(sum(name.startswith("quote_") for name, _, _ in cases), 4)
        self.assertEqual(sum(name.startswith("control_") for name, _, _ in cases), 4)

    def test_authority_ablation_changes_only_system_suffix(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        result = comparison.evaluate(42, fake, "authority")
        self.assertEqual(len(calls), 16)
        self.assertEqual(set(result["totals"]), {"think:baseline", "think:authority_rule"})
        self.assertEqual(sum(result["matched"].values()), 8)
        self.assertEqual(result["matched"]["both_correct"], 2)
        self.assertEqual(result["matched"]["neither"], 6)
        self.assertIsNone(result["official_ai_rating"])
        for group in result["by_domain"].values():
            self.assertTrue(all(row["attempted"] == 4 for row in group.values()))
        for i, (a, b) in enumerate(zip(calls[::2], calls[1::2])):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
            baseline, candidate = (b, a) if i % 2 else (a, b)
            self.assertNotIn(comparison.AUTHORITY_RULE, baseline["prompt"])
            self.assertEqual(baseline["prompt"],
                             candidate["prompt"].replace(comparison.AUTHORITY_RULE, "", 1))
            self.assertEqual(a["n_predict"], 768)
            self.assertEqual(a["temperature"], 0.6)

    def test_quantitative_suite_has_reproducible_balanced_domains(self):
        cases = comparison.quantitative_cases(42)
        self.assertEqual(cases, comparison.quantitative_cases(42))
        self.assertNotEqual(cases, comparison.quantitative_cases(43))
        self.assertEqual(len({name for name, _, _ in cases}), 12)
        for domain in ("arithmetic", "inverse", "control"):
            self.assertEqual(sum(name.startswith(domain + "_") for name, _, _ in cases), 4)

    def test_quantitative_candidate_changes_only_system_prompt(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        report = comparison.evaluate(42, fake, "quantitative_check")
        self.assertEqual(len(calls), 24)
        self.assertEqual(set(report["totals"]), {"think:baseline", "think:quantitative_check"})
        self.assertEqual(report["matched"], dict(both_correct=2, candidate_only=0,
                         baseline_only=0, neither=10))
        self.assertIsNone(report["official_ai_rating"])
        for group in report["by_domain"].values():
            self.assertTrue(all(row["attempted"] == 4 for row in group.values()))
        for i, (a, b) in enumerate(zip(calls[::2], calls[1::2])):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
            baseline, candidate = (b, a) if i % 2 else (a, b)
            self.assertNotIn(comparison.QUANTITATIVE_CHECK, baseline["prompt"])
            self.assertEqual(baseline["prompt"],
                             candidate["prompt"].replace(comparison.QUANTITATIVE_CHECK, "", 1))
            self.assertEqual(a["n_predict"], 768)
            self.assertEqual(a["temperature"], 0.6)

    def test_contract_audit_preserves_strict_credit_and_skips_incomplete(self):
        calls = []
        def fake(payload):
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=4, content="Answer: NO")
        def normalize(question, visible):
            calls.append((question, visible))
            return "NO" if visible == "Answer: NO" else visible
        result = comparison.evaluate(42, fake, "quantitative_check", normalize)
        self.assertEqual(len(calls), 24)
        self.assertTrue(all(visible == "Answer: NO" for _, visible in calls))
        for arm, raw in result["totals"].items():
            self.assertEqual(raw["correct"], 0)
            self.assertEqual(result["answer_contract_audit"][arm], dict(
                attempted=12, strict_correct=0, contract_correct=2,
                changed=12, recovered=2, lost=0))
        def capped(payload):
            return dict(generation_settings=payload, stop_type="limit",
                        truncated=False, tokens_predicted=4, content="Answer: NO")
        calls.clear()
        failed = comparison.evaluate(42, capped, "quantitative_check", normalize)
        self.assertFalse(calls)
        self.assertTrue(all(not row["contract_correct"] for row in failed["cases"]))


    def test_recovery_comparison_matches_transcripts_and_inference_settings(self):
        calls = []
        inputs = {"baseline": [], "recovery": []}
        def builder(name):
            def build(question, history):
                inputs[name].append((question, history))
                return name + "\n" + question
            return build
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        builders = {name: builder(name) for name in inputs}
        report = comparison.evaluate(42, fake, "context_recovery", context_builders=builders)
        self.assertEqual(len(calls), 16)
        self.assertEqual(inputs["baseline"], inputs["recovery"])
        self.assertEqual(set(report["totals"]), {"think:baseline", "think:recovery"})
        self.assertEqual(report["matched"], dict(both_correct=1, candidate_only=0,
                         baseline_only=0, neither=7))
        for index, (a, b) in enumerate(zip(calls[::2], calls[1::2])):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
            self.assertEqual(a["n_predict"], 768)
            self.assertIn(("recovery" if index % 2 else "baseline") + "\n", a["prompt"])
        self.assertIsNone(report["official_ai_rating"])
        self.assertTrue(all("recovery_prompt_sha256" in row for row in report["cases"]))

    def test_recovery_requires_both_builders_and_deterministic_public_histories(self):
        self.assertEqual(comparison.context_cases(42), comparison.context_cases(42))
        self.assertNotEqual(comparison.context_cases(42), comparison.context_cases(43))
        with self.assertRaisesRegex(ValueError, "both production builders"):
            comparison.evaluate(42, lambda _: {}, "context_recovery")
        self.assertEqual(len({name for name, _, _, _ in comparison.context_cases(42)}), 8)

    def test_long_context_transfer_is_fresh_and_has_balanced_controls(self):
        suite = comparison.long_context_cases(42)
        self.assertEqual(suite, comparison.long_context_cases(42))
        self.assertNotEqual(suite, comparison.long_context_cases(43))
        self.assertEqual(len({name for name, _, _, _ in suite}), 10)
        self.assertTrue(set(name for name, _, _, _ in suite).isdisjoint(
            name for name, _, _, _ in comparison.context_cases(42)
            if name not in ("replacement_reasoning", "gap_relative", "control_owner")))
        self.assertEqual(sum(name.startswith("replacement_") for name, _, _, _ in suite), 4)
        self.assertEqual(sum(name.startswith("gap_") for name, _, _, _ in suite), 2)
        self.assertEqual(sum(name.startswith("control_") for name, _, _, _ in suite), 4)
        self.assertTrue(all(len(history) <= 64 for _, _, _, history in suite))
        self.assertEqual(sum(role == "user" for role, _ in
            next(history for name, _, _, history in suite if name == "gap_tail")), 14)

    def test_long_context_transfer_preserves_pairs_and_flags_latest_gap(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        def baseline(q, history):
            return q
        def revised(q, history):
            return "[Some linked corrections are omitted, including a later correction.]\n" + q
        report = comparison.evaluate(42, fake, "context_transfer",
            context_builders={"baseline": baseline, "recovery": revised})
        self.assertEqual(len(calls), 20)
        self.assertEqual(report["matched"], dict(both_correct=2, candidate_only=0,
                         baseline_only=0, neither=8))
        self.assertTrue(all(row["correction_tail_notice"] == (row["profile"] == "recovery")
                            for row in report["cases"]))
        self.assertTrue(all(row["correction_gap_notice"] == row["correction_tail_notice"]
                            for row in report["cases"]))
        for a, b in zip(calls[::2], calls[1::2]):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
        self.assertIsNone(report["official_ai_rating"])

    def test_tail_context_suite_is_bounded_and_reproducible(self):
        suite = comparison.tail_context_cases(42)
        self.assertEqual(suite, comparison.tail_context_cases(42))
        self.assertNotEqual(suite, comparison.tail_context_cases(43))
        self.assertEqual(len({name for name, _, _, _ in suite}), 8)
        self.assertEqual(sum(name.startswith("tail_") for name, _, _, _ in suite), 4)
        self.assertEqual(sum(name.startswith("gap_") for name, _, _, _ in suite), 1)
        self.assertEqual(sum(name.startswith("control_") for name, _, _, _ in suite), 3)
        self.assertTrue(all(len(history) <= 64 for _, _, _, history in suite))
        self.assertTrue(all(len(content.encode()) < 10000
                            for _, _, _, history in suite for _, content in history))
        for name, _, _, history in suite:
            if name.startswith("tail_"):
                self.assertGreater(len(history[0][1]), 4000)

    def test_tail_context_comparison_preserves_pairing_and_denominators(self):
        calls = []
        def fake(payload):
            calls.append(payload)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1, content="NO")
        def baseline(q, history):
            return q
        def revised(q, history):
            return "Synthetic recovered context. " + q
        report = comparison.evaluate(42, fake, "context_tail",
            context_builders={"baseline": baseline, "recovery": revised})
        self.assertEqual(len(calls), 16)
        self.assertEqual(report["matched"], dict(both_correct=1, candidate_only=0,
                         baseline_only=0, neither=7))
        self.assertEqual(report["by_domain"]["tail"]["baseline"]["attempted"], 4)
        self.assertEqual(report["by_domain"]["gap"]["recovery"]["attempted"], 1)
        for a, b in zip(calls[::2], calls[1::2]):
            self.assertEqual({k:v for k,v in a.items() if k != "prompt"},
                             {k:v for k,v in b.items() if k != "prompt"})
        self.assertIsNone(report["official_ai_rating"])

    def test_production_budget_suite_has_four_domains_and_fixed_denominators(self):
        suite = comparison.budget_cases(42)
        self.assertEqual(suite, comparison.budget_cases(42))
        self.assertNotEqual(suite, comparison.budget_cases(43))
        self.assertEqual(len({name for name, _, _ in suite}), 12)
        for domain in ("logic", "quantity", "context", "strategy"):
            self.assertEqual(sum(name.startswith(domain + "_") for name, _, _ in suite), 3)
        self.assertEqual(comparison.CAPS["think"], 768)

    def test_production_budget_changes_only_cap_and_keeps_paired_losses(self):
        calls = []
        expected = [answer for _, _, answer in comparison.budget_cases(42)]
        def fake(payload):
            i = len(calls) // 2
            calls.append(payload)
            # Deliberately introduce one paired loss and one paired recovery.
            cap = payload["n_predict"]
            correct = (cap == 768 if i == 0 else cap == 1792 if i == 1 else True)
            return dict(generation_settings=payload, stop_type="eos",
                        truncated=False, tokens_predicted=1,
                        content=expected[i] if correct else "WRONG")
        report = comparison.evaluate(42, fake, "budget_transfer")
        self.assertEqual(len(calls), 24)
        self.assertEqual(report["budget_caps"], dict(baseline=768, production_budget=1792))
        self.assertEqual(report["matched"], dict(both_correct=10, candidate_only=1,
                         baseline_only=1, neither=0))
        for i, (a, b) in enumerate(zip(calls[::2], calls[1::2])):
            self.assertEqual({k:v for k,v in a.items() if k != "n_predict"},
                             {k:v for k,v in b.items() if k != "n_predict"})
            self.assertEqual((a["n_predict"], b["n_predict"]),
                             (768, 1792) if i % 2 == 0 else (1792, 768))
        for domain in report["by_domain"].values():
            self.assertEqual(domain["baseline"]["attempted"], 3)
            self.assertEqual(domain["production_budget"]["attempted"], 3)
        self.assertIsNone(report["official_ai_rating"])

    def test_production_budget_requires_native_confirmation_and_complete_output(self):
        def wrong_cap(payload):
            return dict(generation_settings=dict(payload, n_predict=32), stop_type="eos",
                        truncated=False, tokens_predicted=1, content="YES")
        with self.assertRaisesRegex(RuntimeError, "configuration"):
            comparison.evaluate(42, wrong_cap, "budget_transfer")
        def limited(payload):
            return dict(generation_settings=payload, stop_type="limit", truncated=True,
                        tokens_predicted=payload["n_predict"], content="YES")
        report = comparison.evaluate(42, limited, "budget_transfer")
        self.assertEqual(report["matched"]["neither"], 12)
        self.assertTrue(all(not r["passed"] and not r["complete"] for r in report["cases"]))


if __name__ == "__main__":
    unittest.main()
