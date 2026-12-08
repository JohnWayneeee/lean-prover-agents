import Mathlib

namespace Tasks.test_001

def Claim : Prop := ∀ a b : ℕ, Even a → Even b → Even (a + b)

end Tasks.test_001
