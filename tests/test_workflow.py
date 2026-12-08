import math
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import threading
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
                    if 'partial_lemma' in payload:
                        return {'strategy': 'partial', 'proof': 'theorem result : Claim := by trivial'}
                    return {'strategy': 'one', 'proof': '', 'lemmas': [
                        {'claim': 'True', 'proof': 'theorem result : Claim := by trivial'}]}
                return super().ask(role, payload, timeout)

        def verify(task, statement, **kwargs):
            return {'status': 'OK', 'direction': 'proved', 'reason': '', 'axioms': []}

        with patch.object(runner, 'Examples', Fixture), patch.object(runner, 'verify', side_effect=verify):
            self.assertEqual(runner.run(self.task, 2, 1, True), 'partial')
        self.assertTrue((self.root / 'results/partial/test_001_partial_2/Proof.lean').exists())
        self.assertFalse((self.root / 'results/proofs/test_001.lean').exists())

    def test_partial_strategies_are_parallel_bounded_and_isolated(self):
        barrier = threading.Barrier(2, timeout=3)
        calls = []
        class Fixture(runner.Examples):
            def ask(self, role, payload, timeout):
                if role == 'prover' and 'partial_lemma' in payload:
                    index = payload['strategy_index']
                    barrier.wait()
                    return {'strategy': f'lemma_{index}', 'proof':
                        'theorem result : Claim := by sorry' if index == 0 else 'theorem result : Claim := by trivial'}
                if role == 'prover':
                    return {'strategy': 'main', 'proof': 'theorem result : Claim := by sorry',
                            'lemmas': [{'claim': 'True'}]}
                return super().ask(role, payload, timeout)

        def verify(task, statement, **kwargs):
            proof = (self.root / 'lean/Tasks' / task / 'Proof.lean').read_text(encoding='utf-8')
            calls.append((task, proof))
            if '_partial_' in task:
                self.assertFalse((self.root / 'lean/Tasks/test_001/Proof.lean').exists())
            return {'status': 'FAIL' if 'sorry' in proof else 'OK', 'direction': None if 'sorry' in proof else 'proved',
                    'reason': 'forbidden sorry' if 'sorry' in proof else '', 'axioms': []}

        with patch.object(runner, 'Examples', Fixture), patch.object(runner, 'verify', side_effect=verify):
            self.assertEqual(runner.run(self.task, 3, 1, True), 'partial')
        self.assertEqual(len(calls), 3)
        self.assertIn('sorry', calls[1][1])
        self.assertIn('trivial', calls[2][1])
        self.assertFalse((self.root / 'lean/Tasks/test_001/Proof.lean').exists())

    def test_verified_partial_is_supplied_to_next_main_search(self):
        supplied = []
        class Fixture(runner.Examples):
            def ask(self, role, payload, timeout):
                if role == 'prover' and 'partial_lemma' in payload:
                    return {'strategy': 'partial', 'proof': 'theorem result : Claim := by trivial'}
                if role == 'prover':
                    if payload.get('verified_partial_lemmas'):
                        supplied.extend(payload['verified_partial_lemmas'])
                        return {'strategy': 'using_partial', 'proof': 'theorem result : Claim := by trivial'}
                    return {'strategy': f"main_{payload['strategy_index']}", 'proof': 'theorem result : Claim := by sorry',
                            'lemmas': [{'claim': 'True'}]}
                return super().ask(role, payload, timeout)

        def verify(task, statement, **kwargs):
            proof = (self.root / 'lean/Tasks' / task / 'Proof.lean').read_text(encoding='utf-8')
            return {'status': 'FAIL' if 'sorry' in proof else 'OK', 'direction': None if 'sorry' in proof else 'proved',
                    'reason': 'forbidden sorry' if 'sorry' in proof else '', 'axioms': []}

        with patch.object(runner, 'Examples', Fixture), patch.object(runner, 'verify', side_effect=verify):
            self.assertEqual(runner.run(self.task, 5, 1, True), 'proved')
        self.assertEqual(supplied[0]['claim'], 'True')
        self.assertIn('trivial', supplied[0]['proof'])

    def test_infrastructure_failure_does_not_poison_next_run(self):
        fail = {'status': 'FAIL', 'reason': 'lake not found', 'direction': None}
        success = {'status': 'OK', 'reason': '', 'direction': 'proved', 'axioms': []}
        with patch.object(runner, 'verify', side_effect=[fail, success]) as verifier:
            self.assertEqual(runner.run(self.task, 1, 1, True), 'failed')
            self.assertEqual(runner.run(self.task, 1, 1, True), 'proved')
        self.assertEqual(verifier.call_count, 2)

    def test_normal_cli_uses_mock_codex_and_explicit_mock_lean_verdict(self):
        # Exercise actual subprocess invocation with a fake Codex executable.
        responses = {
            'Research the mathematical task': {'notes': 'Simple reflexivity.'},
            'Translate the entire user task': {'claim': '∀ n : ℕ, n = n'},
            'Independently compare': {'approved': True, 'feedback': 'Faithful.'},
            'Search small cases': {'observation': 'No witness.', 'proof': '', 'search_spec': None},
            'Find a complete proof': {'strategy': 'reflexivity', 'explanation': 'Reflexivity.',
                                      'proof': 'theorem result : Claim := by\n  intro n\n  rfl', 'lemmas': []},
            'Summarize only': {'notes': 'Verified with a mock verifier in this test.'},
        }

        source_agents = Path(runner.__file__).resolve().parents[1] / 'agents'
        shutil.copytree(source_agents, self.root / 'agents')
        task = self.root / 'tasks/fresh_task.md'
        task.write_text('Every natural number is equal to itself.\n', encoding='utf-8')
        fixture = self.root / 'mock_codex.py'
        fixture.write_text('import json, os, pathlib, sys\n'
            f'responses = {responses!r}\n'
            'assert "--ignore-user-config" in sys.argv and "read-only" in sys.argv\n'
            'assert all(name in sys.argv for name in ("shell_tool", "apps", "plugins", "multi_agent_v2"))\n'
            'prompt = sys.stdin.buffer.read().decode("utf-8")\n'
            'role = next(key for key in responses if key in prompt)\n'
            'with open(os.environ["MOCK_CODEX_LOG"], "a", encoding="utf-8") as log: log.write(role + "\\n")\n'
            'pathlib.Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text(json.dumps(responses[role]), encoding="utf-8")\n', encoding='utf-8')
        if os.name == 'nt':
            executable = self.root / 'mock_codex.cmd'
            executable.write_text(f'@"{sys.executable}" "{fixture}" %*\n', encoding='utf-8')
        else:
            executable = self.root / 'mock_codex'
            executable.write_text(f'#!{sys.executable}\n' + fixture.read_text(encoding='utf-8'), encoding='utf-8')
            executable.chmod(0o755)
        mock_lean = {'status': 'OK', 'direction': 'proved', 'reason': '', 'axioms': []}
        log = self.root / 'calls.log'
        env = {'MATH_AGENT_CODEX': str(executable), 'MOCK_CODEX_LOG': str(log)}
        with patch.dict(os.environ, env), patch.object(runner, 'verify', return_value=mock_lean) as verifier:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = runner.main(['run', str(task), '--max-iters', '1', '--budget-minutes', '1'])
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue().strip(), 'proved')
        verifier.assert_called_once()
        self.assertEqual(set(log.read_text(encoding='utf-8').splitlines()), set(responses))
        self.assertIn('Status: **proved**', (self.root / 'results/reports/fresh_task.md').read_text(encoding='utf-8'))

    def test_codex_timeout_kills_process_tree(self):
        source_agents = Path(runner.__file__).resolve().parents[1] / 'agents'
        shutil.copytree(source_agents, self.root / 'agents')
        process = unittest.mock.Mock()
        process.pid = 12345
        process.poll.return_value = None
        process.communicate.side_effect = [subprocess.TimeoutExpired('codex', 0.1), (b'', b'')]
        with patch.dict(os.environ, {'MATH_AGENT_CODEX': 'fake_codex'}), patch.object(runner.subprocess, 'Popen', return_value=process):
            if os.name == 'nt':
                with patch.object(runner.subprocess, 'run') as kill_tree:
                    with self.assertRaises(TimeoutError):
                        runner.Model(1).ask('researcher', {'task': 'x'}, 0.1)
                    self.assertEqual(kill_tree.call_args.args[0][:3], ['taskkill', '/PID', '12345'])
            else:
                with patch.object(runner.os, 'killpg') as kill_tree:
                    with self.assertRaises(TimeoutError):
                        runner.Model(1).ask('researcher', {'task': 'x'}, 0.1)
                    kill_tree.assert_called_once()
        process.kill.assert_called_once()


if __name__ == '__main__':
    unittest.main()
