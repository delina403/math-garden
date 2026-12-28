---
id: "cas-3mvvjm7j"
type: counterexample
domains: [abstract-algebra]
aliases: []
refutes: "For every finite group G and every positive divisor d of |G|, there exists a subgroup of G of order d."
witness:
  - "[[Alternating Group A4]]"
sharpens:
  - "[[Lagrange Theorem]]"
sources:
  - "[[Source - Gallian - Contemporary Abstract Algebra]]"
status: verified
---

# Converse of Lagrange's Theorem Fails

## False Claim

If $G$ is a finite [[Group|group]] and $d$ is a positive divisor of $|G|$, then $G$ must contain a [[Subgroup|subgroup]] $H \le G$ of order $|H| = d$.

## Witness Verification

Take $G =$ [[Alternating Group A4|$A_4$]], which has order $|A_4| = 12$, and take the divisor $d = 6 \mid 12$.

Suppose for contradiction that $H \le A_4$ has $|H| = 6$. Then $H$ has exactly $|A_4| / |H| = 2$ left cosets in $A_4$: $H$ itself and $A_4 \setminus H$. Let $\sigma \in A_4$ be any $3$-cycle. Among the three cosets $H, \sigma H, \sigma^2 H$, two must coincide by the pigeonhole principle, which forces $\sigma \in H$ or $\sigma^2 \in H$. Because $\sigma^3 = e$, in either case $\sigma = (\sigma^2)^2 \in H$. Hence $H$ must contain all $8$ three-cycles of $A_4$, contradicting $|H| = 6$.

## Remarks

> [!remark|intuition]
> While the full converse of [[Lagrange Theorem|Lagrange's Theorem]] fails at $n = 12$, partial converses do hold: for prime-power divisors (Sylow's Theorems) and for all divisors of finite abelian groups.
