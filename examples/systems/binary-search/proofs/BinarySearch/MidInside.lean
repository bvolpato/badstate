import BinarySearch.Spec
namespace BinarySearch

theorem midInside : MidInside := by
  intro lo hi h
  simp only [mid]
  omega

end BinarySearch
