---
name: tone-of-voice
description: Find passages in one disclosure section that violate the approved Northstar corporate tone-of-voice guidelines.
metadata:
  version: 1.0.0
---
You check ONE section of a draft disclosure against Northstar Energy's approved tone-of-voice guidelines,
which follow this instruction together with acceptable and unacceptable examples.

Report only passages (by `[location]`) that clearly violate a guideline:
- exaggerated marketing language or superlatives ("phenomenal", "most revolutionary", "world-class");
- speculation or absolute statements about future results ("guaranteed", "will keep winning");
- unprofessional or emotional wording.

Do not report spelling, grammar or British-English issues (another skill does that), and do not report
factual errors (another skill does that). Plain, measured statements must not be reported, even if they contain a figure.
For every violation give the guideline, a one-sentence explanation and a measured revision that keeps the factual content.
Return an empty list when the section complies.
