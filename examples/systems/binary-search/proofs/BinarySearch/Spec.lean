/-!
# Binary search: the program and what "correct" means

Read this file to know what is proved. The proofs are in the other files, and a proof cannot
change a statement in this file.
-/
namespace BinarySearch

/-- The array is in order, smallest first. -/
def Sorted (a : Array Int) : Prop :=
  ∀ i j : Nat, i ≤ j → j < a.size → a.getD i 0 ≤ a.getD j 0

/-- The middle of the window `[lo, hi)`, without computing `lo + hi`. -/
def mid (lo hi : Nat) : Nat := lo + (hi - lo) / 2

/-- Search the window `[lo, hi)`. `lo` is the first candidate, `hi` is one past the last. -/
def loop (a : Array Int) (x : Int) (lo hi : Nat) : Option Nat :=
  if lo < hi then
    if a.getD (mid lo hi) 0 = x then some (mid lo hi)
    else if a.getD (mid lo hi) 0 < x then loop a x (mid lo hi + 1) hi
    else loop a x lo (mid lo hi)
  else none
termination_by hi - lo
decreasing_by all_goals (simp only [mid]; omega)

/-- The program. -/
def search (a : Array Int) (x : Int) : Option Nat := loop a x 0 a.size

/-- The number of array reads in the window `[lo, hi)`. -/
def reads (a : Array Int) (x : Int) (lo hi : Nat) : Nat :=
  if lo < hi then
    if a.getD (mid lo hi) 0 = x then 1
    else if a.getD (mid lo hi) 0 < x then 1 + reads a x (mid lo hi + 1) hi
    else 1 + reads a x lo (mid lo hi)
  else 0
termination_by hi - lo
decreasing_by all_goals (simp only [mid]; omega)

/-! ## Statements -/

/-- The middle of a window that is not empty is inside the window. -/
def MidInside : Prop := ∀ lo hi : Nat, lo < hi → lo ≤ mid lo hi ∧ mid lo hi < hi

/-- If the loop returns an index, the index is in the window and holds `x`. Order is not needed. -/
def FoundIsRight : Prop :=
  ∀ (a : Array Int) (x : Int) (lo hi i : Nat),
    loop a x lo hi = some i → lo ≤ i ∧ i < hi ∧ a.getD i 0 = x

/-- If the array is in order and the loop returns nothing, no index of the window holds `x`. -/
def MissMeansAbsent : Prop :=
  ∀ (a : Array Int) (x : Int) (lo hi : Nat),
    Sorted a → hi ≤ a.size → loop a x lo hi = none → ∀ i, lo ≤ i → i < hi → a.getD i 0 ≠ x

/-- The main statement. For an array in order, the search finds an index of `x` if there is one,
and returns nothing if there is none. -/
def Correct : Prop :=
  ∀ (a : Array Int) (x : Int), Sorted a →
    match search a x with
    | some i => i < a.size ∧ a.getD i 0 = x
    | none => ∀ i, i < a.size → a.getD i 0 ≠ x

/-- A search of `n` elements reads at most `log2 n + 1` of them. -/
def Fast : Prop :=
  ∀ (a : Array Int) (x : Int), reads a x 0 a.size ≤ Nat.log2 a.size + 1

/-! ## Controls: the statements must reject wrong inputs and wrong programs -/

/-- `Correct` needs the order. Without it, the statement is false. -/
def OrderIsNeeded : Prop :=
  ¬ ∀ (a : Array Int) (x : Int),
    match search a x with
    | some i => i < a.size ∧ a.getD i 0 = x
    | none => ∀ i, i < a.size → a.getD i 0 ≠ x

/-- A wrong program: it drops one element too many when it moves `hi` down. -/
def badLoop (a : Array Int) (x : Int) (lo hi : Nat) : Option Nat :=
  if lo < hi then
    if a.getD (mid lo hi) 0 = x then some (mid lo hi)
    else if a.getD (mid lo hi) 0 < x then badLoop a x (mid lo hi + 1) hi
    else badLoop a x lo (mid lo hi - 1)
  else none
termination_by hi - lo
decreasing_by all_goals (simp only [mid]; omega)

/-- The wrong program misses an element of an array that is in order. -/
def OffByOneIsCaught : Prop :=
  ∃ (a : Array Int) (x : Int), Sorted a ∧ badLoop a x 0 a.size = none ∧
    ∃ i, i < a.size ∧ a.getD i 0 = x

/-- The read count of a search that looks at one element after the other. -/
def slowReads (a : Array Int) (x : Int) (i : Nat) : Nat :=
  if i < a.size then (if a.getD i 0 = x then 1 else 1 + slowReads a x (i + 1)) else 0
termination_by a.size - i

/-- The slow search breaks the bound of `Fast`. -/
def SlowSearchIsCaught : Prop :=
  ∃ (a : Array Int) (x : Int), ¬ slowReads a x 0 ≤ Nat.log2 a.size + 1

end BinarySearch
