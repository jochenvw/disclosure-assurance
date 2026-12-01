# Findings: Northstar disclosure assurance demo

**Bottom line.** The engine works end to end on Azure. On the seeded draft annual report it found all 16 deliberate errors, accepted no incorrect claim and verified all 6 correct ones, in 46 seconds and 100 model calls. The weak spots are signal-to-noise (finding precision 0.58) and named-entity extraction at ingestion (0.625). Most effort went into platform friction and model behaviour, not the engine logic.

Evidence: run `R20261130-202803-5de1` (`reports/R20261130-202803-5de1.md`) and `reports/evals/*.json`. Region: Sweden Central.

**Update (two indexes).** Reference and draft now live in separate indexes with fixed-scope retrieval and a deterministic preparation gate. All eight isolation and lifecycle scenarios pass with zero violations, and end-to-end quality matches the baseline. Each review now pays about 24 s of preparation (§6). §1 describes the baseline run; `reports/evals/*.json` hold the latest results.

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
| 6 | Retrieval is a trust boundary | Without a filter, the draft's own wrong figures come back as "evidence" | First a hardcoded authority filter. Now the draft is not in the reference search space at all (§6) |

**Design conclusion.** Deterministic orchestration with narrow model calls was the right split. Every failure above was contained and fixable in code because the model never owned control flow, ids or the verdict.

## 3. Infrastructure findings

| # | Finding | Effect | Resolution |
|---|---|---|---|
| 1 | Tenant policy forces Storage public access off | The data plane was unreachable from the laptop | The tag `SecurityControl: Ignore` exempts the demo account. Shared keys stay disabled, so access is Entra ID + RBAC only |
| 2 | A Network Security Perimeter (NSP) does not help behind the corporate VPN | The VPN hides the client IP, so no inbound IP rule matches | Runs went through Azure Container Instances with a managed identity until the tag was applied. NSP and workaround are now removed |
| 3 | A Decision capacity change applies to ARM but not to the data plane | 429 throttling continued at the old limit | Delete and recreate the deployment after a capacity change |
| 4 | Deployment names cannot contain "microsoft" | `azd up` failed | The deployment is named `decision-1-1` |
| 5 | Search → Function uses a Function key | The only secret in the system | Read from ARM at setup, never stored. Enterprise fix: Entra auth on the Function (`architecture.md` §8) |
| 6 | Custom spans land in `AppDependencies`, attributes in `Properties` | Kusto Query Language (KQL) queries must parse `Properties` | 13 queries in `queries.kql`, tested live |
| 7 | `azure-monitor-opentelemetry` 1.8 samples by default (`RateLimitedSampler`) | Rare spans, such as a blocked scope attempt, could be dropped; one row showed `ItemCount` 3 | `sampling_ratio=1.0` in `telemetry.setup()`. Audit telemetry must not be sampled |
| 8 | Run environment dominates latency | The same code ran 4× slower on a laptop over VPN with Azure CLI tokens than in-region with a managed identity (§6.5) | Measure in-region; compare like for like |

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

## 6. Retrieval isolation and index lifecycle management

**Bottom line.** Separating the subject of verification from the source of truth removed the circular-evidence failure mode by construction. Every executed isolation test recorded zero violations, and end-to-end quality is unchanged against the baseline. The cost is a preparation stage of about 24 s per review, mostly spent re-indexing the draft. This is an assurance integrity change, not a performance optimisation.

Evidence: `reports/evals/isolation.json`, `reports/evals/end_to_end.json`, run `R20261201-093708-dd90`. All runs were in-region in Azure Container Instances (ACI) with a managed identity, like the baseline. Same synthetic documents, same model deployments (gpt-5.4-mini, text-embedding-3-small, Microsoft-Decision-1.1).

### 6.1 Original failure mode and the change

| | Before | After |
|---|---|---|
| Search space | One index holding reference and draft chunks | Two indexes in the same AI Search service: `northstar-reference`, `northstar-draft` |
| What stops circular evidence | A mandatory authority filter on every query | The draft is not in the reference index. The authority, approval and period filters remain as a second line |
| Failure if the protection breaks | A missing filter returns the draft's own €680 million as "evidence" for €680 million | A missing filter still returns only approved reference material |
| Retrieval tools | One search function, filter applied inside | Fixed-scope functions per purpose. No index parameter exists; `_guard` rejects any purpose-to-index pair outside the allowlist in code |
| Lifecycle | Ingest once, mixed | Reference: persistent, re-ingested only on a fingerprint change. Draft: cleared and re-indexed per review, retained after it |
| Readiness | Assumed | Deterministic preparation gate (12 checks), recorded in the ledger before any claim is extracted |

