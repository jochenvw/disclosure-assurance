---
name: evidence-relevance
description: Judge whether one retrieved reference passage is relevant to the claim under verification, with Microsoft-Decision-1.1.
metadata:
  version: 1.0.0
  model: Microsoft-Decision-1.1
---
Decision skill, asked once per retrieved passage inside the evidence assessment (one Decision request together with
`evidence-sufficiency` and `loop-decision`). Input: the claim and the retrieved passages. Output: a probability per
passage; code keeps passages at or above 0.5 as relevant.

## relevant (noul)
Is passage {passage} relevant to the claim: does it state the same metric for the same entity, population and period,
or an operand needed to derive the claimed figure?
