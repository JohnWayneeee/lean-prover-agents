import Mathlib

namespace Tasks.test_003

def Claim : Prop := ∀ n k : ℕ, Nat.choose (n + 1) (k + 1) = Nat.choose n k + Nat.choose n (k + 1)

end Tasks.test_003
