# Lean Prover Agents

English | [Русский](README.ru.md)

Unfinished research prototype, also called `math-agent-lab`. It runs an autonomous research, formalization, critique, counterexample search, and proof workflow checked with Lean 4 and Mathlib. The status `proved` or `disproved` requires successful verification. Critic is a model assessment, not a formal proof that the translation matches the original task.

Roles talk to the local **Codex CLI** through `codex exec`. The Python entry point is `python -m orchestrator`. The files in `scripts/` are verification helpers and thin wrappers around that CLI.

## Installation

Install Python 3.11+, Git, Codex CLI, elan, Lean, and Lake. Authenticate Codex CLI with your existing account. Lean and Mathlib versions are pinned by `lean/lean-toolchain` and `lean/lake-manifest.json`. In the `lean` directory run `lake exe cache get` and `lake build`. Create a Python environment with `python -m venv .venv`; the orchestrator uses only the standard library.

## Running a task

Create `tasks/my_task.md` with a precise statement. The roles run through separate local `codex exec` processes using the CLI's existing authentication, read-only sandbox and ephemeral sessions. User CLI configuration is ignored for these role processes; shell, apps, plugins and nested agents are disabled. Set `MATH_AGENT_CODEX` only if `codex` is not on PATH; optionally set `MATH_AGENT_CODEX_MODEL` to select a model. Then run:

```sh
python -m orchestrator run tasks/my_task.md --max-iters 40 --budget-minutes 120
```

The file stem must begin with a lowercase ASCII letter and contain only lowercase ASCII letters, digits and underscores. Tasks may be written in any language; saved explanations and reports are requested in English, with mathematical formulas preserved. Deterministic offline examples do not call a model but still require Lean verification:

```sh
python -m orchestrator run tasks/test_001.md --example
python -m orchestrator run tasks/test_002.md --example
python -m orchestrator run tasks/test_003.md --example
```

Attempts are saved in `results/attempts.jsonl`, reports in `results/reports/<id>.md`, and verified proofs in `results/proofs/<id>.lean`. The fixed formalization is stored in `lean/Tasks/<id>/Statement.lean` and `results/formalizations/<id>.lean`, and its proof in `Proof.lean`. Counterexamples are also saved in `results/counterexamples/`, and checked partial lemmas in `results/partial/`. Lean errors and failed strategies inform subsequent requests. Five attempts without verified progress require human help. A partial result is not called a proof. Runs share the `results/locks/workflow.lock` lock; after an abnormal termination, remove a stale lock manually only after ensuring the process is no longer running.

Run the Python tests with `python -m unittest discover -s tests -v`. These tests use mocks and do not replace actual Lean runs. Verify a completed result with `python -m scripts.verifier <id> --statement results/formalizations/<id>.lean`.

Generated Python and shell code is not executed. Lean is itself an extensible language with metaprogramming, and the verifier's restrictive static filter is not an OS sandbox. For an untrusted model, run the entire project inside a separate container or virtual machine without access to host secrets, network, or files. A mathematician should review the formalization before relying on a result.

## License

MIT. See [LICENSE](LICENSE).
