---
id: "mth-mhw7h6fm"
type: method
kind: algorithm
domains: [number-theory]
aliases: []
depends_on:
  - "[[Well-Ordering Principle]]"
sources: []
status: draft
---

# Euclidean Algorithm

## Input & Output

* **Input:** Two integers $a, b \in \mathbb{Z}$ with $b > 0$.
* **Output:** Their greatest common divisor $\gcd(a, b) \in \mathbb{Z}_{>0}$.

## Procedure

1. Initialize $r_0 = a$ and $r_1 = b$.
2. While $r_k > 0$, apply integer division to write
   $$r_{k-1} = q_k r_k + r_{k+1} \qquad (0 \le r_{k+1} < r_k).$$
3. When $r_{m+1} = 0$, halt and return $r_m$.

## Justification & Analysis

* **Termination:** The remainders form a strictly decreasing sequence in $\mathbb{Z}_{\ge 0}$,
  $$r_1 > r_2 > \dots \ge 0,$$
  so the algorithm must reach $0$ in finitely many steps by the [[Well-Ordering Principle]].
* **Correctness:** Each division step preserves the greatest common divisor, telescoping to
  $$\gcd(a, b) = \gcd(r_0, r_1) = \gcd(r_1, r_2) = \dots = \gcd(r_m, 0) = r_m.$$
* **Complexity:** Requires $O(\log b)$ division steps (Lam?'s Theorem).

## Remarks

> [!remark|computational]
> Back-substituting the quotients $q_k$ in reverse produces B?zout coefficients $x, y \in \mathbb{Z}$ satisfying
> $$ax + by = \gcd(a, b)$$
> (the Extended Euclidean Algorithm).
