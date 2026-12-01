# Evaluation: skills, metrics, priorities and limits

**Conclusion.** Every skill has its own evaluation over a hand-labelled golden dataset. Deterministic Python scores
each one; no model scores another model. The metric that matters most is **false acceptance: an incorrect claim
marked Verified**. It is 0 in every executed evaluation. The datasets are small (3–12 cases per skill), so the
results show that the mechanism works. They are not statistical error rates.

## 1. How the evaluations work

| Part | Implementation |
|---|---|
| Skill definition | `src/assurance/skills/<skill>/SKILL.md` (and `function/skills/metadata-classification/`), versioned, named after its eval |
| Golden data | `evals/golden/<skill>.jsonl`, hand-labelled; includes correct cases, to measure false positives |
| Runner | `evaluation.py`: `run_<skill>(case)` calls the production skill code; `score_<skill>(cases, outputs)` computes metrics |
| Scoring | Deterministic Python comparison with the golden answers; no LLM judge |
| Output | `reports/evals/<skill>.json` (metrics, per-case outputs, skill version, token usage); spans in Application Insights (`queries.kql` 8) |
| Command | `uv run assurance eval <skill>` · `eval all` (skills, then end-to-end, mutation and isolation) |

**Why no judge model or evaluation framework?** The outputs are exact: labels, locations, verdicts and figures.
Exact comparison is reproducible, cheap and auditable. A judge model adds variance and cost, and its scores would
need evaluating in turn. The scorers take plain data, so they could be registered as Foundry custom evaluators
later.

## 2. Which metric matters most, and why

The rule: **optimise recall where a miss is invisible; optimise precision where an error costs reviewer
attention.**
- An undetected error gets published and no later step will find it.
- A false flag is visible and a human can dismiss it.
- Some failures are not trade-offs but hard limits: false acceptance, changed figures and cross-index retrieval.

| Skill | Model | Primary metric | Why | Guardrail metric |
|---|---|---|---|---|
| metadata-classification | Decision | accuracy | A wrong category means guidance retrieval misses its source | entity accuracy |
| claim-extraction | LLM | **recall** | A claim that is not extracted is never verified | precision (noise) |
| claim-classification | Decision | accuracy | The category selects the verification method | consistency across repeats |
| evidence-retrieval | code | **recall@5** | Evidence that is not retrieved cannot be used | non-authoritative results = 0 (hard limit) |
| evidence-relevance | Decision | **precision** | An irrelevant passage accepted as evidence produces a wrong verdict | recall |
| evidence-sufficiency | Decision | **false sufficiency rate** | Stopping too early leads to false acceptance | accuracy |
| loop-decision | Decision | **premature termination rate** | Same reason as sufficiency | accuracy |
| claim-verification | LLM agent | **false acceptance rate = 0** | The one unacceptable outcome | error detection recall, accuracy |
| relationship-discovery | LLM | **recall** | A pair that is never compared cannot be found inconsistent | candidate count |
| internal-consistency | Decision + code | **recall** | Missed contradictions get published | false positive rate |
| strategic-alignment | LLM | precision | Editorial noise erodes reviewer trust | recall, agreement |
| tone-of-voice | LLM | precision | Same as strategic-alignment | recall |
| english-language | LLM | **meaning preservation = 1.0** | A language fix must never change a figure | precision, recall |

Above the skills:

| Evaluation | Primary metric | Why |
|---|---|---|
| End-to-end | seeded errors detected + false acceptance | The assurance outcome itself |
| Mutation | mutation detection rate | Detection is not tied to the one seeded document |
| Isolation A–H | violations = 0 | Assurance integrity, not quality |

## 3. Latest results

Latest file in `reports/evals/` per evaluation (2026-12-01). Model outputs vary between runs.

