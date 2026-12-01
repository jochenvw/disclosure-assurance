# Findings: Northstar disclosure assurance demo

**Bottom line.** The engine works end to end on Azure. On the seeded draft annual report it found all 16 deliberate errors, accepted no incorrect claim and verified all 6 correct ones, in 46 seconds and 100 model calls. The weak spots are signal-to-noise (finding precision 0.58) and named-entity extraction at ingestion (0.625). Most effort went into platform friction and model behaviour, not the engine logic.

Evidence: run `R20261130-202803-5de1` (`reports/R20261130-202803-5de1.md`) and `reports/evals/*.json`. Region: Sweden Central.

## 1. Results

### 1.1 End to end

| Metric | Result | Reading |
|---|---|---|
| Deliberate errors detected | 16 / 16 | Every seeded error surfaced, whether a contradiction, an inconsistency, strategy, tone or language |
| False acceptance | 0 | No incorrect claim marked Verified. This is the metric that matters most for assurance |
| Correct claims verified | 6 / 6 | The engine did not reject good claims |
| Claim extraction recall / precision | 1.0 / 0.952 | 21 extracted vs 20 annotated. One extra claim, none missed |
| Verdicts | 6 Verified · 5 Contradicted · 3 Unresolved · 7 Not applicable | The 3 Unresolved are operational claims absent from the reference. Unresolved is the correct outcome for them, not a failure |
| Completion gate | Review execution complete, coverage 1.0 | 14/14 verification tasks reached a terminal state |
| Cost | 46 s · 100 model calls · 97.6K input / 7.1K output tokens | Cheap enough to run on every draft |
| Finding precision | 0.58 | 13 findings fall outside the annotations, mostly defensible: the "€4,2" decimal comma, mild tone flags |
| Mutation robustness | 4 / 4 | Injected value, period, percentage and strategy changes all caught |

### 1.2 Skills, measured one at a time

| Tier | Skills | Result |
|---|---|---|
| Perfect on golden set | claim_extraction, claim_classification, evidence_retrieval (both backends), evidence_relevance, evidence_sufficiency, loop_decision, claim_verification, relationship_discovery, internal_consistency, strategic_alignment, tone_of_voice | 1.0 on the primary metric. claim_verification: false acceptance 0, 1.4 iterations and 5 s per claim |
| Good, not perfect | english_language | precision 0.83, recall 1.0, meaning preservation 1.0 |
| Weakest | metadata_classification (ingestion) | category 0.90, entity 0.625 |

**Caveat.** The golden sets hold 3–12 cases per skill. They show that each mechanism works, not that it is statistically reliable. Model outputs vary between runs.

## 2. Agent and model findings

| # | Finding | Mechanism | Fix applied |
|---|---|---|---|
| 1 | Models mis-copy long identifiers | The agent had to cite ~150-character base64 search keys. One wrong character dropped the evidence, so a claim went Unresolved | Evidence gets short ids (`E1`, `E2`, …). The pool maps them back to chunk ids in code |
| 2 | Models echo formatting | Locations came back as `[S4.P2]` and were silently dropped from findings | Brackets are stripped in code |
| 3 | Rare runaway generations | One call ran for ~177 s and timed out two claims | Output is capped at 4,000 tokens per call |
| 4 | Decision gives up too early | Microsoft-Decision-1.1 often picked "exhausted" at iteration 1 | `next_state` allows "exhausted" only after one reformulated query and turns an early "exhausted" into retrieve-more. The same rule blocks "sufficient" when no relevant passage exists |
| 5 | The verdict must not be model-owned | A model saying "Verified" is not evidence | `decide_verdict` is deterministic. Verified requires sufficient, relevant, authoritative evidence cited by id |
| 6 | Retrieval is a trust boundary | Without a filter, the draft's own wrong figures come back as "evidence" | A hardcoded authority filter, re-checked in code. The agent cannot remove it |

**Design conclusion.** Deterministic orchestration with narrow model calls was the right split. Every failure above was contained and fixable in code because the model never owned control flow, ids or the verdict.

## 3. Infrastructure findings

| # | Finding | Effect | Resolution |
|---|---|---|---|
| 1 | Tenant policy forces Storage public access off | The data plane was unreachable from the laptop | The tag `SecurityControl: Ignore` exempts the demo account. Shared keys stay disabled, so access is Entra ID + RBAC only |
| 2 | A Network Security Perimeter (NSP) does not help behind the corporate VPN | The VPN hides the client IP, so no inbound IP rule matches | Runs went through Azure Container Instances with a managed identity until the tag was applied. NSP and workaround are now removed |
| 3 | A Decision capacity change applies to ARM but not to the data plane | 429 throttling continued at the old limit | Delete and recreate the deployment after a capacity change |
| 4 | Deployment names cannot contain "microsoft" | `azd up` failed | The deployment is named `decision-1-1` |
| 5 | Search → Function uses a Function key | The only secret in the system | Read from ARM at setup, never stored. Enterprise fix: Entra auth on the Function (`architecture.md` §8) |
| 6 | Custom spans land in `AppDependencies`, attributes in `Properties` | Kusto Query Language (KQL) queries must parse `Properties` | 8 queries in `queries.kql`, tested live |

## 4. Bugs caught by evaluation

The end-to-end and mutation evals found five defects that the 26 offline tests passed:

1. Report claims lacked value, unit and period, so extraction scored 0.4.
2. The mutation eval hardcoded the claim category instead of calling the classifier.
3. The short-id gap (§2.1) appeared as one Unresolved claim.
4. The runaway generation (§2.3) appeared as two timeouts.
5. The `runs` and `claims` CLI commands read non-existent ledger fields.

**Implication.** Offline tests guard the code paths; only live evals against golden data catch model-interaction defects. Both are needed.

## 5. What follows

| Priority | Action | Why |
|---|---|---|
| 1 | Grow the golden sets to 30–50 cases per skill and repeat runs | Turns "the mechanism works" into a reliability number with variance |
| 2 | Raise finding precision: tighten tone and language thresholds, add a locale rule for decimal commas | 0.58 means reviewers triage about 4 noise findings per 10 |
| 3 | Improve entity extraction at ingestion | 0.625 is the lowest score, and metadata feeds retrieval filters |
| 4 | Enterprise hardening per `architecture.md` §8 | Private endpoints, Function Entra auth and the removal of the policy exemption are required before real data |
