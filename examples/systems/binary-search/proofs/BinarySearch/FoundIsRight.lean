import BinarySearch.Spec
namespace BinarySearch

theorem foundIsRight (inside : MidInside) : FoundIsRight := by
  intro a x lo hi
  induction lo, hi using loop.induct a x with
  | case1 lo hi h eq =>
    intro i found
    rw [loop] at found
    simp only [h, eq, ite_true, Option.some.injEq] at found
    subst found
    exact ⟨(inside lo hi h).1, (inside lo hi h).2, eq⟩
  | case2 lo hi h ne lt ih =>
    intro i found
    rw [loop] at found
    simp only [h, ne, lt, ite_true, ite_false] at found
    have := ih i found
    have := (inside lo hi h).1
    omega
  | case3 lo hi h ne ge ih =>
    intro i found
    rw [loop] at found
    simp only [h, ne, ge, ite_true, ite_false] at found
    have := ih i found
    have := (inside lo hi h).2
    omega
  | case4 lo hi h =>
    intro i found
    rw [loop] at found
    simp [h] at found

end BinarySearch
