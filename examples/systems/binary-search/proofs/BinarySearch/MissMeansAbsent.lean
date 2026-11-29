import BinarySearch.Spec
namespace BinarySearch

theorem missMeansAbsent (inside : MidInside) : MissMeansAbsent := by
  intro a x lo hi
  induction lo, hi using loop.induct a x with
  | case1 lo hi h eq =>
    intro _ _ miss
    rw [loop] at miss
    simp [h, eq] at miss
  | case2 lo hi h ne lt ih =>
    intro sorted bound miss i low high
    rw [loop] at miss
    simp only [h, ne, lt, ite_true, ite_false] at miss
    by_cases left : i ≤ mid lo hi
    · -- Everything at or before the middle is at most a[mid], which is below x.
      have := sorted i (mid lo hi) left (Nat.lt_of_lt_of_le (inside lo hi h).2 bound)
      omega
    · exact ih sorted bound miss i (by omega) high
  | case3 lo hi h ne ge ih =>
    intro sorted bound miss i low high
    rw [loop] at miss
    simp only [h, ne, ge, ite_true, ite_false] at miss
    by_cases right : mid lo hi ≤ i
    · -- Everything at or after the middle is at least a[mid], which is above x.
      have := sorted (mid lo hi) i right (by omega)
      omega
    · have := (inside lo hi h).2
      exact ih sorted (by omega) miss i low (by omega)
  | case4 lo hi h =>
    intro _ _ _ i low high
    omega

end BinarySearch
