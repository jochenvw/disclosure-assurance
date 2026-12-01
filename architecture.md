# Architecture

**Thesis.** A disclosure review is split into small, bounded, separately evaluated tasks. Code owns the plan, the ledger and the arithmetic. Models own semantic judgement only. Every task's context, execution, quality and failure mode can therefore be controlled and measured on its own.

## 1. Components

| Layer | Azure resource | Role |
|---|---|---|
| Orchestration | Python CLI (`assurance`), run locally or in any Azure compute | Deterministic workflow, queue worker, completion gate, report |
| Ledger | Storage: tables `runs` (incl. preparation record and draft-index lock), `claims`, `findings`; queues `claim-verification` (+ `-poison`) | Durable task state, retries, evidence of completeness |
| Sources | Storage: blob containers `reference` (approved material) and `drafts` (documents under review) | Subject of verification and source of truth never share a container |
| Ingestion | Per index: AI Search data source, skillset and indexer; Function `func-*` (Custom Web API skill), shared | Chunking, Decision-based metadata enrichment, embeddings |
| Retrieval | One AI Search service, two indexes: `northstar-reference`, `northstar-draft`. Foundry IQ knowledge base `northstar-reference-kb` over the reference index only | Fixed-scope retrieval tools per verification purpose |
| Models | Foundry `aif-*`: `gpt-5.4-mini`, `text-embedding-3-small`, `decision-1-1` (Microsoft-Decision-1.1) | Generation, embeddings, constrained decisions |
| Observability | Application Insights + Log Analytics (linked to the Foundry project) | OpenTelemetry traces, model usage, eval results |

There are no web frontends, databases, Service Bus, Kubernetes or Durable Functions: a ten-stage linear workflow plus a queue needs nothing more.

## 2. Two search spaces: subject of verification vs source of truth

**Before.** One index held the draft and the reference. A mandatory authority filter kept the draft's own figures out of the evidence. One missing filter, a filter bug or an over-broad knowledge source and the draft verifies itself (circular verification).

**After.** Two explicitly separated search spaces, fixed retrieval tools, independent lifecycles and a deterministic readiness gate. The failure mode is removed by construction: the external verifier's only tool reads an index that contains no draft material. The authority filter stays, as a second line.

This is an **assurance integrity** change, not a retrieval performance optimisation. Retrieval quality on the reference is unchanged; what changes is that "the draft cannot be its own evidence" now holds structurally, is testable, and is visible in telemetry.

```mermaid
flowchart LR
    subgraph REF["Source of truth (persistent)"]
        RB[("Blob: reference/")] --> RI["reference indexer<br/>+ skillset (Decision metadata,<br/>embeddings)"] --> RX[("Index<br/>northstar-reference")]
        RX --- KB["Foundry IQ KB<br/>northstar-reference-kb"]
    end
    subgraph DRF["Subject of verification (per review)"]
        DB[("Blob: drafts/")] --> DI["draft indexer<br/>+ skillset"] --> DX[("Index<br/>northstar-draft<br/>review_run_id, version")]
    end
    subgraph WF["Deterministic orchestration (Python)"]
        P["0 Preparation gate<br/>change detection · clear draft ·<br/>readiness checks"] --> X["Claim extraction<br/>+ classification"] --> T[("Table Storage<br/>runs · claims · findings")]
        T --> EV["External claim verification<br/>(agent per claim)"]
        T --> IC["Internal consistency"]
        T --> SA["Strategic alignment / tone"]
        T --> EN["English language<br/>(no retrieval)"]
    end
    P -. ingest if changed .-> RI
    P -. clear + ingest .-> DI
    EV -- "retrieve_reference only" --> KB
    SA -- "reference_guidelines only" --> RX
    IC -- "retrieve_draft only<br/>(this run + version)" --> DX
    WF -. "OpenTelemetry: search_request<br/>index, purpose, ids, versions" .-> AI["App Insights /<br/>Log Analytics"]
```

### 2.1 Retrieval isolation (enforced in code)

| Purpose | Tool (only entry point) | Index | Filters (fixed in code) |
|---|---|---|---|
| External claim verification | `retrieve_reference` (agent tool `search_reference(query, reporting_period)`) | reference | authoritative, approved, period; evidence re-checked against the run's pinned reference versions |
| Strategic alignment, tone | `reference_guidelines(category)` | reference | as above + `content_category` |
| Internal consistency | `retrieve_draft(query, run_id, version)` | draft | `review_run_id` and `document_version`; re-checked on every result |
| English language | none | none | none |

- No tool takes an index argument. The model cannot name, select or override an index.
- Every query goes through one choke point (`search._query`) that checks `purpose → index` against an allowlist and raises `ScopeViolation` otherwise. Prompts are not part of the boundary.
- The Foundry IQ knowledge source targets the reference index only, with the authority base filter.
- **Infrastructure-level isolation is not implemented.** The runner uses one identity with Search data-reader access to both indexes; there is no index-scoped RBAC and no separate managed identities. Isolation is application-enforced.

