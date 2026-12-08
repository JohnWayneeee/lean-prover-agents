import Tasks.test_003.Statement

namespace Tasks.test_003

theorem result : Claim := by
  intro n k
  exact Nat.choose_succ_succ n k

end Tasks.test_003
