"""Fail-closed Lean verification. This is not an OS sandbox for hostile code."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from .check_no_sorry import FORBIDDEN, erase_comments_and_strings, scan

ID = re.compile(r'[a-z][a-z0-9_]*\Z')
ALLOWED_AXIOMS = {'propext', 'Classical.choice', 'Quot.sound'}
UNSAFE = re.compile(r"(?<![\w'])\b(?:run_tac|run_tactic|eval|eval_expr|evalTerm|elab|macro|syntax|command_elab|term_elab|tactic_elab|initialize|builtin_initialize|set_option|attribute|notation|infix|infixl|infixr|prefix|postfix|declare_syntax_cat|register_option|register_trace_class|deriving|implemented_by|extern|export|open|universe|section|variable|variables|include|omit|local|scoped|instance|inductive|structure|class|opaque|abbrev|noncomputable|mutual|where|termination_by|decreasing_by|Lean|IO|System|Meta|Elab|Compiler)\b(?![\w'])", re.IGNORECASE)
DECL = re.compile(r"(?<![\w'])\b(?:theorem|lemma|def|example|namespace|end|import)\b(?![\w'])")


def _failure(reason: str, output: str = '') -> dict:
    return {'status': 'FAIL', 'reason': reason, 'direction': None, 'axioms': [], 'output': output}


def _run_command(args, cwd, timeout):
    options = {'start_new_session': True} if os.name != 'nt' else {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP}
    proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors='replace', shell=False, **options)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError):
            pass
        if proc.poll() is None: proc.kill()
        try: proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            if proc.stdout: proc.stdout.close()
            if proc.stderr: proc.stderr.close()
        raise
    return subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)


def _safe_content(text: str) -> str:
    # Quoted identifiers, strings, and command escapes offer unnecessary attack surface.
    clean = erase_comments_and_strings(text)
    if '"' in text or '«' in text or '»' in text or '#' in clean or '`' in clean:
        raise ValueError('strings, quoted identifiers and command escapes are forbidden')
    if FORBIDDEN.search(clean) or UNSAFE.search(clean):
        raise ValueError('forbidden Lean construct')
    return clean


def validate_sources(task_id: str, statement: str, proof: str) -> str:
    if not ID.fullmatch(task_id): raise ValueError('invalid task id')
    s = _safe_content(statement)
    p = _safe_content(proof)
    ns = re.escape('Tasks.' + task_id)
    sm = re.fullmatch(r'\s*import\s+Mathlib\s+namespace\s+' + ns + r'\s+def\s+Claim\s*:\s*Prop\s*:=\s*(.*?)\s+end\s+' + ns + r'\s*', s, re.DOTALL)
    if not sm or not sm.group(1).strip() or DECL.search(sm.group(1)):
        raise ValueError('invalid Statement.lean structure')
    # No proof-time computation or nested declarations in the approved formula.
    if re.search(r'(?<!\w)by(?!\w)', sm.group(1)): raise ValueError('proof in Claim is forbidden')
    pm = re.fullmatch(r'\s*import\s+Tasks\.' + re.escape(task_id) + r'\.Statement\s+namespace\s+' + ns + r'\s+theorem\s+result\s*:\s*(¬\s*)?Claim\s*:=\s*(.*?)\s+end\s+' + ns + r'\s*', p, re.DOTALL)
    if not pm or not pm.group(2).strip() or DECL.search(pm.group(2)):
        raise ValueError('invalid Proof.lean structure or result type')
    return 'disproved' if pm.group(1) else 'proved'


def verify(task_id: str, expected_statement: str, timeout: float = 300, lean_dir: Path | str | None = None) -> dict:
    root = (Path(lean_dir) if lean_dir is not None else Path(__file__).resolve().parents[1] / 'lean').resolve()
    if not ID.fullmatch(task_id): return _failure('invalid task id')
    if timeout <= 0: return _failure('timeout must be positive')
    deadline = time.monotonic() + timeout
    task = root / 'Tasks' / task_id
    try:
        statement = (task / 'Statement.lean').read_text(encoding='utf-8')
        proof = (task / 'Proof.lean').read_text(encoding='utf-8')
        if statement != expected_statement: return _failure('approved statement changed')
        direction = validate_sources(task_id, statement, proof)
        findings = scan(root)
        if findings: return _failure('forbidden Lean constructs', '\n'.join(findings))
        lake = shutil.which('lake')
        if not lake: return _failure('lake not found')
        output = []
        def run(args: list[str]) -> subprocess.CompletedProcess:
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise subprocess.TimeoutExpired(args, timeout)
            proc = _run_command(args, cwd=root, timeout=remaining)
            output.append(proc.stdout + proc.stderr)
            return proc
        # A successful full build is required, not just elaboration of this module.
        for args in ([lake, 'build'], [lake, 'build', f'Tasks.{task_id}.Proof']):
            if run(args).returncode: return _failure('lake build failed', '\n'.join(output))
        # Check both the declared type and transitive axiom dependencies in Lean itself.
        claim = f'Tasks.{task_id}.Claim'
        expected = f'¬ {claim}' if direction == 'disproved' else claim
        judge = f'import Tasks.{task_id}.Proof\nexample : {expected} := Tasks.{task_id}.result\n#print axioms Tasks.{task_id}.result\n'
        with tempfile.NamedTemporaryFile('w', suffix='.lean', prefix='Judge_', dir=root, encoding='utf-8', delete=False) as f:
            f.write(judge); judge_path = Path(f.name)
        try: proc = run([lake, 'env', 'lean', str(judge_path)])
        finally: judge_path.unlink(missing_ok=True)
        if proc.returncode: return _failure('Lean judge failed', '\n'.join(output))
        result = proc.stdout + proc.stderr
        name = re.escape(f'Tasks.{task_id}.result')
        m = re.search(r"'" + name + r"' depends on axioms:\s*\[([^\]]*)\]", result)
        if m: axioms = [a.strip() for a in m.group(1).split(',') if a.strip()]
        elif re.search(r"'" + name + r"' does not depend on any axioms", result): axioms = []
        else: return _failure('could not parse Lean axiom report', '\n'.join(output))
        if set(axioms) - ALLOWED_AXIOMS: return _failure('unapproved axioms: ' + ', '.join(sorted(set(axioms) - ALLOWED_AXIOMS)), '\n'.join(output))
        if (task / 'Statement.lean').read_text(encoding='utf-8') != statement or (task / 'Proof.lean').read_text(encoding='utf-8') != proof:
            return _failure('source changed during verification', '\n'.join(output))
        return {'status': 'OK', 'reason': '', 'direction': direction, 'axioms': axioms, 'output': '\n'.join(output)}
    except subprocess.TimeoutExpired: return _failure('verification timeout')
    except (OSError, UnicodeError, ValueError) as exc: return _failure(str(exc))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('task_id')
    parser.add_argument('--statement', required=True, type=Path, help='independently stored critic-approved statement')
    parser.add_argument('--lean-dir', type=Path)
    parser.add_argument('--timeout', type=float, default=300)
    args = parser.parse_args()
    try: statement = args.statement.read_text(encoding='utf-8')
    except (OSError, UnicodeError) as exc:
        print(json.dumps(_failure(str(exc)))); return 1
    result = verify(args.task_id, statement, args.timeout, args.lean_dir)
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result['status'] == 'OK' else 1


if __name__ == '__main__': raise SystemExit(main())
