# test_002

Status: **disproved**

Mode: offline example

## Formalization

```lean
import Mathlib

namespace Tasks.test_002

def Claim : Prop := ∀ n : ℕ, Nat.Prime (n + 1)

end Tasks.test_002

```

## Result and limitations

At n = 0 the number is 1.

Verifier: OK — 

Axioms: propext

## Proof structure

```lean
theorem result : ¬ Claim := by
  intro h
  have h0 := h 0
  norm_num at h0
```

Key tactics or lemma applications: norm_num at h0.

Attempts: 1; budget: 15.0 minutes.

Verified partial lemmas: none.

## Remaining work

None for the verified claim.