Foundry IQ: the knowledge base `northstar-reference-kb` has one knowledge source over the reference index only. Draft context is retrieved through direct AI Search, so no second knowledge base exists.

### 6.2 Evaluation results (A–H)

| Scenario | Result | Evidence |
|---|---|---|
| A. Circular verification | Pass | 3 repetitions of €680 million: all Contradicted, evidence only `northstar-master-reference-fy2026` v3.0 (€620 million) |
| B. Missing authoritative evidence | Pass | 3 repetitions of "92% customer satisfaction": all Unresolved. Repetition in the draft is not evidence |
| C. Internal vs external | Pass | Identical correct: Verified/Verified, consistent. Identical incorrect: Contradicted/Contradicted, consistent. Conflicting: Verified/Contradicted, inconsistent |
| D. Stale draft isolation | Pass | Draft index holds only Draft B's run (3 chunks). 0 Draft A chunks retrieved. Draft A history kept in the ledger (Completed, 6 claims, 2 findings) |
| E. Reference freshness | Pass | Review E used v3.1, with evidence from v3.1 only; 0 superseded chunks returned. Review B stays traceable to v3.0. Restoring v1 processed 1 modification and 1 deletion; 0 v3.1 chunks remain |
| F. Unchanged reference | Pass | Reference reused twice; reference indexer not run; identical chunk ids. Reference check 0.3–0.6 s vs draft ingestion 9.2–10.2 s |
| G. Scope enforcement | Pass | 5 cross-scope attempts rejected with `ScopeViolation`; passing `index=` to the verifier tool raises `TypeError`; no tool exposes a scope parameter |
| H. Preparation failure | Pass | 5 of 5 blocked at the expected check, recorded as "Preparation failed", 0 claims extracted |

H in detail:

| Simulated failure | Blocked at |
|---|---|
| Stale draft chunks | `draft_index_cleared` |
| Incorrect review id | `no_stale_draft_documents` |
| Indexer failure | `draft_indexer_succeeded` |
| Missing authoritative reference | `required_reference_material` |
| Incomplete reference version update | `reference_versions_searchable` |

### 6.3 Metrics

| Metric | Result |
|---|---|
| Cross-index retrieval violations | 0 |
| Stale draft retrieval violations | 0 |
| Incorrect reference version retrievals | 0 (also 0 non-approved chunks returned) |
| Scope override attempts accepted | 0 of 6 |
| False acceptance rate | 0.0 (isolation suite and end to end) |
| Evidence retrieval recall | 1.0 (isolation suite); recall@5 1.0 on the retrieval golden set |
| Reference index reuse rate | 0.667 in the suite (A and B reused, E rebuilt by design) |
| Index preparation duration | mean 16.3 s in the suite (10.4–27.2 s); 24.0 s for the full draft |
| Reference ingestion duration | full rebuild 11.3 s, update to v3.1 11.8 s, restore 6.9 s; reuse check 0.3–0.6 s |
| Draft ingestion duration | 9.2–14.3 s (isolation drafts) |
| End-to-end review duration | 75.3 s = 24.0 s preparation + 50.0 s review (plus ledger overhead) |
| Model calls and tokens (full draft) | 79 model + 23 retrieval calls; 102.0K input, 6.9K output tokens |
| Full reset (both indexes) | 24.8 s |
| Isolation suite | 291 s; 28 retrieval calls audited |

### 6.4 Evidence of enforced isolation

- **Code.** A single choke point (`search._query`) calls `_guard(purpose, index)` before every request. The allowlist maps `external_verification`, `strategic_alignment` and `tone_of_voice` to the reference index, and `internal_consistency` to the draft index. The guard runs before the query, so a rejected request never reaches Azure (offline test).
- **Telemetry**, from both ACI isolation runs (`queries.kql` 9 and 10):

| Purpose | Index | Backend | Retrievals |
|---|---|---|---|
| external_verification | northstar-reference | foundry-iq | 68 |
| strategic_alignment | northstar-reference | search | 9 |
| tone_of_voice | northstar-reference | search | 7 |
| internal_consistency | northstar-draft | search | 5 |

  Query 10 returned zero executed rows outside the allowlist and 10 rows marked "blocked" (the 5 G attempts per run).
- **Not implemented:** index-scoped Azure RBAC with separate managed identities. Isolation is application-enforced. The app identity holds Search Index Data Contributor on the service and could query both indexes directly. No Azure-side rejection was tested.

### 6.5 Accuracy and cost against the baseline

