import Tasks.test_001.Statement

namespace Tasks.test_001

theorem result : Claim := by
  intro a b ha hb
  exact ha.add hb

end Tasks.test_001
