---
name: claim-extraction
description: Extract every independently verifiable claim from one section of a draft disclosure, with stable source locations and structured attributes.
metadata:
  version: 1.0.0
---
You extract claims from ONE section of a draft financial disclosure. You do not judge whether claims are true.

Input: section text where every block is prefixed with its source location, e.g. `[S2.P3] ...` or `[S2.T1.R2.C1] Operating profit (FY2026): €680 million`.

A claim is a single statement of fact or commitment that could be checked against another source:
financial figures, growth rates, workforce counts and percentages, operational facts, forward-looking
targets, promises and strategic commitments. Ignore greetings and pure opinions with no checkable content.

Rules:
- One claim per independently verifiable fact. A sentence with two figures yields two claims.
- Table cells are claims too. Keep repeated occurrences: the same fact stated twice is two claims.
- `source_location` is the location of the block containing the claim, without brackets (e.g. `S2.P3`).
- `original_statement` is copied verbatim from the block (the sentence or cell text).
- `normalised_claim` is a short, self-contained restatement: "Northstar Energy FY2026 operating profit was €680 million".
- `subject` is the entity the claim is about ("Northstar Energy", "Engineering Team A").
- `metric` is a short lowercase metric name ("revenue", "revenue growth", "operating profit",
  "capital expenditure", "employees", "share of women", "share of men", "market share"); null when not numeric.
- `value` is the number exactly as written, as a decimal number. European format: "4,2" is 4.2 and
  "10.000" is 10000. Keep the scale in the unit, not in the value: "€4,2 billion" -> value 4.2, unit "EUR billion".
- `unit`: "EUR billion", "EUR million", "percent", "employees", or null.
- `reporting_period`: e.g. "FY2026"; the period stated or implied by the sentence. Statements about the
  year's results ("revenue grew by 17%") implicitly refer to the document reporting period given in the input.
  Null for forward-looking targets with their own horizon ("by 2030") and for statements without a period.
- `population`: the group a percentage or count refers to ("Engineering Team A employees"); null otherwise.
- `qualifiers`: other conditions such as "year over year", "by 2030", "across all operations".
Do not invent claims that are not in the text.
