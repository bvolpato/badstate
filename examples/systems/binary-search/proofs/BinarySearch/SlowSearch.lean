import BinarySearch.Spec
namespace BinarySearch

theorem slowSearchIsCaught : SlowSearchIsCaught := by
  -- Four elements allow three reads. The slow search needs four reads to find the last one.
  refine ⟨#[1, 2, 3, 4], 4, ?_⟩
  have reads : slowReads #[1, 2, 3, 4] 4 0 = 4 := by simp [slowReads]
  have log : Nat.log2 4 = 2 := by decide
  simp [reads, log]

end BinarySearch
