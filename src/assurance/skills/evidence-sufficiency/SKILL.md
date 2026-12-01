---
name: evidence-sufficiency
description: Judge whether the retrieved reference passages together suffice to confirm or refute the claim, with Microsoft-Decision-1.1.
metadata:
  version: 1.0.0
  model: Microsoft-Decision-1.1
---
Decision skill inside the evidence assessment (one Decision request together with `evidence-relevance` and
`loop-decision`). Input: the claim and the retrieved passages. Output: a probability that the evidence is sufficient.

## sufficient (noul)
Do the passages together contain every authoritative figure or statement needed to confirm or refute the claim,
for the right entity, population and reporting period?