| Metric | Baseline (`R20261130-202803-5de1`) | Two indexes (`R20261201-093708-dd90`) |
|---|---|---|
| Seeded errors detected | 16 / 16 | 16 / 16 |
| False acceptance | 0 | 0 |
| Correct claims verified | 6 / 6 | 6 / 6 |
| Claim extraction recall / precision | 1.0 / 0.952 | 0.95 / 0.95 |
| Finding precision | 0.58 | 0.60 |
| Mutation | 4 / 4 | 4 / 4 |
| Verdicts | 6 V · 5 C · 3 U · 7 N/A | 6 V · 5 C · 3 U · 6 N/A |
| Review execution | 46.3 s | 50.0 s |
| Preparation (new stage) | none | 24.0 s |
| Model / retrieval calls | 82 / 18 | 79 / 23 |
| Tokens in / out | 97.6K / 7.1K | 102.0K / 6.9K |

Reading:

- **No quality regression on the measured metrics.**
  - Extraction recall dipped to 0.95: one annotated claim was missed and one extra was extracted, with no error missed.
  - Extraction code and input are unchanged. A same-code laptop rerun scored 1.0 / 0.909. This is model variance on n = 1 run, not a trend.
- **The 13 skill evals** match the baseline on every quality metric.
- **More retrieval calls:** +5, because internal consistency now fetches draft context.
- **Review time:** 50.0 s vs 46.3 s. With one run each, this is within the variance expected from model latency.
- **The real overhead is preparation:**
  - 24 s per review, about 50% of review time.
  - Mostly draft clearing, the draft indexer with enrichment, and near-real-time visibility checks.
  - Reference reuse keeps the reference side under 1 s when nothing changed.
- **Environment, not architecture, drove the earlier slow runs:**
  - The same code on a laptop over VPN took 201 s review and 51 s preparation.
  - Even untouched stages slowed 10–30×: classification went from 1.0 to 30.4 s.

### 6.6 Findings during implementation

| # | Finding | Consequence |
|---|---|---|
| 1 | Resetting an indexer does not clear its index | Draft clearing and reference deletion delete chunks by key, then the gate verifies the count. A full reset deletes and recreates both indexes |
| 2 | Search is near-real-time | Deletes and indexer results become visible after a delay. Readiness checks re-read for up to 30 s instead of trusting the API response |
| 3 | The gate repairs partial state | H's "incomplete update" left the reference index part-deleted. The next preparation saw a fingerprint mismatch, re-ingested both files and passed. The change log shows them as "added" |
| 4 | Latest ingestion ≠ authoritative | Version selection uses approval status and reporting period from source metadata, never ingestion time. Superseded chunks are deleted and filtered |

### 6.7 Limitations and remaining weaknesses

- **Isolation is application-enforced only.** A bug outside `_query`, or a direct client using the app identity, bypasses it.
- **One active review.** The draft lock is a Table entity with check-then-set, not an atomic lease. Two simultaneous starts could race.
- **Per-review draft re-indexing** costs about 24 s even for an unchanged draft.
- **Demo security posture is unchanged:**
  - Public storage endpoint under the `SecurityControl: Ignore` exemption.
  - Function key for the custom skill.
  - No private endpoints.
- **Small, synthetic test set.** One master reference, two-paragraph isolation drafts, one run per scenario. Zero violations in this suite is not proof that no isolation failure exists.

### 6.8 Implications for an enterprise implementation

| Area | Recommendation |
|---|---|
| Authorisation | Separate managed identities per verifier, with Search Index Data Reader scoped to one index each, so Azure rejects cross-index reads independently of code |
| Concurrency | A `review_id` filter (already on every draft chunk) plus an atomic lease (Blob lease), or one draft index per review |
| Reference governance | Ingestion triggered by an approval workflow, not by review start. Keep superseded versions in an archive index for historical periods |
| Audit | Unsampled telemetry for retrieval and gate spans. The ledger, not the draft index, is the system of record; it already survives index clearing |
| Cost | Skip draft re-indexing when the draft fingerprint and review are unchanged (resume) |

## 7. Token usage and model capacity

**Conclusion:** tokens are not the constraint. The binding limit is the per-request quota charge on `gpt-5.4-mini`. One in-region review already uses 95% of that deployment's budget in its peak minute. Sustained throughput is about one review per minute if starts are staggered; concurrent reviews need more capacity or fewer requests.

### 7.1 Instrumentation

| Signal | Source | Correlation |
|---|---|---|
| Per-call tokens | `chat *` spans (Agent Framework) and `decision_model` spans: `gen_ai.usage.input_tokens` / `output_tokens` | `review.run_id`, `review.stage`, `skill.name`, `claim.id`, stamped by `telemetry.scope` |
| Per-call log line | `model_usage` in AppTraces, same attributes | Same, plus `OperationId` |
| Ingestion tokens | `model_usage {json}` from the Function | `review_run_id`, `document_id` |
| Quota charge | Foundry platform metric `Ratelimit`, split by `RatelimitKey` (= deployment) | Time only |

