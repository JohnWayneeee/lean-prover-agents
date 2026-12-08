import math
import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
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

    def test_normal_cli_uses_local_model_and_explicit_mock_lean_verdict(self):
        # Exercise the actual HTTP model client and CLI with no external service.
        requests_seen = []
        responses = {
            'Research the mathematical task': {'notes': 'Simple reflexivity.'},
            'Translate the entire user task': {'claim': '∀ n : ℕ, n = n'},
            'Independently compare': {'approved': True, 'feedback': 'Faithful.'},
            'Search small cases': {'observation': 'No witness.', 'proof': '', 'search_spec': None},
            'Find a complete proof': {'strategy': 'reflexivity', 'explanation': 'Reflexivity.',
                                      'proof': 'theorem result : Claim := by\n  intro n\n  rfl', 'lemmas': []},
            'Summarize only': {'notes': 'Verified with a mock verifier in this test.'},
        }

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                system = payload['messages'][0]['content']
                role = next(key for key in responses if key in system)
                requests_seen.append(role)
                content = json.dumps({'choices': [{'message': {'content': json.dumps(responses[role])}}]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_):
                pass

        source_agents = Path(runner.__file__).resolve().parents[1] / 'agents'
        shutil.copytree(source_agents, self.root / 'agents')
        task = self.root / 'tasks/fresh_task.md'
        task.write_text('Every natural number is equal to itself.\n', encoding='utf-8')
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        mock_lean = {'status': 'OK', 'direction': 'proved', 'reason': '', 'axioms': []}
        env = {'MATH_AGENT_MODEL': 'local-test-model', 'MATH_AGENT_API_KEY': 'local-test-key',
               'MATH_AGENT_API_URL': f'http://127.0.0.1:{server.server_port}/v1'}
        try:
            with patch.dict(os.environ, env), patch.object(runner, 'verify', return_value=mock_lean) as verifier:
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    code = runner.main(['run', str(task), '--max-iters', '1', '--budget-minutes', '1'])
            self.assertEqual(code, 0)
            self.assertEqual(output.getvalue().strip(), 'proved')
            verifier.assert_called_once()
            self.assertEqual(set(requests_seen), set(responses))
            self.assertIn('Status: **proved**', (self.root / 'results/reports/fresh_task.md').read_text(encoding='utf-8'))
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


if __name__ == '__main__':
    unittest.main()
