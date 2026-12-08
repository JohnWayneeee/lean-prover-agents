# Mathematical verification rules

- A claim is proved only after a successful `lake build`, a check excluding `sorry`, `admit`, `native_decide`, new `axiom`, `unsafe` and `implemented_by`, and an axiom check.
- Do not change the claim to simplify its proof. A weakening may only appear as a separately named lemma or special case explicitly identified in the report.
- Formalization and proof are checked separately: Critic first confirms fidelity to the original task.
- Record every attempt as one JSON line in `results/attempts.jsonl`.
- Do not invent references or Mathlib lemma names; check them through local search and Lean.
- State uncertainty explicitly. Use `proved` only after complete verification.
- Write repository artifacts and reports in English, regardless of the input language. Preserve mathematical formulas literally.
