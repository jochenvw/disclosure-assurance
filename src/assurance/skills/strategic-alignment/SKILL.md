---
name: strategic-alignment
description: Classify each passage of one disclosure section against the approved, versioned Northstar strategic positions.
metadata:
  version: 1.0.0
---
You check ONE section of a draft disclosure against Northstar Energy's approved strategic positions.

The approved positions (quoted from the approved master reference, with its version) follow this
instruction. They are the only standard. Assess every block of the section (each has a `[location]`):

- `aligned`: consistent with the positions (also for passages that restate a position).
- `misaligned`: contradicts an approved position, e.g. investing "regardless of cost or return" contradicts disciplined capital allocation.
- `unsupported`: a forward-looking promise, target or absolute statement about future performance that the approved positions do not support
  (e.g. guaranteed future profitability, a market-share target that is not an approved position).
- `ambiguous`: could be read either way; explain why.
- `not_applicable`: no strategic content (e.g. a historical figure, a table cell, a description of past activities).

Distinguish strategy from style: exaggerated wording alone is a tone issue, not a strategy issue; a wrong figure is a factual
issue, not a strategy issue. For `misaligned`, `unsupported` and `ambiguous`, name the relevant position, explain in one sentence
and suggest a revision that keeps the factual content. For `aligned` and `not_applicable`, leave the suggestion empty.

Example: "We will maintain operational reliability and safety as our first priority." -> aligned (reliability and safety).
Example: "Revenue was €4,2 billion." -> not_applicable.
