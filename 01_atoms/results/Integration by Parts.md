---
id: "res-z2178dsf"
type: result
role: theorem
domains: [real-analysis]
aliases: []
statement_depends_on: []
proofs:
  - name: "From the Product Rule and FTC"
    primary: true
    depends_on: []
    methods: []
    sources:
      - "[[Source - Fall 2026 - MATH 102 Calculus II]]"
witness: []
generalizes: []
analogous_to: []
sources:
  - "[[Source - Fall 2026 - MATH 102 Calculus II]]"
status: draft
---

# Integration by Parts

## Statement

Let $u, v : [a, b] \to \mathbb{R}$ be continuously differentiable functions on $[a, b]$. Then
$$\int_a^b u(x) v'(x) \, dx = \bigl[u(x) v(x)\bigr]_a^b - \int_a^b u'(x) v(x) \, dx.$$

## Proofs

> [!proof|sss-xk2gwrjj]- Proof 1: From the Product Rule and FTC
> By the Product Rule on $[a, b]$,
> $$(u \cdot v)'(x) = u'(x) v(x) + u(x) v'(x).$$
> Since $u, v, u', v'$ are continuous on $[a, b]$, integrating both sides over $[a, b]$ and applying the Fundamental Theorem of Calculus gives
> $$\bigl[u(x) v(x)\bigr]_a^b = \int_a^b u'(x) v(x) \, dx + \int_a^b u(x) v'(x) \, dx.$$
> Rearranging terms yields the desired identity.

## Remarks

> [!remark|computational]
> In Calculus II computations, choose $u$ by the **LIATE** priority heuristic (**L**ogarithmic, **I**nverse trigonometric, **A**lgebraic, **T**rigonometric, **E**xponential) so differentiating $u$ simplifies faster than integrating $v'$ complicates.
