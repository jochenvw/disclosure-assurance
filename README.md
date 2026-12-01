# Disclosure assurance engine (demonstration)

```text
    ____  _           __                              ___
   / __ \(_)_________/ /___  _______  __________     /   |  ____________  ___________ _____  ________
  / / / / / ___/ ___/ / __ \/ ___/ / / / ___/ _ \   / /| | / ___/ ___/ / / / ___/ __ `/ __ \/ ___/ _ \
 / /_/ / (__  ) /__/ / /_/ (__  ) /_/ / /  /  __/  / ___ |(__  |__  ) /_/ / /  / /_/ / / / / /__/  __/
/_____/_/____/\___/_/\____/____/\__,_/_/   \___/  /_/  |_/____/____/\__,_/_/   \__,_/_/ /_/\___/\___/

draft.docx ─────┐
                ├─► claims ─► [ agent ⇄ Foundry IQ ⇄ Decision ] ─► verdicts ─┐
reference.docx ─┘     │                                                      ├─► gate ─► report.md/json
                      └─► consistency · strategy · tone · language ──────────┘
```

A minimal Azure-native engine that reviews a draft financial disclosure against an approved master reference. It extracts claims, verifies each one with an isolated, bounded agent, checks internal consistency, strategy, tone and English, and proves that every mandatory task ran.

**Central message.** The point is not that a powerful model can review a document. Decomposing the review gives a system whose context, execution, quality and failure modes can each be controlled and measured.

- How it works: [architecture.md](architecture.md)
- What was chosen and why, GA/preview status and limitations: [technology-decisions.md](technology-decisions.md)
- KQL for traces and metrics: [queries.kql](queries.kql). Run it in the **Log Analytics workspace** (`log-<token>` → Logs), not in Application Insights → Logs. Application Insights uses the classic schema (`dependencies`, `customDimensions`), where `AppDependencies` does not exist.

All data is synthetic (fictional Northstar Energy). This is a demo, not production-ready, and it makes no security-readiness claim.

## 1. Prerequisites

| Need | Check |
|---|---|
| Azure subscription with Owner (or Contributor + User Access Administrator) | `az account show` |
| Quota in the region (default `swedencentral`) for `gpt-5.4-mini` DataZoneStandard, `text-embedding-3-small` and Microsoft-Decision-1.1 GlobalStandard | Foundry portal → Quotas |
| `az`, `azd`, `uv` (Python 3.14 is installed by uv) | `az version`, `azd version`, `uv --version` |
| Data-plane network path to Storage (see §2 note) | `uv run assurance check` |

## 2. Provision and deploy

```pwsh
az login; azd auth login
azd env new disclosure-assurance
azd up                       # infra (Bicep) + metadata-enrichment Function
uv sync
uv run assurance check       # tools, login, env values, Table, Search, Decision
```

**Network note.** Storage allows public network access. Requests still need Entra ID and RBAC because shared keys are disabled. The account carries the tag `SecurityControl: Ignore`, which exempts this demo from the tenant policy that would otherwise force public access off.

## 3. Commands

| Purpose | Command |
|---|---|
| Check prerequisites | `uv run assurance check` |
| Provision infrastructure / deploy components | `azd provision` / `azd deploy` (`azd up` does both) |
| Generate the synthetic documents | `uv run assurance generate-docs` |
| Define both pipelines; ingest the reference only if it changed | `uv run assurance ingest` |
| Full reset: delete and rebuild both indexes (never the default) | `uv run assurance reset --yes` |
| Inspect enriched search documents | `uv run assurance inspect-index --scope reference\|draft\|both` |
| Compare retrieval backends | `uv run assurance compare-retrieval "operating profit FY2026"` |
| Start a review (preparation gate, then review) | `uv run assurance review [--draft PATH]` (resume with `--resume RUN_ID`) |
| Inspect runs and claim status | `uv run assurance runs`, `uv run assurance claims RUN_ID` |
| Run one skill on a golden case | `uv run assurance skill claim_verification --case CL02` |
| Evaluate one skill | `uv run assurance eval claim_extraction` |
| Retrieval isolation and index lifecycle scenarios A–H | `uv run assurance eval isolation` |
| Run all evaluations (13 skills, end to end, mutation, isolation) | `uv run assurance eval all` |
| Complete demonstration | `uv run assurance demo` (generate, ingest, inspect, review) |
| Offline tests (no Azure) | `uv run pytest` |
| Clean up | `azd down --purge` |

Skill names: `metadata_classification`, `claim_extraction`, `claim_classification`, `evidence_retrieval`, `evidence_relevance`, `evidence_sufficiency`, `loop_decision`, `claim_verification`, `relationship_discovery`, `internal_consistency`, `strategic_alignment`, `tone_of_voice`, `english_language`.

Settings (environment or `.azure/<env>/.env`): `REFERENCE_SEARCH_INDEX` (`northstar-reference`), `DRAFT_SEARCH_INDEX` (`northstar-draft`), `RETRIEVAL_BACKEND` (`foundry-iq` | `search`), `MAX_RETRIEVAL_ITERATIONS` (3), `MAX_CLAIM_SECONDS` (180), `MAX_ATTEMPTS` (3), `ENABLE_SENSITIVE_TELEMETRY` (false), `AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING` (true; preview azure-ai-projects instrumentor, adds no spans for this app but silences its warning).

Console: `review`, `demo` and `eval` open with a banner. Each progress line is `HH:MM:SS [STAGE] message`, coloured by stage and outcome (verified green, contradicted or failed red, unresolved yellow). Colour is on only in a terminal; `NO_COLOR=1` turns it off and `FORCE_COLOR=1` forces it on. The same lines reach Log Analytics as plain `AppTraces`.

## 4. Ten-minute demonstration

| Min | Step | Do | Point to make |
|---|---|---|---|
| 0:00 | 1. Reference | Open `data/reference/northstar-master-reference-fy2026.docx` | The approved v3.0 source of truth: figures, workforce, strategy, writing rules |
| 0:45 | 2. Draft | Open `data/drafts/northstar-annual-disclosure-fy2026-draft.docx` | It reads well, but contains 16 deliberate errors (`evals/golden/draft_annotations.json`) |
| 1:30 | 3. Ingestion | `uv run assurance ingest` (twice: second run reuses the index), then `inspect-index`; Portal → Search → two indexes, two indexers | Source of truth and subject of verification live in separate indexes. Decision assigns category and entity once, at ingestion. Unchanged reference material is not re-ingested |
| 2:30 | 4. Preparation gate | `uv run assurance review`: `[PREPARE]` lines; `inspect-index --scope draft` | No review starts until code has proven both indexes ready: reference versions pinned, draft index holds this run only |
| 3:00 | 5. Claims | Portal → Storage → Tables → `claims` | Atomic, classified claims with stable locations, persisted before any verification |
| 3:30 | 6. Queue | Console `[QUEUE]` line; Storage → Queues → `claim-verification` | One task per verifiable claim. Code decides what runs |
| 4:00 | 7. Verification | `[VERIFY]` lines | A fresh agent per claim. Its only search tool reads the reference index; it has no way to name another. Bounded by iterations, time and attempts |
| 5:00 | 8. Decision loop | `RETRIEVING MORE EVIDENCE` lines; `claims RUN_ID`; `retrieval_trail` in the JSON report | Decision chooses retrieve more / sufficient / exhausted. Exhaustion means *Unresolved*, never *Verified* |
| 6:00 | 9. Consistency | `[CONSISTENCY]` | Reads the draft index only, never the reference: 30% women + 80% men > 100%, 10.000 vs 12.000 employees, checked in code |
| 6:45 | 10. Strategy and language | `[STRATEGY]`, `[TONE]`, `[LANGUAGE]` | Each section reviewed in its own context. Number-changing "corrections" are rejected |
| 7:30 | 11. Report | `reports/<run>.md` (and `.json`) | Every finding has an id, a location and evidence with document version. The preparation record and pinned reference versions are in the report. The gate says "Review execution complete" only if every task is accounted for |
| 8:30 | 12. Trace | App Insights → Transaction search → `document_review_run`; Log Analytics workspace → Logs → `queries.kql` 9–13 | One trace from preparation to report. Every `search_request` records purpose, index, ids and versions: query 10 shows zero cross-index retrievals |
| 9:15 | 13. Evaluations | `reports/evals/isolation.json`, `reports/evals/*.json` | Isolation and lifecycle are tested, not assumed; each skill is measured separately |

## 5. Measured results

Results come from real runs on Azure (Sweden Central). Each run writes its result to `reports/evals/<name>.json`; the latest results also appear in every review report.

Two runs, both in-region with a managed identity and the Foundry IQ backend: the single-index baseline `R20261130-202803-5de1` and the two-index run `R20261201-093708-dd90` (reports in `reports/`). Interpretation and lessons: `findings.md` (§6 for the two-index change).

**End to end** (`eval end-to-end`, scored against `draft_annotations.json`)

| Metric | Baseline (one index) | Two indexes |
|---|---|---|
| Deliberate errors detected | 16 / 16 | 16 / 16 |
| False acceptance (incorrect claim marked Verified) | 0.0 | 0.0 |
| Correct claims verified | 6 / 6 | 6 / 6 |
| Claim extraction recall / precision | 1.0 / 0.952 | 0.95 / 0.95 |
| Verdicts (Verified · Contradicted · Unresolved · N/A) | 6 · 5 · 3 · 7 | 6 · 5 · 3 · 6 |
| Execution | complete, coverage 1.0 | complete, coverage 1.0 |
| Preparation gate | none | 24.0 s, reference reused |
| Review duration | 46 s | 50 s |
| Model / retrieval calls | 82 / 18 | 79 / 23 |
| Tokens in / out | 97.6K / 7.1K | 102.0K / 6.9K |
| Finding precision | 0.58 | 0.60 |

The 3 Unresolved are operational claims absent from the reference, which is the correct outcome. Unmatched findings are mostly defensible, e.g. the European decimal comma in "€4,2" and mild tone flags.

**Robustness** (`eval mutation`): 4/4 injected mutations detected (value, reporting period, percentage, strategic statement), in both runs.

**Retrieval isolation and index lifecycle** (`eval isolation`, scenarios A–H)

| Metric | Result |
|---|---|
| Scenarios passed | 8 / 8 (circular verification, missing evidence, internal vs external, stale draft, reference freshness, reference reuse, scope enforcement, preparation failure) |
| Cross-index · stale draft · wrong reference version violations | 0 · 0 · 0 |
| Scope override attempts accepted | 0 of 6 |
| False acceptance · evidence retrieval recall | 0.0 · 1.0 |
| Reference index reuse rate | 0.667 (rebuilt only when the reference changed) |
| Preparation · reference ingestion · draft ingestion | mean 16.3 s · 6.9–11.8 s (reuse check < 1 s) · 9.2–14.3 s |
| Preparation failures blocked before extraction | 5 / 5 |

**Skills**: one `SKILL.md` per skill, named after its evaluation (`eval <skill>`, golden datasets in `evals/golden/`). LLM skills hold the prompt; Decision skills hold the questions and label definitions; `evidence-retrieval` documents a code-only contract. Code loads them; nothing is inline. Metric priorities, limits and improvements: [evaluation.md](evaluation.md).

| Skill | File (`src/assurance/skills/`) | Model | Cases | Result |
|---|---|---|---|---|
| metadata_classification | `function/skills/metadata-classification/` | Decision | 10 | category accuracy 0.90; entity accuracy 0.625 (weakest skill) |
| claim_extraction | `claim-extraction/` | LLM | 6 | recall 1.0, precision 1.0 (21/21; five-claim passage 5/5) |
| claim_classification | `claim-classification/` | Decision | 12 | accuracy 1.0, consistency across repeats 1.0 |
| evidence_retrieval | `evidence-retrieval/` | code | 9 | recall@5 1.0, MRR 1.0, non-authoritative results 0 (both backends) |
| evidence_relevance | `evidence-relevance/` | Decision | 7 | precision 1.0, recall 1.0 |
| evidence_sufficiency | `evidence-sufficiency/` | Decision | 8 | accuracy 1.0, false sufficiency 0.0 |
| loop_decision | `loop-decision/` | Decision | 8 | accuracy 1.0, premature termination 0.0 |
| claim_verification | `claim-verification/` | LLM agent | 12 | accuracy 1.0, error detection 1.0, false acceptance 0.0, 1.3–1.4 iterations and 5 s per claim in-region |
| relationship_discovery | `relationship-discovery/` | LLM | 3 | recall 1.0 (5 expected pairs, 6 candidates) |
| internal_consistency | `internal-consistency/` | Decision + code | 9 | recall 1.0, false positive rate 0.0 |
| strategic_alignment | `strategic-alignment/` | LLM | 7 | agreement 1.0; flagging precision 1.0, recall 1.0 |
| tone_of_voice | `tone-of-voice/` | LLM | 6 | precision 1.0, recall 1.0 |
| english_language | `english-language/` | LLM | 7 | precision 0.83, recall 1.0, meaning preservation 1.0 |

The datasets are small (3–12 cases per skill). Results show the mechanism works; they are not a statistical claim. Model outputs vary between runs.

**Token usage and capacity** (detail in [findings.md §7](findings.md#7-token-usage-and-model-capacity))

Every span and log line carries `review.run_id`, `review.stage`, `skill.name` and `claim.id`. Every model call also writes a `model_usage` log line with its token counts.

| Question | Where |
|---|---|
| Tokens per run, by model, including draft ingestion | `queries.kql` 14 |
| Tokens per step (stage × skill × model) | `queries.kql` 15 |
| All correlated log lines of a run, joinable to spans by `OperationId` | `queries.kql` 16 |
| Peak minute vs TPM/RPM quota, and how many concurrent runs fit | `queries.kql` 17 |
| Platform view of the quota charge (authoritative) | `az monitor metrics list --resource <foundry-id> --metric Ratelimit --filter "RatelimitKey eq '*'" --interval PT1M --aggregation Total` |

## 6. Repository

```text
src/assurance/        cli, workflow (preparation + 10 stages + gate), preparation (index lifecycle + readiness gate),
                      ledger (Table/Queue), documents, search (two pipelines, fixed-scope retrieval),
                      claims, verification (agent + Decision loop + verdict rule), consistency, editorial, numbers,
                      decision, llm, telemetry, evaluation, isolation (evals A–H), report
                      skills/<skill>/SKILL.md: one file per skill (prompt or Decision questions), named after its eval
function/             Custom Web API skill: section chunking + Decision metadata (skills/metadata-classification/SKILL.md)
infra/                Bicep (main.bicep, resources.bicep), used by azd
data/                 synthetic reference and draft (.docx); data/evals/isolation/ (generated fixtures)
evals/golden/         13 golden datasets + draft annotations and mutations
reports/              review reports and evaluation results
tests/                offline tests
queries.kql           Log Analytics queries
```

## 7. Clean up

```pwsh
azd down --purge     # deletes the resource group and purges Foundry (soft-delete) resources
```
