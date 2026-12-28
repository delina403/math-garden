---
id: "mth-jmkmnzjj"
type: method
kind: proof-technique
domains: [abstract-algebra]
aliases: []
depends_on:
  - "[[Subgroup]]"
sources:
  - "[[Source - Gallian - Contemporary Abstract Algebra]]"
status: verified
---

# Coset Partition Counting

## Core Idea

Decompose a finite [[Group|group]] $G$ into the disjoint left translates of a [[Subgroup|subgroup]] $H \le G$,
$$gH = \{gh : h \in H\} \qquad (g \in G).$$
Because every translate has the exact same cardinality as $H$, counting elements yields a clean divisibility identity.

## Proof Blueprint

1. Fix $H \le G$ and define left cosets $gH = \{gh : h \in H\}$ for each $g \in G$.
2. Verify that distinct left cosets cover $G$ and are pairwise disjoint as the equivalence classes of
   $$x \sim y \iff x^{-1}y \in H.$$
3. Construct the explicit bijection
   $$\varphi_g : H \to gH, \qquad \varphi_g(h) = gh,$$
   to show $|gH| = |H|$ for all $g \in G$.
4. Sum cardinalities over the distinct cosets to conclude
   $$|G| = [G : H] \cdot |H|.$$

## When to Use

> [!remark|intuition]
> Reach for coset partition counting whenever a problem asks to prove that one finite group-theoretic size divides another (e.g., [[Lagrange Theorem|Lagrange's Theorem]] or orbit-stabilizer counting).

## Remarks
