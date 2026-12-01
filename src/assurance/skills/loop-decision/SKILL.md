---
name: loop-decision
description: Choose the next step of the bounded verification loop (search again or stop with a decision), with Microsoft-Decision-1.1.
metadata:
  version: 1.0.0
  model: Microsoft-Decision-1.1
---
Decision skill inside the evidence assessment (one Decision request together with `evidence-relevance` and
`evidence-sufficiency`). Input: the claim, the retrieved passages and the iteration. Output: the next action.
Code enforces the allowed transitions (`verification.next_state`): "sufficient" needs a relevant passage,
"exhausted" needs a reformulated query, and the iteration limit is absolute.

## next_action (choice)
This is retrieval iteration {iteration} of at most {max_iterations}. Choose the next step of the verification loop.

- `retrieve_more`: The relevant authoritative figures or statements have not all been found yet; another search could find them.
- `sufficient_verify`: The evidence states the authoritative value(s) needed and they agree with the claim.
- `sufficient_contradict`: The evidence states the authoritative value(s) needed and they disagree with the claim.
- `conflicting`: Authoritative passages disagree with each other about the claimed fact.
- `exhausted`: The reference material does not appear to cover this claim; further searches are unlikely to help.
