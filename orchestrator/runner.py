"""Autonomous mathematical workflow. Generated Python and shell are never run."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.verifier import verify
from .finite_search import search


def append(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as f:
        f.write(text)


def redact(value: object) -> object:
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        for path, replacement in ((str(ROOT), '<PROJECT_ROOT>'), (os.path.expanduser('~'), '<USER_HOME>')):
            for variant in (path, path.replace('\\', '/')):
                if variant and variant not in ('/', '\\'):
                    value = re.sub(re.escape(variant), lambda _: replacement, value, flags=re.IGNORECASE)
        return value
    return value


def record(task: str, phase: str, **data: object) -> None:
    append(ROOT / 'results/attempts.jsonl', json.dumps(redact({'time': datetime.now(timezone.utc).isoformat(),
        'task': task, 'phase': phase, **data}), ensure_ascii=False) + '\n')


class Model:
    def __init__(self, timeout: float):
        self.executable = os.getenv('MATH_AGENT_CODEX') or shutil.which('codex')
        self.model = os.getenv('MATH_AGENT_CODEX_MODEL')
        self.timeout = timeout
        if not self.executable:
            raise ValueError('Codex CLI not found; install it or set MATH_AGENT_CODEX to its executable.')

    def ask(self, role: str, payload: dict, timeout: float) -> dict:
        instructions = (ROOT / 'agents' / (role + '.md')).read_text(encoding='utf-8')
        prompt = (instructions + '\nWrite all explanations, notes and report content in English regardless of the input language. '
                  'Preserve mathematical formulas literally. Return only a JSON object; no markdown fences. '
                  'Do not run commands, use tools, write files, or contact external services.\n\n' + json.dumps(payload, ensure_ascii=False))
        with tempfile.TemporaryDirectory(prefix='math-agent-codex-') as temporary:
            output = Path(temporary) / 'response.json'
            args = [self.executable, 'exec', '--sandbox', 'read-only', '--ephemeral', '--skip-git-repo-check',
                    '--ignore-user-config', '--disable', 'shell_tool', '--disable', 'apps', '--disable', 'plugins',
                    '--disable', 'multi_agent', '--disable', 'multi_agent_v2',
                    '--output-last-message', str(output)]
            if self.model:
                args += ['--model', self.model]
            args.append('-')
            options = {'start_new_session': True} if os.name != 'nt' else {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    cwd=ROOT, **options)
            try:
                _, stderr = proc.communicate(prompt.encode('utf-8'), timeout=max(.1, min(self.timeout, timeout)))
            except subprocess.TimeoutExpired as exc:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, check=False, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if proc.poll() is None:
                    proc.kill()
                proc.communicate()
                raise TimeoutError('Codex CLI timed out') from exc
            if proc.returncode:
                raise ValueError('Codex CLI failed: ' + stderr.decode('utf-8', errors='replace')[-2000:])
            value = json.loads(output.read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            raise ValueError('model returned non-object JSON')
        return value


class Examples:
    """Deterministic fixtures, never used for ordinary tasks."""
    CLAIMS = {
        'test_001': '∀ a b : ℕ, Even a → Even b → Even (a + b)',
        'test_002': '∀ n : ℕ, Nat.Prime (n + 1)',
        'test_003': '∀ n k : ℕ, Nat.choose (n + 1) (k + 1) = Nat.choose n k + Nat.choose n (k + 1)',
    }
    PROOFS = {
        'test_001': 'theorem result : Claim := by\n  intro a b ha hb\n  exact ha.add hb',
        'test_002': 'theorem result : ¬ Claim := by\n  intro h\n  have h0 := h 0\n  norm_num at h0',
        'test_003': 'theorem result : Claim := by\n  intro n k\n  exact Nat.choose_succ_succ n k',
    }
    TASKS = {
        'test_001': '# Evenness of a sum\n\nFor all natural numbers `a` and `b`, if both are even, then their sum is even.\n',
        'test_002': '# Prime number conjecture\n\nFor every natural number `n`, the number `n + 1` is prime.\n',
        'test_003': "# Combinatorial lemma\n\nFor all natural numbers `n` and `k`, the number of ways to choose `k + 1` elements from `n + 1` equals the sum of the numbers of ways to choose `k` and `k + 1` elements from `n` (Pascal's identity).\n",
    }

    def __init__(self, task: str):
        if task not in self.CLAIMS:
            raise ValueError('--example supports only test_001, test_002, test_003')
        self.task = task

    def ask(self, role: str, payload: dict, timeout: float) -> dict:
        if role == 'researcher':
            return {'notes': 'Deterministic offline fixture; no external sources.'}
        if role == 'formalizer':
            return {'claim': self.CLAIMS[self.task]}
        if role == 'critic':
            return {'approved': True, 'feedback': 'Fixture statement matches the example task.'}
        if role == 'counterexample':
            return {'observation': 'At n = 0 the number is 1.' if self.task == 'test_002' else 'No counterexample identified.',
                    'search_spec': {'variables': {'n': 10}, 'claim': {'op': 'prime', 'args': [{'op': 'add', 'args': [{'var': 'n'}, 1]}]}} if self.task == 'test_002' else None,
                    'proof': self.PROOFS[self.task] if self.task == 'test_002' else ''}
        if role == 'prover':
            return {'proof': self.PROOFS[self.task], 'strategy': 'Standard Mathlib tactic/lemma', 'explanation': 'Direct proof.'}
        return {'notes': 'No unverified lemmas recorded.'}


def clean_claim(claim: object) -> str:
    if not isinstance(claim, str) or not claim.strip():
        raise ValueError('formalizer did not return a claim')
    value = claim.strip()
    if any(x in value for x in ('\n', '\r', ';', ':=', '#', '--', '/-', '-/')):
        raise ValueError('claim must be a single Lean expression without commands')
    return value


def infrastructure_failure(outcome: dict) -> bool:
    reason = str(outcome.get('reason', '')).lower()
    return any(marker in reason for marker in ('lake not found', 'verification timeout', 'timeout must be positive', 'could not start', 'permission denied'))


def _run(path: Path, max_iters: int, budget_minutes: float, example: bool) -> str:
    started = time.monotonic()
    deadline = started + budget_minutes * 60
    task = path.stem
    if not re.fullmatch(r'[a-z][a-z0-9_]*', task):
        raise ValueError('task id must start with a lowercase ASCII letter and contain only lowercase letters, digits and underscores')
    text = path.read_text(encoding='utf-8')
    model = Examples(task) if example else Model(timeout=120)
    if example and text.replace('\r\n', '\n') != Examples.TASKS[task]:
        raise ValueError('example fixture does not match task content')
    folder = ROOT / 'lean/Tasks' / task
    folder.mkdir(parents=True, exist_ok=True)
    report = ROOT / 'results/reports' / (task + '.md')
    status, reason, statement, claim, result = 'failed', '', '', '', {}
    feedback = ''
    attempts = 0
    failed: list[str] = []
    verified_proof = ''
    verified_lemmas: list[dict[str, str]] = []
    tried_strategies: set[str] = set()
    no_progress = 0

    def remaining() -> float:
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError('time budget exhausted')
        return seconds

    def ask(role: str, payload: dict) -> dict:
        return model.ask(role, payload, remaining())

    def check(proof: str, strategy: str) -> dict:
        nonlocal attempts
        attempts += 1
        # The verifier validates the full file and rejects unsafe Lean commands.
        (folder / 'Statement.lean').write_text(statement, encoding='utf-8', newline='\n')
        code = f'import Tasks.{task}.Statement\n\nnamespace Tasks.{task}\n\n{proof.strip()}\n\nend Tasks.{task}\n'
        (folder / 'Proof.lean').write_text(code, encoding='utf-8', newline='\n')
        outcome = verify(task, statement, timeout=max(1, int(remaining())), lean_dir=ROOT / 'lean')
        record(task, 'verify', iteration=attempts, strategy=strategy, claim_hash=claim_hash, outcome=outcome)
        return outcome

    try:
        research = ask('researcher', {'task': text})
        names = research.get('mathlib_names', [])
        checked_names = {}
        if isinstance(names, list):
            for name in names[:10]:
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_'.]*", name):
                    continue
                try:
                    proc = subprocess.run(['rg', '-l', '-F', '--', name, str(ROOT / 'lean/.lake/packages/mathlib/Mathlib')],
                        capture_output=True, text=True, timeout=min(5, remaining()), shell=False)
                    checked_names[name] = proc.stdout.splitlines()[:5] if proc.returncode in (0, 1) else []
                except (OSError, subprocess.TimeoutExpired):
                    checked_names[name] = []
        research['local_name_occurrences'] = checked_names
        append(ROOT / 'knowledge/notes.md', f'\n## {task}\n\n{research.get("notes", "")}\n\nExternal links are unverified unless independently opened.\n')
        record(task, 'research', research=research)
        for gate in range(1, 6):
            formal = ask('formalizer', {'task': text, 'research': research, 'feedback': feedback})
            try:
                claim = clean_claim(formal.get('claim'))
            except ValueError as exc:
                feedback = str(exc)
                record(task, 'formalize', iteration=gate, error=feedback)
                continue
            statement = f'import Mathlib\n\nnamespace Tasks.{task}\n\ndef Claim : Prop := {claim}\n\nend Tasks.{task}\n'
            critique = ask('critic', {'task': text, 'statement': statement, 'research': research})
            feedback = str(critique.get('feedback', ''))
            record(task, 'critic', iteration=gate, statement=statement, critique=critique)
            if critique.get('approved') is True:
                break
        else:
            status, reason = 'needs_human', 'Critic did not approve the formalization after five attempts.'
            return status

        snapshot = ROOT / 'results/formalizations' / (task + '.lean')
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_text(statement, encoding='utf-8', newline='\n')

        previous = (ROOT / 'knowledge/failed_strategies.md')
        history = previous.read_text(encoding='utf-8') if previous.exists() else ''
        claim_hash = hashlib.sha256(statement.encode()).hexdigest()
        log_path = ROOT / 'results/attempts.jsonl'
        if log_path.exists():
            for line in log_path.read_text(encoding='utf-8').splitlines():
                try:
                    entry = json.loads(line)
                    if entry.get('task') == task and entry.get('claim_hash') == claim_hash and entry.get('phase') == 'verify' and entry.get('outcome', {}).get('status') != 'OK' and not infrastructure_failure(entry.get('outcome', {})):
                        tried_strategies.add(str(entry.get('strategy', '')).strip().casefold())
                except (ValueError, AttributeError):
                    continue
        counter = ask('counterexample', {'task': text, 'statement': statement, 'research': research})
        if counter.get('search_spec') is not None:
            counter['finite_search'] = search(counter['search_spec'], max_cases=1000, timeout=min(1.0, remaining()))
            if counter['finite_search'].get('status') == 'found' and not counter.get('proof'):
                counter['proof'] = ask('counterexample', {'task': text, 'statement': statement,
                    'witness': counter['finite_search']['witness'], 'instruction': 'Formalize this witness in Lean.'}).get('proof', '')
        record(task, 'counterexample', response=counter)
        candidate = counter.get('proof', '')
        if isinstance(candidate, str) and candidate.strip() and attempts < max_iters:
            result = check(candidate, 'counterexample')
            if result.get('status') == 'OK' and result.get('direction') == 'disproved':
                verified_proof = candidate
                status, reason = 'disproved', str(counter.get('observation', ''))
                return status
            if infrastructure_failure(result):
                reason = 'Verifier infrastructure failure: ' + str(result.get('reason', ''))
                return status
            failed.append('Counterexample candidate: ' + str(result.get('reason', 'not verified')))

        while attempts < max_iters:
            # Generate independent approaches concurrently; Lean checks remain serial.
            payload = {'task': text, 'statement': statement, 'research': research,
                       'failed_strategies': history + '\n' + '\n'.join(failed), 'verified_partial_lemmas': verified_lemmas,
                       'instruction': 'Choose a distinct approach. Return a complete theorem result.'}
            count = min(3, max_iters - attempts)
            with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
                futures = [pool.submit(ask, 'prover', {**payload, 'strategy_index': i}) for i in range(count)]
                candidates = [future.result(timeout=remaining()) for future in futures]
            for candidate in candidates:
                if attempts >= max_iters:
                    break
                proof = candidate.get('proof', '')
                strategy = str(candidate.get('strategy', 'unspecified'))
                normalized_strategy = strategy.strip().casefold()
                if normalized_strategy in tried_strategies:
                    attempts += 1
                    record(task, 'prove', iteration=attempts, strategy=strategy, error='repeated failed strategy')
                    failed.append(strategy + ': repeated failed strategy')
                    no_progress += 1
                    if no_progress >= 5:
                        status = 'partial' if verified_lemmas else 'needs_human'
                        reason = 'Five attempts without verified progress.'
                        return status
                    continue
                tried_strategies.add(normalized_strategy)
                if not isinstance(proof, str) or not proof.strip():
                    attempts += 1
                    record(task, 'prove', iteration=attempts, strategy=strategy, error='empty proof')
                    failed.append(strategy + ': empty proof')
                else:
                    result = check(proof, strategy)
                    if result.get('status') == 'OK' and result.get('direction') in ('proved', 'disproved'):
                        verified_proof = proof
                        status, reason = result['direction'], str(candidate.get('explanation', ''))
                        return status
                    if infrastructure_failure(result):
                        reason = 'Verifier infrastructure failure: ' + str(result.get('reason', ''))
                        return status
                    failed.append(str(redact(strategy + ': ' + str(result.get('reason', 'verification failed')) + '\n' + str(result.get('output', ''))[-4000:])))
                lemmas_before = len(verified_lemmas)
                proposed_lemmas = candidate.get('lemmas', [])
                if not isinstance(proposed_lemmas, list):
                    proposed_lemmas = []
                for lemma in proposed_lemmas:
                    if not isinstance(lemma, dict) or attempts >= max_iters:
                        break
                    try:
                        lemma_claim = clean_claim(lemma.get('claim'))
                        if any(item['claim'] == lemma_claim for item in verified_lemmas):
                            continue
                        review = ask('critic', {'task': text, 'statement': statement, 'proposed_partial_lemma': lemma_claim,
                            'instruction': 'Approve only a nontrivial, explicitly relevant partial lemma useful toward the original claim.'})
                        if review.get('approved') is not True:
                            continue
                        lemma_payload = {**payload, 'partial_lemma': lemma_claim,
                            'instruction': 'Prove this partial lemma as Claim using a distinct approach. Return theorem result : Claim.'}
                        lemma_count = min(3, max_iters - attempts)
                        with concurrent.futures.ThreadPoolExecutor(max_workers=lemma_count) as pool:
                            futures = [pool.submit(ask, 'prover', {**lemma_payload, 'strategy_index': i}) for i in range(lemma_count)]
                            lemma_candidates = [future.result(timeout=remaining()) for future in futures]
                        lid = f'{task}_partial_{attempts + 1}'
                        lf = ROOT / 'lean/Tasks' / lid
                        if lf.exists():
                            continue
                        lf.mkdir(parents=True)
                        ls = f'import Mathlib\n\nnamespace Tasks.{lid}\n\ndef Claim : Prop := {lemma_claim}\n\nend Tasks.{lid}\n'
                        try:
                            (lf / 'Statement.lean').write_text(ls, encoding='utf-8', newline='\n')
                            for proposal in lemma_candidates:
                                if attempts >= max_iters:
                                    break
                                lemma_proof = proposal.get('proof', '')
                                attempts += 1
                                if not isinstance(lemma_proof, str) or not lemma_proof.strip():
                                    record(task, 'partial', iteration=attempts, lemma=lemma_claim, error='empty proof')
                                    continue
                                lp = f'import Tasks.{lid}.Statement\n\nnamespace Tasks.{lid}\n\n{lemma_proof.strip()}\n\nend Tasks.{lid}\n'
                                (lf / 'Proof.lean').write_text(lp, encoding='utf-8', newline='\n')
                                # An invalid main proof must not poison the partial scan.
                                main_proof = folder / 'Proof.lean'
                                saved_candidate = main_proof.read_bytes() if main_proof.exists() else None
                                main_proof.unlink(missing_ok=True)
                                try:
                                    checked = verify(lid, ls, timeout=max(1, int(remaining())), lean_dir=ROOT / 'lean')
                                finally:
                                    if saved_candidate is not None:
                                        main_proof.write_bytes(saved_candidate)
                                record(task, 'partial', iteration=attempts, lemma=lemma_claim, strategy=proposal.get('strategy', ''), outcome=checked)
                                if checked.get('status') == 'OK' and checked.get('direction') == 'proved':
                                    dest = ROOT / 'results/partial' / lid
                                    dest.mkdir(parents=True, exist_ok=True)
                                    (dest / 'Statement.lean').write_text(ls, encoding='utf-8')
                                    (dest / 'Proof.lean').write_text(lp, encoding='utf-8')
                                    verified_lemmas.append({'claim': lemma_claim, 'proof': lemma_proof})
                                    append(ROOT / 'knowledge/lemmas.md', f'\n- `{lid}`: verified partial lemma `{lemma_claim}`.\n')
                                    break
                                if infrastructure_failure(checked):
                                    reason = 'Verifier infrastructure failure: ' + str(checked.get('reason', ''))
                                    status = 'partial' if verified_lemmas else 'failed'
                                    return status
                        finally:
                            (lf / 'Statement.lean').unlink(missing_ok=True)
                            (lf / 'Proof.lean').unlink(missing_ok=True)
                            lf.rmdir()
                    except ValueError as exc:
                        record(task, 'partial', error=str(exc))
                if len(verified_lemmas) > lemmas_before:
                    no_progress = 0
                else:
                    no_progress += 1
                if no_progress >= 5:
                    status = 'partial' if verified_lemmas else 'needs_human'
                    reason = 'Five attempts without a complete proof; a different approach or human help is needed.'
                    return status
        if verified_lemmas:
            status = 'partial'
        reason = 'Iteration budget exhausted without a verified proof.'
    except (TimeoutError, concurrent.futures.TimeoutError):
        reason = 'Time budget exhausted.'
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as exc:
        reason = f'Workflow error: {exc}'
    finally:
        if status == 'failed' and verified_lemmas:
            status = 'partial'
        try:
            if deadline - time.monotonic() > 1:
                curated = ask('curator', {'task': text, 'status': status, 'verified_lemmas': verified_lemmas, 'failed_strategies': failed})
                record(task, 'curate', response=curated)
        except (OSError, ValueError, KeyError, TimeoutError):
            pass
        report.parent.mkdir(parents=True, exist_ok=True)
        if report.exists():
            archive = ROOT / 'results/history' / task
            archive.mkdir(parents=True, exist_ok=True)
            (archive / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.md')).write_bytes(report.read_bytes())
        reason = str(redact(reason))
        key_steps = re.findall(r'(?m)^\s*(exact\s+[^\n]+|norm_num\b[^\n]*|omega\b[^\n]*|simp\b[^\n]*|aesop\b[^\n]*|decide\b[^\n]*|ring\b[^\n]*)', verified_proof)
        axiom_text = ', '.join(result.get('axioms', [])) or ('none' if result.get('status') == 'OK' else 'not established')
        report.write_text(f'# {task}\n\nStatus: **{status}**\n\nMode: {"offline example" if example else "model"}\n\n'
            f'## Formalization\n\n```lean\n{statement}\n```\n\n## Result and limitations\n\n{reason}\n\n'
            f'Verifier: {result.get("status", "not run")} — {redact(result.get("reason", ""))}\n\n'
            f'Axioms: {axiom_text}\n\n'
            f'## Proof structure\n\n{("```lean" + chr(10) + verified_proof + chr(10) + "```") if verified_proof else "No complete verified proof."}\n\n'
            f'Key tactics or lemma applications: {"; ".join(key_steps) if key_steps else "not identified"}.\n\n'
            f'Attempts: {attempts}; budget: {budget_minutes} minutes.\n\nVerified partial lemmas: {"; ".join(item["claim"] for item in verified_lemmas) or "none"}.\n\n'
            f'## Remaining work\n\n{"None for the verified claim." if status in ("proved", "disproved") else "Inspect the critic and verifier output in results/attempts.jsonl; refine the formalization or proof."}\n', encoding='utf-8')
        if failed:
            append(ROOT / 'knowledge/failed_strategies.md', f'\n## {task}\n\n' + '\n\n'.join(failed) + '\n')
        if status in ('proved', 'disproved'):
            snapshot = ROOT / 'results/formalizations' / (task + '.lean')
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_text(statement, encoding='utf-8', newline='\n')
            proof_path = ROOT / 'results/proofs' / (task + '.lean')
            proof_path.parent.mkdir(parents=True, exist_ok=True)
            proof_path.write_text((folder / 'Proof.lean').read_text(encoding='utf-8'), encoding='utf-8')
            append(ROOT / 'knowledge/lemmas.md', f'\n- `{task}`: verified {status}; see `results/proofs/{task}.lean`.\n')
            if status == 'disproved':
                cp = ROOT / 'results/counterexamples' / (task + '.lean')
                cp.parent.mkdir(parents=True, exist_ok=True)
                cp.write_text(proof_path.read_text(encoding='utf-8'), encoding='utf-8')
        record(task, 'report', status=status, reason=reason, attempts=attempts)
    return status


def run(path: Path, max_iters: int, budget_minutes: float, example: bool) -> str:
    if max_iters < 1 or not math.isfinite(budget_minutes) or budget_minutes <= 0:
        raise ValueError('budgets must be positive and finite')
    task = path.stem
    if not re.fullmatch(r'[a-z][a-z0-9_]*', task):
        raise ValueError('invalid task id')
    locks = ROOT / 'results/locks'
    locks.mkdir(parents=True, exist_ok=True)
    # All verifications use the same Lake tree and must not race each other.
    lock = locks / 'workflow.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError(f'task {task} is already running (or has a stale lock: {lock})') from exc
    os.close(fd)
    folder = ROOT / 'lean/Tasks' / task
    files = [folder / 'Statement.lean', folder / 'Proof.lean', ROOT / 'results/formalizations' / (task + '.lean')]
    old = {file: file.read_bytes() if file.exists() else None for file in files}
    status = 'failed'
    try:
        status = _run(path, max_iters, budget_minutes, example)
        return status
    finally:
        if status not in ('proved', 'disproved'):
            for file, content in old.items():
                if content is None:
                    file.unlink(missing_ok=True)
                else:
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(content)
        lock.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    command = sub.add_parser('run')
    command.add_argument('task', type=Path)
    command.add_argument('--max-iters', type=int, default=40)
    command.add_argument('--budget-minutes', type=float, default=120)
    command.add_argument('--example', action='store_true', help='use deterministic offline fixtures for bundled examples only')
    args = parser.parse_args(argv)
    if args.max_iters < 1 or not math.isfinite(args.budget_minutes) or args.budget_minutes <= 0:
        parser.error('budgets must be positive')
    try:
        status = run(args.task, args.max_iters, args.budget_minutes, args.example)
    except (OSError, ValueError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    print(status)
    return 0 if status in ('proved', 'disproved') else 1
