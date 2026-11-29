import BinarySearch.Spec
namespace BinarySearch

/-- A window that holds less than `2 ^ k` elements needs at most `k` reads. -/
theorem reads_le (a : Array Int) (x : Int) (k : Nat) :
    ∀ lo hi : Nat, hi - lo < 2 ^ k → reads a x lo hi ≤ k := by
  induction k with
  | zero =>
    intro lo hi h
    rw [reads]
    have : ¬ lo < hi := by simp at h; omega
    simp [this]
  | succ k ih =>
    intro lo hi h
    rw [Nat.pow_succ] at h
    rw [reads]
    split
    · split
      · omega
      · split
        · have := ih (mid lo hi + 1) hi (by simp only [mid]; omega)
          omega
        · have := ih lo (mid lo hi) (by simp only [mid]; omega)
          omega
    · omega

theorem fast : Fast := by
  intro a x
  apply reads_le
  have : a.size < 2 ^ (Nat.log2 a.size + 1) := Nat.lt_log2_self
  omega

end BinarySearch
