# test_001

Status: **proved**

Mode: offline example

## Formalization

```lean
import Mathlib

namespace Tasks.test_001

def Claim : Prop := ∀ a b : ℕ, Even a → Even b → Even (a + b)

end Tasks.test_001

```

## Result and limitations

Direct proof.

Verifier: OK — 

Axioms: propext

## Proof structure

```lean
theorem result : Claim := by
  intro a b ha hb
  exact ha.add hb
```

Key tactics or lemma applications: exact ha.add hb.

Attempts: 1; budget: 15.0 minutes.

Verified partial lemmas: none.

## Remaining work

None for the verified claim.
