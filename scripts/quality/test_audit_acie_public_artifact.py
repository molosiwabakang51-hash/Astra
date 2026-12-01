"""Opt-in archive audit regression tests; no model or network needed."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from audit_acie_public_artifact import audit, reconcile


@unittest.skipUnless(os.getenv('ACIE_PUBLIC_ARCHIVE_A') and os.getenv('ACIE_PUBLIC_ARCHIVE_B'), 'supply archived forms A and B')
class ArchiveAuditTests(unittest.TestCase):
    def setUp(self):
        self.a = Path(os.environ['ACIE_PUBLIC_ARCHIVE_A'])
        self.b = Path(os.environ['ACIE_PUBLIC_ARCHIVE_B'])

    def mutate(self, member, edit):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dest = Path(tmp.name) / 'changed.zip'
        with ZipFile(self.a) as src, ZipFile(dest, 'w') as out:
            for name in src.namelist():
                raw = src.read(name)
                out.writestr(name, edit(raw) if name == member else raw)
        return dest

    def test_real_forms(self):
        result = reconcile([self.a, self.b])
        self.assertEqual([x['form'] for x in result['forms']], ['A', 'B'])
        self.assertIsNone(result['pooled_score'])
        self.assertIsNone(result['independent_rating'])
        self.assertTrue(all(x['replay_exact'] for x in result['forms']))

    def test_duplicate_form(self):
        with self.assertRaisesRegex(ValueError, 'duplicate form'):
            reconcile([self.a, self.a])

    def test_transcript_tamper(self):
        with self.assertRaisesRegex(ValueError, 'execution digest'):
            audit(self.mutate('base/private-transcripts.jsonl', lambda b: b + b'\n'))

    def test_grade_tamper(self):
        def edit(raw):
            rows = json.loads(raw)
            rows[0]['correct'] = not rows[0]['correct']
            return json.dumps(rows).encode()
        with self.assertRaisesRegex(ValueError, 'raw/grade discrepancy'):
            audit(self.mutate('base.json', edit))

    def test_summary_tamper(self):
        def edit(raw):
            report = json.loads(raw)
            report['results']['arc']['correct'] += 1
            return json.dumps(report).encode()
        with self.assertRaisesRegex(ValueError, 'summary discrepancy'):
            audit(self.mutate('report.json', edit))

    def test_false_acceptance(self):
        def edit(raw):
            report = json.loads(raw)
            report['official_ai_rating'] = 90
            return json.dumps(report).encode()
        with self.assertRaisesRegex(ValueError, 'invalid acceptance claim'):
            audit(self.mutate('report.json', edit))


if __name__ == '__main__':
    unittest.main()
