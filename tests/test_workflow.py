import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from orchestrator import runner


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.root_patch = patch.object(runner, 'ROOT', self.root)
        self.root_patch.start()
        (self.root / 'tasks').mkdir()
        self.task = self.root / 'tasks/test_001.md'
        self.task.write_text(runner.Examples.TASKS['test_001'], encoding='utf-8')

    def tearDown(self):
        self.root_patch.stop()
        self.tmp.cleanup()

    def test_fixture_is_bound_to_original_task(self):
        self.task.write_text('Different statement', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            runner.run(self.task, 1, 1, True)

    def test_failed_candidate_restores_existing_files(self):
        folder = self.root / 'lean/Tasks/test_001'
        folder.mkdir(parents=True)
        (folder / 'Statement.lean').write_text('old statement', encoding='utf-8')
        (folder / 'Proof.lean').write_text('old proof', encoding='utf-8')
        with patch.object(runner, 'verify', return_value={'status': 'FAIL', 'reason': 'Lean error', 'direction': None}):
            self.assertEqual(runner.run(self.task, 1, 1, True), 'failed')
        self.assertEqual((folder / 'Statement.lean').read_text(encoding='utf-8'), 'old statement')
        self.assertEqual((folder / 'Proof.lean').read_text(encoding='utf-8'), 'old proof')

    def test_only_verified_result_gets_success(self):
        outcome = {'status': 'OK', 'reason': '', 'direction': 'proved', 'axioms': []}
        with patch.object(runner, 'verify', return_value=outcome):
            self.assertEqual(runner.run(self.task, 1, 1, True), 'proved')
        self.assertTrue((self.root / 'results/formalizations/test_001.lean').exists())
        self.assertTrue((self.root / 'results/proofs/test_001.lean').exists())
        report = (self.root / 'results/reports/test_001.md').read_text(encoding='utf-8')
        self.assertIn('Axioms: none', report)
        self.assertIn('## Proof structure', report)
        self.assertIn('exact ha.add hb', report)

    def test_uppercase_task_id_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'invalid task id'):
            runner.run(self.root / 'tasks/Test_001.md', 1, 1, True)

    def test_record_redacts_local_paths(self):
        runner.record('test_001', 'verify', outcome={'output': str(self.root / 'lean' / 'Proof.lean')})
        contents = (self.root / 'results/attempts.jsonl').read_text(encoding='utf-8')
        self.assertNotIn(str(self.root), contents)
        self.assertIn('<PROJECT_ROOT>', contents)

    def test_finite_budget_and_lock(self):
        for value in (0, math.nan, math.inf):
            with self.assertRaises(ValueError):
                runner.run(self.task, 1, value, True)
        locks = self.root / 'results/locks'
        locks.mkdir(parents=True)
        (locks / 'workflow.lock').touch()
        with self.assertRaisesRegex(ValueError, 'already running'):
            runner.run(self.task, 1, 1, True)

    def test_partial_requires_verifier_and_is_saved(self):
        class Fixture(runner.Examples):
            def ask(self, role, payload, timeout):
                if role == 'prover':
                    return {'strategy': 'one', 'proof': '', 'lemmas': [
                        {'claim': 'True', 'proof': 'theorem result : Claim := by trivial'}]}
                return super().ask(role, payload, timeout)

        def verify(task, statement, **kwargs):
            return {'status': 'OK', 'direction': 'proved', 'reason': '', 'axioms': []}

        with patch.object(runner, 'Examples', Fixture), patch.object(runner, 'verify', side_effect=verify):
            self.assertEqual(runner.run(self.task, 2, 1, True), 'partial')
        self.assertTrue((self.root / 'results/partial/test_001_partial_2/Proof.lean').exists())
        self.assertFalse((self.root / 'results/proofs/test_001.lean').exists())

    def test_infrastructure_failure_does_not_poison_next_run(self):
        fail = {'status': 'FAIL', 'reason': 'lake not found', 'direction': None}
        success = {'status': 'OK', 'reason': '', 'direction': 'proved', 'axioms': []}
        with patch.object(runner, 'verify', side_effect=[fail, success]) as verifier:
            self.assertEqual(runner.run(self.task, 1, 1, True), 'failed')
            self.assertEqual(runner.run(self.task, 1, 1, True), 'proved')
        self.assertEqual(verifier.call_count, 2)


if __name__ == '__main__':
    unittest.main()
