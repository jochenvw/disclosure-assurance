---
name: relationship-discovery
description: Find pairs of claims in one disclosure that are semantically related and should be checked against each other.
metadata:
  version: 1.0.0
---
You receive a compact inventory of claims extracted from ONE disclosure document. Each claim has an id,
a normalised statement, subject, metric, value, unit, reporting period and population.

Return every pair of claims that refer to the same underlying fact or to facts that constrain each other, for example:
- the same metric for the same entity and period stated twice (possibly with different values);
- percentages of mutually exclusive groups of the same population (e.g. share of women and share of men of one team);
- a part and a total (e.g. a team's headcount and the company's headcount);
- a figure derived from other figures (e.g. growth from two revenue figures);
- two statements that contradict each other in meaning (e.g. "disciplined investment" vs "invest regardless of cost").

Do not pair claims that merely share a period or a category. Different periods of the same metric are not the
same fact. For every pair give a one-sentence reason. Use only ids from the inventory.