### 2.2 Ingestion (intelligence at ingestion time)

```text
reference/ ─► northstar-reference-blobs ─► northstar-reference-enrichment ─► northstar-reference-indexer ─► northstar-reference
drafts/    ─► northstar-draft-blobs     ─► northstar-draft-enrichment     ─► northstar-draft-indexer     ─► northstar-draft
            each skillset: Web API skill (Function, Decision: category, entity) + embedding skill; index projections per section
```

- Data source, skillset and indexer are created per index; an indexer can only write to its own index. The two skillsets have the same definition and call the same Function and embedding deployment.
- **Trusted metadata** comes from blob metadata set by the uploader: document id, type, `authority`, `approval_status`, version, reporting period, content `fingerprint`, and for drafts `review_run_id`. Models never produce it.
- **Model-derived metadata** (`content_category`, `business_entity`, `category_confidence`) comes from Decision constrained choices.

### 2.3 Index lifecycles

| | Reference index | Draft index |
|---|---|---|
| Lifetime | Persistent | One review; kept after completion for inspection, cleared before the next |
| Trigger | Change in approved reference set | Every review |
| Change detection | SHA-256 fingerprint of parsed content + trusted metadata, per blob, vs fingerprints in the index | None: always cleared |
| Update | Delete chunks of modified/removed sources by key, delete removed blobs, upload added/modified, run indexer (no reset) | Delete all chunks by key and all blobs, upload, reset + run indexer |
| Versions | One approved version per document; superseded versions may stay indexed but are filtered out and rejected in code; each run pins `document_id → version` | `review_run_id` and draft version on every chunk |
| Concurrency | n/a | One active review: lock row in `runs` |

An indexer reset does not delete documents from its target index; stale chunks are removed explicitly by key. **Full reset** (`assurance reset --yes`) deletes indexes, indexers, skillsets, data sources and the knowledge base, then rebuilds and re-ingests the reference. It is never the default.

Review findings, verdicts, evidence ids and versions, and the preparation record live in Table Storage and reports, so clearing the draft index loses no assurance history.

### 2.4 Preparation gate

Stage 0 of every review. Ordered mandatory checks; the first failure stops the review with status `Preparation failed`, the record saved on the run and a span emitted. No agent participates.

| Check | Fails when |
|---|---|
| `required_reference_material` | an approved required reference document is absent |
| `one_approved_version_per_document` | two approved versions of one document |
| `reference_indexer_succeeded` | indexer error or failed items (only when something changed) |
| `reference_versions_searchable` | indexed fingerprints differ from the approved set (incomplete update) |
| `reference_metadata_enriched` | an approved chunk lacks a Decision `content_category`, or no `strategy` / `writing_guidelines` chunk exists |
| `no_other_active_review` | another review holds the draft lock |
| `draft_index_cleared` | chunks or blobs remain after clearing |
| `draft_indexer_succeeded` | draft indexer error or failed items |
| `no_stale_draft_documents` | any draft chunk carries another `review_run_id` |
| `draft_version_confirmed`, `draft_sections_indexed` | wrong version, or sections missing |
| `retrieval_scopes_configured` | indexer targets, data source containers or knowledge source point at the wrong index |

## 3. Review workflow (deterministic orchestration)

| # | Stage | Mechanism | Output |
|---|---|---|---|
| 0 | Prepare | Preparation gate (§2.4): reference reuse or incremental update, draft cleared and ingested, readiness checks | Preparation record, pinned reference versions |
| 1 | Parse | `python-docx` → sections, paragraphs, table cells with stable locations (`S2.P3`, `S2.T1.R2.C1`) | ParsedDocument |
| 2 | Extract | LLM per section (isolated context), structured output | Atomic claims |
| 3 | Classify | Decision choice → category; code maps category → verification method | Claim records in `claims` table |
| 4 | Reconcile numbers | Regex enumerates every number; unexplained numbers are reported | Extraction completeness |
| 5 | Dispatch | One queue message per externally verifiable claim, carrying the W3C trace context | Pending tasks |
| 6 | Verify | Queue worker: one fresh agent per claim (§4), idempotent, poison after `MAX_ATTEMPTS` | Verdicts in `claims` |
| 7 | Gate | Every dispatched claim must be terminal; stragglers re-dispatched once, then `Failed` | Accounted-for task set |
| 8 | Consistency | Code groups claims → LLM proposes cross-group pairs → Decision classifies relation → code checks constraints (equal values, percentage sums ≤ 100); draft context attached from the draft index. No reference material | Internal inconsistencies |
| 9 | Editorial | Strategy, tone, language: one LLM call per section and skill; strategy and tone guidance retrieved from the reference index; code rejects locations outside the section and language "fixes" that change numbers | Findings |
| 10 | Complete + report | Code reconciles claims, stages and findings → `Review execution complete` or `incomplete`; Markdown + JSON | `reports/<run>.md/.json` |

