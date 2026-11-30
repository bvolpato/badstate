# Engine `lean`: a proof for every case

Use it if bounds are not good enough: an algorithm, a data structure, or the core of a protocol for every number of actors. It is the most work. Core Lean 4 only, without Mathlib.

Config: `root`, `spec` (definitions and statements), `lib` (shared files), `wall_s`, and `obligations`. `spec` is compiled before `lib`, so `lib` can import `spec`, and not the other way. A review covers both. The `id` of an obligation is a Lean name, so use no `-`.

`proofs/Midpoint/Spec.lean`:

```lean
namespace Midpoint

def mid (lo hi : Nat) : Nat := lo + (hi - lo) / 2

def Inside : Prop := ∀ lo hi, lo < hi → lo ≤ mid lo hi ∧ mid lo hi < hi

/-- The condition is needed. -/
def ConditionIsNeeded : Prop := ¬ ∀ lo hi, lo ≤ mid lo hi ∧ mid lo hi < hi

end Midpoint
```

`proofs/Midpoint/Inside.lean`:

```lean
import Midpoint.Spec
namespace Midpoint

theorem inside : Inside := by
  intro lo hi h
  unfold mid
  omega

theorem conditionIsNeeded : ConditionIsNeeded := by
  intro h
  have := h 0 0
  simp [mid] at this

end Midpoint
```

```yaml
    engine: lean
    subject: model
    config:
      root: proofs
      spec: proofs/Midpoint/Spec.lean
      obligations:
        - {id: inside, statement: Midpoint.Inside, file: proofs/Midpoint/Inside.lean, theorem: Midpoint.inside}
        - {id: needed, statement: Midpoint.ConditionIsNeeded, file: proofs/Midpoint/Inside.lean, theorem: Midpoint.conditionIsNeeded, control: true}
```

A theorem takes the statements that it uses as hypotheses: `theorem c (a : A) (b : B) : C`, with `uses: [a, b]`. An obligation with `control: true` is the control of the check, so `controls` stays empty. `sorry`, `native_decide`, axioms, macros, and notation are refused.
