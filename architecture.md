# Architecture

**Thesis.** A disclosure review is split into small, bounded, separately evaluated tasks. Code owns the plan, the ledger and the arithmetic. Models own semantic judgement only. Every task's context, execution, quality and failure mode can therefore be controlled and measured on its own.

## 1. Components

| Layer | Azure resource | Role |
|---|---|---|
| Orchestration | Python CLI (`assurance`), run locally or in any Azure compute | Deterministic workflow, queue worker, completion gate, report |
| Ledger | Storage: tables `runs`, `claims`, `findings`; queues `claim-verification` (+ `-poison`); blob container `documents` | Durable task state, retries, evidence of completeness |
| Ingestion | AI Search indexer + skillset; Function `func-*` (Custom Web API skill) | Chunking, Decision-based metadata enrichment, embeddings |
| Retrieval | AI Search index `northstar-documents`; Foundry IQ knowledge base `northstar-reference-kb` | Filtered evidence for verification agents |
| Models | Foundry `aif-*`: `gpt-5.4-mini`, `text-embedding-3-small`, `decision-1-1` (Microsoft-Decision-1.1) | Generation, embeddings, constrained decisions |
| Observability | Application Insights + Log Analytics (linked to the Foundry project) | OpenTelemetry traces, model usage, eval results |

There are no web frontends, databases, Service Bus, Kubernetes or Durable Functions: a ten-stage linear workflow plus a queue needs nothing more.

## 2. Ingestion (intelligence at ingestion time)

```text
documents/ (blob + trusted metadata) ─► indexer ─► skillset ─┬─ Web API skill (Function) ─► Decision: category, entity per section
                                                              └─ embedding skill (text-embedding-3-small)
                                     ─► index projections: one search document per section chunk, parent metadata copied
```

- **Trusted metadata** comes from blob metadata set by the uploader (document id, type, `authority`, `approval_status`, version, reporting period, effective date). Models never produce it.
- **Model-derived metadata** (`content_category`, `business_entity`, `category_confidence`) comes from Decision constrained choices, which are cheap, deterministic in shape and evaluable.
- Both documents share one index. Retrieval always applies the hardcoded filter `authority eq 'authoritative' and approval_status eq 'approved'`. Agents cannot remove it, and results are re-checked in code (defence in depth). Without the filter, the draft's own wrong figures would be returned as "evidence" (`inspect-index` shows both documents side by side). `compare-retrieval` runs one query through both backends (Foundry IQ, direct hybrid search).

## 3. Review workflow (deterministic orchestration)

| # | Stage | Mechanism | Output |
|---|---|---|---|
| 1 | Parse | `python-docx` → sections, paragraphs, table cells with stable locations (`S2.P3`, `S2.T1.R2.C1`) | ParsedDocument |
| 2 | Extract | LLM per section (isolated context), structured output | Atomic claims |
| 3 | Classify | Decision choice → category; code maps category → verification method | Claim records in `claims` table |
| 4 | Reconcile numbers | Regex enumerates every number; unexplained numbers are reported | Extraction completeness |
| 5 | Dispatch | One queue message per externally verifiable claim, carrying the W3C trace context | Pending tasks |
| 6 | Verify | Queue worker: one fresh agent per claim (§4), idempotent, poison after `MAX_ATTEMPTS` | Verdicts in `claims` |
| 7 | Gate | Every dispatched claim must be terminal; stragglers re-dispatched once, then `Failed` | Accounted-for task set |
| 8 | Consistency | Code groups claims → LLM proposes cross-group pairs → Decision classifies relation → code checks constraints (equal values, percentage sums ≤ 100) | Internal inconsistencies |
| 9 | Editorial | Strategy, tone, language: one LLM call per section and skill; code rejects locations outside the section and language "fixes" that change numbers | Findings |
| 10 | Complete + report | Code reconciles claims, stages and findings → `Review execution complete` or `incomplete`; Markdown + JSON | `reports/<run>.md/.json` |