No model tracks progress. Failed stages are recorded, never hidden. `review --resume RUN_ID` re-drains outstanding tasks.

## 4. Claim verification agent (bounded autonomy)

```text
claim ─► Agent Framework agent (fresh, per claim)
           tools: search_reference(query, period) ─► retrieve_reference: reference index only ─► Decision: relevance, sufficiency, next action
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
| Isolation and lifecycle | Scenarios A–H: circular verification, missing evidence, internal vs external, stale drafts, reference freshness, reuse, scope enforcement, preparation failures | `assurance eval isolation` |
| Offline | 36 pytest tests for parsing, numbers, state machine, verdict rule, gates, constraints, scope guard, admissibility | `uv run pytest` |

Golden annotations never enter a model context. Results go to `reports/evals/*.json` and an `evaluation` span.

## 6. Observability

- One root span per run (`document_review_run`) with child spans per stage, plus `claim_verification` per claim (linked across the queue via propagated trace context), `retrieval_iteration`, `search_request` (purpose, index, backend, filter, returned document ids and versions, duration; no content), `retrieval_scope_enforcement`, `decision_model`, `numerical_calculation`, `final_verdict` and the Agent Framework `gen_ai.*` spans.
- Attributes carry run id, claim id, skill name and version, model, tokens, decisions and verdict. Prompt and response content is off by default (`ENABLE_SENSITIVE_TELEMETRY`).
- The preview azure-ai-projects instrumentor is on (`AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING`). It traces Foundry Agent Service calls, which this app does not make, so it adds no spans and no tokens; model spans come from Agent Framework instrumentation.
- Correlation scope (`telemetry.scope`, a context variable): a span processor and a log filter stamp `review.run_id`, `review.stage`, `skill.name` and `claim.id` on every span and log record, including Agent Framework `chat` spans the application does not create. Explicit attributes win.
- Token accounting: every model call emits a `model_usage` log record (model, input and output tokens, duration). The ingestion Function logs the same for metadata classification, keyed by `review_run_id` and `document_id`. Sampling is off on both sides, so totals are exact.
- Preparation spans: `index_preparation`, `reference_version_discovery`, `reference_change_detection`, `reference_index_reuse` / `reference_index_rebuild`, `draft_index_clearing`, `draft_ingestion`, `index_readiness_validation`, `retrieval_scope_configuration`.
- `queries.kql` covers stage duration, claim latency, iterations, unresolved and failed claims, model consumption by skill, decision distribution, errors and retries, evaluation results, index access per purpose, cross-index retrieval, reference versions used, reference reuse rate, preparation vs review time, tokens per run and per step, correlated logs per run, and peak-minute consumption against each deployment's quota.

## 7. Security in this demo

- Entra ID everywhere: storage shared keys disabled, Foundry local auth disabled, Search RBAC. Code uses `DefaultAzureCredential`; the indexer and Function use managed identities.
- Least-privilege data-plane roles for the deployer, the Search identity and the Function identity.
- Storage has public network access, exempted from tenant policy by the tag `SecurityControl: Ignore`. Shared keys are disabled, so every call needs Entra ID + RBAC.
- **Exception:** Search calls the Web API skill with a Function key, which is read at setup and never stored in the repo.
- **Retrieval isolation is application-enforced only** (§2.1). One identity can read both indexes.
- **The draft lock is not atomic** (read-then-write on a table row). Adequate for one operator; not for concurrent reviews.

## 8. Changes for a high-classification enterprise environment

| Concern | Change |
|---|---|
| Network isolation | Private endpoints for Storage, Search, Foundry, Function, Key Vault; VNet-integrated Function and runner; Search shared private links for indexer outbound; public access disabled everywhere |
| Identity | Function invoked with Entra auth instead of a key; separate identities per component; PIM for operators |
| Retrieval isolation | Separate managed identities for external verification and internal consistency, each with Search Index Data Reader scoped to one index; the boundary then holds even if code is wrong |
| Concurrent reviews | Per-review draft partitions (already keyed by `review_run_id`) with an atomic lease (blob lease or ETag-conditional table write) |
| Permission propagation | Document-level ACLs carried into the index (Search permission filtering / Foundry IQ ACL trimming), so retrieval honours source permissions |
| Source lifecycle | Reference approval workflow as the trigger for ingestion (today: fingerprint diff at review start); signed provenance for approved versions |
| Retention | Retention and immutability policies for reports, ledger and traces; Log Analytics retention aligned to records policy |
| Content | Sensitive telemetry stays off; customer-managed keys; data residency (Data Zone deployments already keep processing in the EU) |
| Operations | Run the worker as a queue-triggered Function or Container Apps job; alerting on poison queue and incomplete runs |

This demo makes no claim of production security readiness.
