# Engine `smt`: a query for Z3

Use it for arithmetic, bit operations, bounds, and formats: the question has no order of steps. The file states the negation of the claim. `unsat` means that the claim holds for every value.

Config: `file`, `defines` (name, sort, and value, so that a control can change them), `show` (names to print), and `wall_s`. Do not write `(check-sat)`. badstate adds it.

`smt/size.smt2`:

```smt2
; src/buffer.c:40. The size of a buffer does not wrap around.
(declare-const n (_ BitVec 32))
(assert (=> LIMIT (bvule n #x10000000)))
(assert (not (bvuge (bvmul n #x00000008) n)))
```

```yaml
    engine: smt
    subject: model
    config:
      file: smt/size.smt2
      defines: {LIMIT: [Bool, "true"]}
      show: [n]
    controls:
      - {id: no-limit, title: "Without the limit, the size wraps around", set: {defines: {LIMIT: [Bool, "false"]}}}
```

Use bit vectors for machine numbers. Integers in Z3 have no limit.
