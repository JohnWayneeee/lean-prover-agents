import subprocess
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from scripts.check_no_sorry import scan
from scripts.verifier import _run_command, validate_sources, verify

STATEMENT = 'import Mathlib\nnamespace Tasks.test_001\ndef Claim : Prop := True\nend Tasks.test_001\n'
PROOF = 'import Tasks.test_001.Statement\nnamespace Tasks.test_001\ntheorem result : Claim := by trivial\nend Tasks.test_001\n'


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.task = self.root / 'Tasks' / 'test_001'
        self.task.mkdir(parents=True)
        (self.task / 'Statement.lean').write_text(STATEMENT, encoding='utf-8')
        (self.task / 'Proof.lean').write_text(PROOF, encoding='utf-8')

    def tearDown(self): self.tmp.cleanup()

    def test_scanner_ignores_nested_comments_and_strings(self):
        (self.root / 'Example.lean').write_text('-- sorry\n/- x /- admit -/ -/\n#check "unsafe"\n', encoding='utf-8')
        self.assertEqual(scan(self.root), [])

    def test_scanner_rejects_all_forbidden_words(self):
        for word in ('sorry', 'admit', 'native_decide', 'axiom', 'unsafe', 'implemented_by'):
            with self.subTest(word=word):
                (self.root / 'Bad.lean').write_text(word, encoding='utf-8')
                self.assertTrue(scan(self.root))

    def test_scanner_excludes_lake(self):
        hidden = self.root / '.lake'; hidden.mkdir()
        (hidden / 'Bad.lean').write_text('sorry', encoding='utf-8')
        self.assertEqual(scan(self.root), [])

    @patch('scripts.check_no_sorry.os.walk')
    def test_scanner_prunes_lake(self, walk):
        dirs = ['.lake', 'Tasks']
        walk.return_value = iter([(str(self.root), dirs, [])])
        scan(self.root)
        self.assertEqual(dirs, ['Tasks'])

    def test_directions(self):
        self.assertEqual(validate_sources('test_001', STATEMENT, PROOF), 'proved')
        self.assertEqual(validate_sources('test_001', STATEMENT, PROOF.replace(': Claim :=', ': ¬ Claim :=')), 'disproved')

    def test_forbidden_proofs(self):
        for body in ('sorry', 'admit', 'native_decide', 'by run_tac foo', 'by\n  exact True.intro\n#eval IO.println 1', 'by\n  exact True.intro\naxiom Claim : Prop'):
            with self.subTest(body=body):
                proof = PROOF.replace('by trivial', body)
                (self.task / 'Proof.lean').write_text(proof, encoding='utf-8')
                self.assertEqual(verify('test_001', STATEMENT, lean_dir=self.root)['status'], 'FAIL')

    def test_rejects_wrong_result_or_modified_statement(self):
        self.assertEqual(verify('../x', STATEMENT, lean_dir=self.root)['status'], 'FAIL')
        self.assertEqual(verify('test_001', STATEMENT + ' ', lean_dir=self.root)['status'], 'FAIL')
        (self.task / 'Proof.lean').write_text(PROOF.replace(': Claim :=', ': True :='), encoding='utf-8')
        self.assertEqual(verify('test_001', STATEMENT, lean_dir=self.root)['status'], 'FAIL')

    @patch('scripts.verifier.shutil.which', return_value='lake')
    @patch('scripts.verifier._run_command')
    def test_other_theorem_axiom_report_is_rejected(self, run, which):
        run.side_effect = [subprocess.CompletedProcess([], 0, '', ''), subprocess.CompletedProcess([], 0, '', ''), subprocess.CompletedProcess([], 0, "'Other.result' does not depend on any axioms\n", '')]
        self.assertEqual(verify('test_001', STATEMENT, lean_dir=self.root)['reason'], 'could not parse Lean axiom report')

    @patch('scripts.verifier.shutil.which', return_value='lake')
    @patch('scripts.verifier._run_command')
    def test_success_and_axiom_rejection(self, run, which):
        run.side_effect = [subprocess.CompletedProcess([], 0, '', ''), subprocess.CompletedProcess([], 0, '', ''), subprocess.CompletedProcess([], 0, "'Tasks.test_001.result' depends on axioms: [propext, Classical.choice]\n", '')]
        result = verify('test_001', STATEMENT, lean_dir=self.root)
        self.assertEqual((result['status'], result['direction']), ('OK', 'proved'))
        self.assertEqual(result['axioms'], ['propext', 'Classical.choice'])
        run.side_effect = [subprocess.CompletedProcess([], 0, '', ''), subprocess.CompletedProcess([], 0, '', ''), subprocess.CompletedProcess([], 0, "'Tasks.test_001.result' depends on axioms: [evil]\n", '')]
        self.assertEqual(verify('test_001', STATEMENT, lean_dir=self.root)['status'], 'FAIL')

    @patch('scripts.verifier.shutil.which', return_value='lake')
    @patch('scripts.verifier._run_command', side_effect=subprocess.TimeoutExpired('lake', 1))
    def test_timeout(self, run, which):
        self.assertEqual(verify('test_001', STATEMENT, lean_dir=self.root)['reason'], 'verification timeout')

    @unittest.skipUnless(os.name == 'nt', 'Windows process tree handling')
    @patch('scripts.verifier.subprocess.run')
    @patch('scripts.verifier.subprocess.Popen')
    def test_timeout_kills_windows_process_tree(self, popen, run):
        proc = MagicMock(pid=1234)
        proc.communicate.side_effect = [subprocess.TimeoutExpired('lake', 1), ('', '')]
        proc.poll.return_value = None
        popen.return_value = proc
        with self.assertRaises(subprocess.TimeoutExpired): _run_command(['lake'], self.root, 1)
        self.assertEqual(run.call_args.args[0], ['taskkill', '/PID', '1234', '/T', '/F'])

    def test_cli_json_works_with_legacy_console_encoding(self):
        env = os.environ.copy(); env['PYTHONIOENCODING'] = 'cp1252'
        process = subprocess.run([sys.executable, '-m', 'scripts.verifier', 'test_001', '--statement', '\u043d\u0435\u0441\u0443\u0449\u0435\u0441\u0442\u0432\u0443\u044e\u0449\u0438\u0439-\u0444\u0430\u0439\u043b'], capture_output=True, env=env)
        self.assertEqual(process.returncode, 1)
        self.assertIn(b'"status": "FAIL"', process.stdout)


if __name__ == '__main__': unittest.main()