No model tracks progress. Failed stages are recorded, never hidden. `review --resume RUN_ID` re-drains outstanding tasks.

## 4. Claim verification agent (bounded autonomy)

```text
claim ─► Agent Framework agent (fresh, per claim)
           tools: search_reference ─► retrieve (filter enforced) ─► Decision: relevance, sufficiency, next action
                  get_passage, calculate, compare
         ─► AgentResult (evidence ids, authoritative value or calculation, explanation)
code   ─► evidence ids ⊆ retrieved pool? numbers literally in evidence? arithmetic recomputed? ─► verdict
```

- **Bounds**: `MAX_RETRIEVAL_ITERATIONS=3`, `MAX_CLAIM_SECONDS=180`, a maximum function-call count, and `MAX_ATTEMPTS=3` per queue message.
- **Loop control**: Decision picks `retrieve_more | sufficient_verify | sufficient_contradict | conflicting | exhausted`. Code enforces the state machine: no searching after a terminal state, and `exhausted` only after at least one reformulated query.
- **Verdict rule**: *Verified* or *Contradicted* only when Decision's sufficiency, the agent's cited evidence and code's numeric comparison agree. Everything else is *Unresolved*: exhaustion, disagreement or uncited numbers. Plausibility is never verification.

## 5. Evaluation

| Level | What | Where |
|---|---|---|
| Skill | 13 golden datasets (`evals/golden/*.jsonl`) with deterministic metric code, incl. correct passages for false-positive rates | `assurance eval <skill>` |
| End to end | Full review scored against `draft_annotations.json` | `assurance eval end-to-end` |
| Robustness | Mutation testing: inject known errors into the draft and measure detection | `assurance eval mutation` |
| Offline | 26 pytest tests for parsing, numbers, state machine, verdict rule, gate, constraints | `uv run pytest` |

Golden annotations never enter a model context. Results go to `reports/evals/*.json` and an `evaluation` span.

## 6. Observability

- One root span per run (`document_review_run`) with child spans per stage, plus `claim_verification` per claim (linked across the queue via propagated trace context), `retrieval_iteration`, `search_request`, `decision_model`, `numerical_calculation`, `final_verdict` and the Agent Framework `gen_ai.*` spans.
- Attributes carry run id, claim id, skill name and version, model, tokens, decisions and verdict. Prompt and response content is off by default (`ENABLE_SENSITIVE_TELEMETRY`).
- `queries.kql` covers stage duration, claim latency, iterations, unresolved and failed claims, model consumption by skill, decision distribution, errors and retries, and evaluation results.

## 7. Security in this demo

- Entra ID everywhere: storage shared keys disabled, Foundry local auth disabled, Search RBAC. Code uses `DefaultAzureCredential`; the indexer and Function use managed identities.
- Least-privilege data-plane roles for the deployer, the Search identity and the Function identity.
- Storage sits in a Network Security Perimeter (enforced) that admits the deployer IP and the subscription's managed identities, because policy forbids public network access.
- **Exception:** Search calls the Web API skill with a Function key, which is read at setup and never stored in the repo.

## 8. Changes for a high-classification enterprise environment

| Concern | Change |
|---|---|
| Network isolation | Private endpoints for Storage, Search, Foundry, Function, Key Vault; VNet-integrated Function and runner; Search shared private links for indexer outbound; public access disabled everywhere |
| Identity | Function invoked with Entra auth instead of a key; separate identities per component; PIM for operators |
| Permission propagation | Document-level ACLs carried into the index (Search permission filtering / Foundry IQ ACL trimming), so retrieval honours source permissions |
| Source lifecycle | Supersession and withdrawal of reference versions; re-index on change; deletion detection on the data source |
| Retention | Retention and immutability policies for reports, ledger and traces; Log Analytics retention aligned to records policy |
| Content | Sensitive telemetry stays off; customer-managed keys; data residency (Data Zone deployments already keep processing in the EU) |
| Operations | Run the worker as a queue-triggered Function or Container Apps job; alerting on poison queue and incomplete runs |

This demo makes no claim of production security readiness.
