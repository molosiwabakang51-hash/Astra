"""Experimental loop policy must be disabled by default and fail closed."""
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[2]/"android/app/src/main/java/com/astra/agent"
BRAIN=(ROOT/"AstraOnDeviceBrain.kt").read_text()
class ExperimentalRepetitionGuardTests(unittest.TestCase):
    def test_opt_in_excludes_raw_routes(self):
        self.assertIn("private val experimentalRepetitionGuard: Boolean = false",BRAIN)
        self.assertIn("experimentalRepetitionGuard && !modelOnly && !diagnosticIsolated",BRAIN)
        main=(ROOT/"MainActivity.kt").read_text()
        self.assertNotIn("experimentalRepetitionGuard = true",main)
    def test_abort_before_answer_append_and_invalidate_on_unwind(self):
        start=BRAIN.index("if (repetitionGuard?.accept(part) == true)")
        stop=BRAIN.index("answer.append(part)",start)
        self.assertIn("requestGenerationStop()",BRAIN[start:stop])
        self.assertIn("throw AstraRepetitionGuard.Detected()",BRAIN[start:stop])
        start=BRAIN.index("catch (loop: AstraRepetitionGuard.Detected)")
        stop=BRAIN.index("catch (linkage: LinkageError)",start)
        body=BRAIN[start:stop]
        self.assertIn("session.invalidate()",body)
        self.assertIn("loadedModelPath = null",body)
        self.assertIn("Outcome.REPETITION_LOOP",body)
        self.assertIn("AstraInterruptedReply.REPETITIVE_REPLY",body)
        self.assertNotIn("recordCompletedTurn",body)
if __name__=="__main__":unittest.main()
