; Is there a window whose middle is outside the window?
; 32-bit signed integers, as in Java, C, Go on 32-bit machines, and Rust i32.
(declare-const lo (_ BitVec 32))
(declare-const hi (_ BitVec 32))
(define-const two (_ BitVec 32) (_ bv2 32))
(define-const mid (_ BitVec 32)
  (ite SAFE
    (bvadd lo (bvsdiv (bvsub hi lo) two))   ; lo + (hi - lo) / 2
    (bvsdiv (bvadd lo hi) two)))            ; (lo + hi) / 2
(assert (bvsle (_ bv0 32) lo))
(assert (bvslt lo hi))
(assert (not (and (bvsle lo mid) (bvslt mid hi))))
