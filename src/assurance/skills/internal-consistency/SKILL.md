---
name: internal-consistency
description: Classify how two claims from the same draft relate, then check the relationship with deterministic constraints. Draft only; never reference material.
metadata:
  version: 1.0.0
  model: Microsoft-Decision-1.1
---
Decision skill plus conventional code. Input: two candidate claims from `relationship-discovery`.
Microsoft-Decision-1.1 answers the questions below; code (`consistency.check`) then applies the constraints:
equivalent claims must state equal values, complementary shares of one population must not exceed 100%,
and a contradiction needs probability >= 0.5. Additional context comes only from the current draft
(`search.retrieve_draft`, fixed to the review run and draft version).

## relation (choice)
How are claim A and claim B related?

- `equivalent`: Both claims state the same metric for the same entity, population and period (values may differ).
- `complementary`: Both claims are shares of mutually exclusive groups of the same population, e.g. % women and % men of one team.
- `aggregation`: One claim is a part of the total stated by the other claim.
- `derived`: One claim's figure is calculated from the other claim's figure.
- `contradiction`: The claims cannot both be true in meaning, although no figure can be compared.
- `unrelated`: The claims are about different things, different populations or different periods.

## same_scope (noul)
Do both claims refer to the same entity, the same population or denominator and the same reporting period?