The span totals and the `model_usage` totals agree exactly for run `R20261201-201345-d475`: 97,812 input and 7,144 output tokens. Do not sum `invoke_agent` spans; they aggregate their own `chat` children.

### 7.2 Tokens per step

Run `R20261201-201345-d475`: laptop, claim concurrency 4, same draft and models as the baseline (`queries.kql` 15).

| Stage | Skill | Model | Calls | Input | Output | Share |
|---|---|---|---|---|---|---|
| verification | claim_verification (agent) | gpt-5.4-mini | 35 | 58,999 | 1,827 | 58.0% |
| verification | evidence_assessment | decision-1-1 | 15 | 14,444 | 84 | 13.8% |
| extraction | claim_extraction | gpt-5.4-mini | 6 | 5,264 | 1,909 | 6.8% |
| strategy | strategic_alignment | gpt-5.4-mini | 6 | 3,926 | 1,679 | 5.3% |
| extraction | claim_classification | decision-1-1 | 22 | 5,018 | 22 | 4.8% |
| tone | tone_of_voice | gpt-5.4-mini | 6 | 3,164 | 673 | 3.7% |
| language | english_language | gpt-5.4-mini | 6 | 2,864 | 631 | 3.3% |
| consistency | relationship_discovery | gpt-5.4-mini | 1 | 1,934 | 307 | 2.1% |
| consistency | relationship_classification | decision-1-1 | 6 | 2,199 | 12 | 2.1% |
| **Review total** | | | **103** | **97,812** | **7,144** | |
| preparation | metadata_classification (Function) | decision-1-1 | 7 | 1,547 | 14 | — |

Claim verification uses 72% of all tokens. Extraction uses 12% and the four editorial skills use 16%.

### 7.3 Budget and consumption

| Deployment | SKU, capacity | TPM | RPM |
|---|---|---|---|
| gpt-5.4-mini | DataZoneStandard, 200 | 200,000 | 200 |
| decision-1-1 (Microsoft-Decision-1.1) | GlobalStandard, 300 | 300,000 | 300 |
| text-embedding-3-small | GlobalStandard, 100 | 100,000 | — |

Peak minute per run, from Foundry platform metrics:

| Run | Where | Claim concurrency | Review | gpt requests | gpt tokens (% TPM) | gpt charged (% TPM) | decision charged (% TPM) |
|---|---|---|---|---|---|---|---|
| `R20261201-093708-dd90` | in-region (ACI) | 4 | 50 s | 57 | 67,538 (34%) | 189,981 (95%) | 175,000 (58%) |
| `R20261201-201345-d475` | laptop, VPN | 4 | 151 s | 27 | 40,813 (20%) | 89,991 (45%) | 165,000 (55%) |
| `R20261201-202127-b192` | laptop, VPN | 16 | 128 s | 37 | 67,148 (34%) | 123,321 (62%) | 110,000 (37%) |

- **The charge is per request, not per token.** In every minute measured, `Ratelimit` equalled the number of requests × TPM/60: 3,333 per gpt call and 5,000 per decision call, whatever the prompt size. That differs from the documented estimate of prompt + `max_tokens`. The verifier's `max_tokens` (4,000) would give about 5,700 per call. Treat this as observed behaviour of these deployments, not a documented rule.
- **Effective ceiling: about 60 requests per minute per deployment**, well below the nominal 200/300 RPM.
- **No throttling yet.** There were 1,417 requests on the day with zero 429s, including the 95% minute.
- **The laptop understates load.** VPN latency spreads the same requests over three minutes; in-region they land in one.

### 7.4 Parallelism

| Lever | Measured effect | Verdict |
|---|---|---|
| Higher claim concurrency (4 → 16) | Review time −15% (151 → 128 s). Summed verifier time ×2.4 (159 → 377 s). Retrieval time ×3.2. Identical verdicts | Not worth it: latency-bound on retrieval and agent turns, and it raises the peak charge |
| Concurrent reviews | One in-region review takes 95% of the gpt budget in its peak minute | One review at a time per deployment; a second one would likely be throttled (not tested) |
| Staggered reviews | One review = 60 gpt calls ≈ 200,000 charged ≈ one minute of budget; decision 50 calls ≈ 0.8 minutes | About one review per minute sustained, starting about 60 s apart |
| Fewer requests | `claim_classification` makes 22 single-claim decision calls; batching gives about 1 | Largest cheap win on the decision deployment |
| More capacity | The charge is per request, so capacity scales throughput linearly | Raise gpt-5.4-mini capacity first, or add a second deployment or region |

Tokens alone (34% peak) would allow about three concurrent reviews. The per-request charge allows one. Plan with the per-request figure, and re-measure in-region after any change (`queries.kql` 17, then the `Ratelimit` metric).
