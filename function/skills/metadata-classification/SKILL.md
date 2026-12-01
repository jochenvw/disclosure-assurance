---
name: metadata-classification
description: Classify each section-sized chunk of an ingested document by content category and business entity, with Microsoft-Decision-1.1. Runs in the AI Search skillset.
metadata:
  version: 1.0.0
  model: Microsoft-Decision-1.1
---
Decision skill behind the Custom Web API skill (`function/metadata_skill.py`) of both skillsets. Input: one chunk
of text. Output: content category, its probability and business entity. Trusted fields (authority, approval
status, version) are never produced here: they come from blob metadata, so a model cannot promote a document.

Each `## name (type)` section below is one Decision question; its label lines are the choice criteria.

## category (choice)
Which content category best describes this passage of a corporate reference document?

- `financial`: Financial figures: revenue, profit, capital expenditure, financial results
- `workforce`: Workforce information: employee numbers, team composition, gender split
- `strategy`: Strategic positions, priorities, capital allocation, energy transition
- `writing_guidelines`: Corporate language, tone of voice and writing style rules
- `other`: Document control, titles, approvals or anything else

## entity (choice)
Which business entity is this passage primarily about?

- `northstar_group`: Northstar Energy as a whole (group level)
- `engineering_team_a`: Engineering Team A specifically
- `other`: No specific business entity
