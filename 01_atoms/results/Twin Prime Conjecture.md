---
id: "res-fcrka1rm"
type: result
role: conjecture
domains: [number-theory]
aliases: []
statement_depends_on: []
proofs: []
witness: []
generalizes: []
analogous_to: []
sources: []
status: draft
---

# Twin Prime Conjecture

## Statement

There exist infinitely many prime numbers $p \in \mathbb{N}$ such that $p + 2$ is also prime. Equivalently, if $p_n$ denotes the $n$-th prime,
$$\liminf_{n \to \infty} (p_{n+1} - p_n) = 2.$$

## Partial Results & Evidence

* **Yitang Zhang (2013):** First proved that prime gaps stay bounded infinitely often, establishing
  $$\liminf_{n \to \infty} (p_{n+1} - p_n) \le 7 \times 10^7.$$
* **Maynard & Polymath8b (2013?2014):** Reduced the unconditional bound to
  $$\liminf_{n \to \infty} (p_{n+1} - p_n) \le 246$$
  (and $\le 6$ conditional on the generalized Elliott?Halberstam conjecture).
* **Computational Evidence:** Over $3.3 \times 10^{15}$ twin prime pairs are known below $10^{18}$, matching the Hardy?Littlewood asymptotic prediction.

## Remarks

> [!remark|intuition]
> Even though primes thin out roughly like $1 / \ln x$, probabilistic heuristics predict that the count $\pi_2(x)$ of twin primes below $x$ still grows without bound:
> $$\pi_2(x) \sim \frac{2 C_2 x}{(\ln x)^2} \to \infty.$$
