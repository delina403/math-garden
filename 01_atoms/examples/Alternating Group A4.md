---
id: "cas-atfqkg50"
type: example
domains: [abstract-algebra]
aliases:
  - "A4"
instantiates:
  - "[[Group]]"
sources:
  - "[[Source - Gallian - Contemporary Abstract Algebra]]"
status: verified
---

# Alternating Group $A_4$

## Construction

The **alternating group $A_4$** is the [[Group|group]] of all even permutations of $\{1, 2, 3, 4\}$ under function composition. Explicitly,
$$A_4 = \{e, (12)(34), (13)(24), (14)(23), (123), (132), (124), (142), (134), (143), (234), (243)\}.$$

## Key Properties & Invariants

* **Order:** $|A_4| = 4! / 2 = 12$.
* **Element orders:** $1$ identity element (order $1$), $3$ double transpositions (order $2$), and $8$ three-cycles (order $3$).
* **Non-abelian:** Multiplication does not commute, since
  $$(123)(124) = (13)(24) \ne (14)(23) = (124)(123).$$
* **Subgroup spectrum:** $A_4$ has subgroups of orders $1, 2, 3, 4, 12$, and **no** [[Subgroup|subgroup]] of order $6$.

## Remarks

> [!remark|visual]
> Geometrically, $A_4$ is the rotational symmetry group of a regular tetrahedron: each $3$-cycle is a $120^\circ$ rotation about a vertex-to-opposite-face axis, and each double transposition is a $180^\circ$ rotation through the midpoints of opposite edges.

> [!remark|intuition]
> $A_4$ is the smallest finite group witnessing [[Converse of Lagrange Theorem Fails]].
