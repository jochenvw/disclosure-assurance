---
name: claim-classification
description: Classify one extracted claim into the controlled claim taxonomy with Microsoft-Decision-1.1. The category selects the verification methods.
metadata:
  version: 1.0.0
  model: Microsoft-Decision-1.1
---
Decision skill. Input: one extracted claim (normalised claim, original statement, metric, value, unit, qualifiers).
Output: one category and its probability. Code maps the category to verification methods (`claims.METHODS`).

Each `## name (type)` section below is one Decision question; its label lines are the choice criteria.

## category (choice)
Classify the claim into exactly one category.

- `financial_fact`: A reported financial figure for a period, e.g. revenue, profit or capital expenditure.
- `derived_financial_fact`: A figure computed from other figures, e.g. growth rates, margins or ratios.
- `workforce_composition`: Headcount or composition of the workforce or a team, including percentages of a team.
- `operational_fact`: A past operational event or activity that could be documented, e.g. upgrades or investments made.
- `qualitative_fact`: A descriptive or promotional statement without a measurable figure.
- `strategic_statement`: A forward-looking target, commitment, promise or strategic intention.
