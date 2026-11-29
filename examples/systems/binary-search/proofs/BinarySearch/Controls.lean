import BinarySearch.Spec
namespace BinarySearch

theorem orderIsNeeded : OrderIsNeeded := by
  intro claim
  -- The array [3, 1, 2] is not in order. The search looks at 1, goes right, and misses the 3.
  have h := claim #[3, 1, 2] 3
  have miss : search #[3, 1, 2] 3 = none := by simp [search, loop, mid]
  rw [miss] at h
  exact h 0 (by decide) (by decide)

theorem offByOneIsCaught : OffByOneIsCaught := by
  -- The array [1, 2, 3] is in order. The wrong program looks at 2, then drops the 1.
  refine ⟨#[1, 2, 3], 1, ?_, ?_, 0, by decide, by decide⟩
  · intro i j le lt
    simp at lt
    have : i = 0 ∨ i = 1 ∨ i = 2 := by omega
    have : j = 0 ∨ j = 1 ∨ j = 2 := by omega
    rcases ‹i = 0 ∨ i = 1 ∨ i = 2› with rfl | rfl | rfl <;>
      rcases ‹j = 0 ∨ j = 1 ∨ j = 2› with rfl | rfl | rfl <;> first | omega | decide
  · simp [badLoop, mid]

end BinarySearch
