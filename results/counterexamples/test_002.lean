import Tasks.test_002.Statement

namespace Tasks.test_002

theorem result : ¬ Claim := by
  intro h
  have h0 := h 0
  norm_num at h0

end Tasks.test_002
