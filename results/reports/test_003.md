# test_003

Status: **proved**

Mode: offline example

## Formalization

```lean
import Mathlib

namespace Tasks.test_003

def Claim : Prop := ∀ n k : ℕ, Nat.choose (n + 1) (k + 1) = Nat.choose n k + Nat.choose n (k + 1)

end Tasks.test_003

```

## Result and limitations

Direct proof.

Verifier: OK — 

Axioms: none

## Proof structure

```lean
theorem result : Claim := by
  intro n k
  exact Nat.choose_succ_succ n k
```

Key tactics or lemma applications: exact Nat.choose_succ_succ n k.

Attempts: 1; budget: 15.0 minutes.

Verified partial lemmas: none.

## Remaining work

None for the verified claim.
