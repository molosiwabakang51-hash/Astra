import pathlib, sys, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "quality"))
import qwen_retention_curriculum as q
import qwen_history_lure_contrastive as history
import qwen_full_answer_retention as heldout
import screen_qwen_retention_gradient_conflicts as screen

class RetentionCurriculumTests(unittest.TestCase):
    def test_balanced_disjoint_train_curriculum(self):
        rows = q.curriculum()
        self.assertEqual(len(rows), 24)
        self.assertEqual({d: sum(r.domain == d for r in rows) for d in ("knowledge", "language", "arithmetic", "grounding")},
                         {"knowledge": 6, "language": 6, "arithmetic": 6, "grounding": 6})
        self.assertEqual(len({r.question for r in rows}), 24)
        self.assertFalse({r.question for r in rows} & {r.question for r in heldout.cases()})
        self.assertFalse({r.question for r in rows} & {c.initial for c in history.suite(True)})
        self.assertEqual(q.digest(rows), q.digest(q.curriculum()))


    def test_conflict_matching_is_deterministic_and_thresholded(self):
        matrix = [[-0.5, -0.2, 0.0], [-0.4, 0.0, 0.0], [0.0, 0.0, 0.5]]
        pairs, count = screen.matching(matrix)
        self.assertEqual((pairs, count), ([1, 0, 2], 2))
        self.assertEqual(screen.matching(matrix), (pairs, count))
        self.assertEqual(screen.matching([[-0.049]]), ([0], 0))
        with self.assertRaises(ValueError):
            screen.matching([[float("nan")]])

    def test_answer_and_prompt_contract(self):
        class Tokenizer:
            eos_token_id = 99
            def apply_chat_template(self, messages, **kwargs):
                assert messages[0]["role"] == "system"
                assert messages[1]["role"] == "user"
                assert kwargs["add_generation_prompt"]
                return [1, 2, 3]
            def encode(self, text, **kwargs):
                return [ord(c) for c in text]
        tok = Tokenizer()
        ids, labels, prefix = q.encode(tok, q.curriculum()[0])
        self.assertEqual(ids[:len(prefix)], prefix)
        self.assertEqual(labels[:len(prefix)], [-100] * len(prefix))
        self.assertEqual(ids[-1], tok.eos_token_id)
        self.assertEqual(labels[-1], tok.eos_token_id)

    def test_missing_eos_is_rejected(self):
        class NoEos:
            eos_token_id = None
        with self.assertRaises(ValueError):
            q.encode(NoEos(), q.curriculum()[0])

if __name__ == "__main__":
    unittest.main()
