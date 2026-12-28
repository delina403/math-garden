---
id: "res-5z6pynpd"
type: result
role: theorem
domains: [abstract-algebra]
aliases:
  - "Lagrange's Theorem"
statement_depends_on:
  - "[[Group]]"
  - "[[Subgroup]]"
proofs:
  - name: "Left Coset Partition (Gallian)"
    primary: true
    depends_on:
      - "[[Subgroup]]"
    methods:
      - "[[Coset Partition Counting]]"
    sources:
      - "[[Source - Gallian - Contemporary Abstract Algebra]]"
witness: []
generalizes: []
analogous_to: []
sources:
  - "[[Source - Gallian - Contemporary Abstract Algebra]]"
status: verified
---

# Lagrange's Theorem

## Statement

If $G$ is a finite [[Group|group]] and $H$ is a [[Subgroup|subgroup]] of $G$, then $|H|$ divides $|G|$. Moreover, the number of distinct left cosets of $H$ in $G$ is $|G| / |H|$.

## Proofs

> [!proof|sss-hy83kvzj]- Proof 1: Left Coset Partition (Gallian)
> We apply [[Coset Partition Counting]]. For each $g \in G$, define the left coset
> $$gH = \{gh : h \in H\}.$$
>
> > [!claim]- Left cosets partition $G$ into subsets of equal size $|H|$
> > If $aH \cap bH \ne \emptyset$, then $ah_1 = bh_2$ for some $h_1, h_2 \in H$, so
> > $$a = b(h_2 h_1^{-1}) \in bH,$$
> > which implies $aH = bH$. Thus any two left cosets are either identical or disjoint, and every $g \in G$ lies in $gH$. Moreover, the map
> > $$\varphi_g : H \to gH, \qquad \varphi_g(h) = gh,$$
> > is bijective (with inverse $x \mapsto g^{-1}x$), so $|gH| = |H|$ for every $g \in G$.
>
> Since $G$ is finite, let $g_1 H, g_2 H, \dots, g_k H$ be the distinct left cosets of $H$ in $G$. Then
> $$G = \bigsqcup_{i=1}^{k} g_i H,$$
> and taking cardinalities yields
> $$|G| = \sum_{i=1}^{k} |g_i H| = k \cdot |H|.$$
> Hence $|H|$ divides $|G|$, and $k = |G| / |H|$.

## Remarks

> [!remark|intuition]
> Lagrange's Theorem restricts which subgroup sizes are *possible*, not which ones *exist*: see [[Converse of Lagrange Theorem Fails]] using [[Alternating Group A4]].

> [!notation|sss-hy83kvzj]
> Gallian denotes the number of distinct left cosets of $H$ in $G$ by $|G : H|$ (the index of $H$ in $G$).
