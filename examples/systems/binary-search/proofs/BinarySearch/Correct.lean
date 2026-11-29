import BinarySearch.Spec
namespace BinarySearch

theorem correct (found : FoundIsRight) (miss : MissMeansAbsent) : Correct := by
  intro a x sorted
  cases result : search a x with
  | some i => exact ⟨(found a x 0 a.size i result).2.1, (found a x 0 a.size i result).2.2⟩
  | none => exact fun i h => miss a x 0 a.size sorted (Nat.le_refl _) result i (Nat.zero_le _) h

end BinarySearch
