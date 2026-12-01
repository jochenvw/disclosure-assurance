---
name: evidence-retrieval
description: Retrieve approved, authoritative reference passages for one claim from the reference index only. Conventional code; no model prompt.
metadata:
  version: 2.0.0
  implementation: search.retrieve_reference
---
Code skill: this file documents the contract; nothing here is sent to a model. The `claim-verification` agent
calls it through its `search_reference(query)` tool.

Input: a query written by the agent. The reporting period and the recorded reference versions come from the
workflow, never from the model.

Output: up to 5 passages (`Evidence`) with document id, version, section, location and text.

Rules enforced in code:
- The target is fixed to the reference index (`northstar-reference`); there is no index parameter. A purpose that
  reads an index it may not read raises `ScopeViolation` (`search.ALLOWED`).
- Filter: `authority eq 'authoritative' and approval_status eq 'approved'`, plus the claim's reporting period.
- Every returned passage is checked again (`search.admissible`): authoritative, approved, right period and exactly
  the reference version recorded for the review. Anything else is dropped and counted.
- Backend: Foundry IQ knowledge base (reference knowledge source only) or direct hybrid search (`RETRIEVAL_BACKEND`).
- Telemetry: purpose, index, backend, filter, returned document ids and versions, duration; never passage text.
