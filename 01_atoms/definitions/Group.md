---
id: "fnd-827jz7gp"
type: definition
domains: [abstract-algebra]
aliases: []
depends_on:
  - "[[Set (ZFC)]]"
generalizes: []
analogous_to: []
sources:
  - "[[Source - Gallian - Contemporary Abstract Algebra]]"
status: verified
---

# Group

## Definition

A **group** is a pair $(G, \cdot)$ consisting of a [[Set (ZFC)|set]] $G$ and a binary operation $\cdot : G \times G \to G$ satisfying:

1. **Associativity:** For all $a, b, c \in G$,
   $$(a \cdot b) \cdot c = a \cdot (b \cdot c).$$
2. **Identity:** There exists $e \in G$ such that for all $a \in G$,
   $$e \cdot a = a \cdot e = a.$$
3. **Inverses:** For every $a \in G$, there exists $a^{-1} \in G$ such that
   $$a \cdot a^{-1} = a^{-1} \cdot a = e.$$

The **order** of a group $G$, written $|G|$, is the cardinality of its underlying set.

## Remarks

> [!remark|intuition]
> Groups formalize symmetry: elements are reversible transformations, multiplication is composition, $e$ is "do nothing," and inverses undo a transformation.