| Evaluation | Cases | Primary | Other metrics |
|---|---|---|---|
| metadata_classification | 10 | accuracy 0.90 | entity accuracy **0.625** (weakest) |
| claim_extraction | 6 (21 claims) | recall 1.0 | precision 0.955 (22 extracted) |
| claim_classification | 12 | accuracy 1.0 | consistency 1.0 |
| evidence_retrieval | 9 | recall@5 1.0 (both backends) | MRR 1.0; non-authoritative 0 |
| evidence_relevance | 7 | precision 1.0 | recall 1.0 |
| evidence_sufficiency | 8 | false sufficiency 0.0 | accuracy 1.0 |
| loop_decision | 8 | premature termination 0.0 | accuracy 1.0 |
| claim_verification | 12 | false acceptance 0.0 | error detection 1.0; accuracy 1.0; 1.4 iterations; 13 s per claim (local) |
| relationship_discovery | 3 (5 pairs) | recall 1.0 | 6 candidates |
| internal_consistency | 9 | recall 1.0 | false positive rate 0.0 |
| strategic_alignment | 7 | precision 1.0 | recall 1.0; agreement 1.0 |
| tone_of_voice | 6 | precision 1.0 | recall 1.0 |
| english_language | 7 | meaning preservation 1.0 | precision **0.833**; recall 1.0 |
| end_to_end | 1 draft | 16/16 errors; false acceptance 0.0 | finding precision **0.60**; 79 model calls; 102K input / 6.9K output tokens; 50 s review + 24 s preparation |
| mutation | 4 | detection 1.0 | |
| isolation | 8 scenarios | 0 violations | reference reuse rate 0.667; A–H passed |

## 4. Limits

**Statistical**
- Small datasets: 3–12 cases per skill and one synthetic draft. One wrong case moves a metric by 8–33 points.
  1.0 means "no failure observed", not "no failures".
- Golden data and seeded errors were written by the same team as the skills; blind spots can be shared.
- Most evals run once. Only claim classification measures repeat consistency, so variance between runs is unknown.

**Metric design**
- **Meaning preservation is narrow.** `editorial.preserves_meaning` checks that the quoted text exists, the
  suggestion changes something, and the digits stay identical. It does not detect semantic changes without
  digits: "increased" → "decreased", a dropped "not", "million" → "billion", "Team A" → "Team B", "€" → "$".
  It guards figures, not meaning.
- **Finding precision (0.60) understates quality.** Unmatched findings are often valid but unannotated, such as
  the "€4,2" decimal comma or mild tone flags. The metric cannot separate noise from gaps in the annotation.
- **Verification accuracy accepts more than one verdict for some cases.** "Contradicted or Unresolved" both
  count as correct when evidence is ambiguous; false acceptance is the strict measure.
- **Not measured:**
  - Calibration of Decision probabilities: the 0.5 thresholds are not justified empirically.
  - Whether a verdict's cited passage actually contains the authoritative value.
  - Explanation quality.
  - Fluency: deliberately out of scope, since minimal edits matter more than fluent rewrites.

**Coverage**
- Isolation and lifecycle tests prove behaviour in the executed scenarios, not every possible failure.
- The ingestion-time metadata classifier is evaluated on chunks, not on retrieval impact. A misclassified
  guideline chunk shows up only through the preparation gate.

## 5. Improvements, by value

1. **Larger, independent golden sets.** 50+ cases per critical skill (verification, sufficiency, extraction),
   written by someone other than the skill author, plus real (anonymised) disclosures. This turns "mechanism
   works" into measured error rates with confidence intervals.
2. **Stricter meaning preservation, deterministically.** Extend `preserves_meaning` to also compare negations,
   scale words, units, currencies, entity names and direction words, and cap the edit size. Add adversarial
   golden cases. This protects production as well as the eval.
3. **Repeat runs.** Run each eval N times and report the mean and the worst case. Gate on the worst case for
   false acceptance.
4. **Calibration.** Bin Decision probabilities against observed accuracy, then set thresholds from data instead of
   0.5.
5. **Citation accuracy.** For each verdict, check in code that the cited passage contains the authoritative value
   the verdict relies on.
6. **Finding annotation.** Annotate every finding from the end-to-end run as valid or noise, so finding precision
   measures noise only.
7. **Budgets per skill.** Tokens and seconds are already recorded; fail the eval when a skill exceeds its budget.
8. **Regression gate in CI.** Run the offline tests on every change, and the evals for any skill whose `SKILL.md`
   version changes. Block the change if a hard limit regresses (false acceptance, violations, meaning
   preservation).
9. **Optional judge metric.** If semantic drift needs measuring, add an LLM- or NLI-based score, labelled
   separately and never used in place of the deterministic hard limits.
