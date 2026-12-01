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
- KQL for traces and metrics: [queries.kql](queries.kql)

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
| Upload reference material, build and run the indexer | `uv run assurance ingest` |
| Inspect enriched search documents | `uv run assurance inspect-index` |
| Compare retrieval backends | `uv run assurance compare-retrieval "operating profit FY2026"` |
| Start a review | `uv run assurance review` (resume with `--resume RUN_ID`) |
| Inspect runs and claim status | `uv run assurance runs`, `uv run assurance claims RUN_ID` |
| Run one skill on a golden case | `uv run assurance skill claim_verification --case CL02` |
| Evaluate one skill | `uv run assurance eval claim_extraction` |
| Run all evaluations (13 skills, end to end, mutation) | `uv run assurance eval all` |
| Complete demonstration | `uv run assurance demo` (generate, ingest, inspect, review) |
| Offline tests (no Azure) | `uv run pytest` |
| Clean up | `azd down --purge` |

Skill names: `metadata_classification`, `claim_extraction`, `claim_classification`, `evidence_retrieval`, `evidence_relevance`, `evidence_sufficiency`, `loop_decision`, `claim_verification`, `relationship_discovery`, `internal_consistency`, `strategic_alignment`, `tone_of_voice`, `english_language`.

Settings (environment or `.azure/<env>/.env`): `RETRIEVAL_BACKEND` (`foundry-iq` | `search`), `MAX_RETRIEVAL_ITERATIONS` (3), `MAX_CLAIM_SECONDS` (180), `MAX_ATTEMPTS` (3), `ENABLE_SENSITIVE_TELEMETRY` (false).

## 4. Ten-minute demonstration

| Min | Step | Do | Point to make |
|---|---|---|---|
| 0:00 | 1. Reference | Open `data/reference/northstar-master-reference-fy2026.docx` | The approved v3.0 source of truth: figures, workforce, strategy, writing rules |
| 0:45 | 2. Draft | Open `data/drafts/northstar-annual-disclosure-fy2026-draft.docx` | It reads well, but contains 16 deliberate errors (`evals/golden/draft_annotations.json`) |
| 1:30 | 3. Ingestion | `uv run assurance ingest`, then `inspect-index`; Portal → Search → indexer, skillset | Indexer + Function skill + Decision assign category and entity once, at ingestion. Trusted metadata comes from the source, not a model. Draft chunks are `non_authoritative` |
| 3:00 | 4. Claims | `uv run assurance review`; Portal → Storage → Tables → `claims` | Atomic, classified claims with stable locations, persisted before any verification |
| 3:30 | 5. Queue | Console `[QUEUE]` line; Storage → Queues → `claim-verification` | One task per verifiable claim. Code decides what runs |
| 4:00 | 6. Verification | `[VERIFY]` lines | A fresh agent per claim, authoritative sources only, bounded by iterations, time and attempts |
| 5:00 | 7. Decision loop | `RETRIEVING MORE EVIDENCE` lines; `claims RUN_ID`; `retrieval_trail` in the JSON report | Decision chooses retrieve more / sufficient / exhausted. Exhaustion means *Unresolved*, never *Verified* |
| 6:00 | 8. Consistency | `[CONSISTENCY]` | Independent of the reference: 30% women + 80% men > 100%, 10.000 vs 12.000 employees, checked in code |
| 6:45 | 9. Strategy and language | `[STRATEGY]`, `[TONE]`, `[LANGUAGE]` | Each section reviewed in its own context. Number-changing "corrections" are rejected |
| 7:30 | 10. Report | `reports/<run>.md` (and `.json`) | Every finding has an id, a location and evidence. The gate says "Review execution complete" only if every task is accounted for |
| 8:30 | 11. Trace | App Insights → Transaction search → `document_review_run`; Foundry → Tracing; `queries.kql` | One trace from parsing to report, including each agent, search and Decision call |
| 9:15 | 12. Evaluations | `reports/evals/*.json`, `uv run assurance eval claim_verification` | Each skill is measured separately, so a regression points to one component |

## 5. Measured results

Results come from real runs on Azure (Sweden Central). Each run writes its result to `reports/evals/<name>.json`; the latest results also appear in every review report.

Run `R20261130-202803-5de1` (report: `reports/R20261130-202803-5de1.md`), Foundry IQ backend. Interpretation and lessons: `findings.md`.

**End to end** (`eval end-to-end`, scored against `draft_annotations.json`)

| Metric | Result |
|---|---|
| Deliberate errors detected | 16 / 16 (recall 1.0) |
| False acceptance (incorrect claim marked Verified) | 0.0 |
| Correct claims verified | 6 / 6 |
| Claim extraction recall / precision | 1.0 / 0.952 (21 extracted, 20 expected) |
| Verdicts | 6 Verified, 5 Contradicted, 3 Unresolved (operational claims absent from the reference), 7 Not applicable |
| Execution | Review execution complete; 14/14 verification tasks terminal; coverage 1.0 |
| Duration / model calls / tokens | 46 s / 100 / 97.6K in, 7.1K out |
| Finding precision | 0.58: 13 findings are outside the annotations, e.g. the European decimal comma in "€4,2" flagged as non-English notation, and mild tone flags. The annotations are strict; these are review suggestions, not misses |

**Robustness** (`eval mutation`): 4/4 injected mutations detected (value, reporting period, percentage, strategic statement).

**Skills** (`eval <skill>`, golden datasets in `evals/golden/`)

| Skill | Cases | Result |
|---|---|---|
| metadata_classification | 10 | category accuracy 0.90; entity accuracy 0.625 (weakest skill) |
| claim_extraction | 6 | recall 1.0, precision 1.0 (21/21; five-claim passage 5/5) |
| claim_classification | 12 | accuracy 1.0, consistency across repeats 1.0 |
| evidence_retrieval | 9 | recall@5 1.0, MRR 1.0, non-authoritative results 0 (both backends) |
| evidence_relevance | 7 | precision 1.0, recall 1.0 |
| evidence_sufficiency | 8 | accuracy 1.0, false sufficiency 0.0 |
| loop_decision | 8 | accuracy 1.0, premature termination 0.0 |
| claim_verification | 12 | accuracy 1.0, error detection 1.0, false acceptance 0.0, 1.4 iterations and 5 s per claim |
| relationship_discovery | 3 | recall 1.0 (5 expected pairs, 6 candidates) |
| internal_consistency | 9 | recall 1.0, false positive rate 0.0 |
| strategic_alignment | 7 | agreement 1.0; flagging precision 1.0, recall 1.0 |
| tone_of_voice | 6 | precision 1.0, recall 1.0 |
| english_language | 7 | precision 0.83, recall 1.0, meaning preservation 1.0 |

The datasets are small (3–12 cases per skill). Results show the mechanism works; they are not a statistical claim. Model outputs vary between runs.

## 6. Repository

```text
src/assurance/        cli, workflow (10 stages + gate), ledger (Table/Queue), documents, search (ingestion + retrieval),
                      claims, verification (agent + Decision loop + verdict rule), consistency, editorial, numbers,
                      decision, llm, telemetry, evaluation, report; skills/*/SKILL.md (versioned prompts)
function/             Custom Web API skill: section chunking + Decision metadata
infra/                Bicep (main.bicep, resources.bicep), used by azd
data/                 synthetic reference and draft (.docx)
evals/golden/         13 golden datasets + draft annotations and mutations
reports/              review reports and evaluation results
tests/                offline tests
queries.kql           Log Analytics queries
```

## 7. Clean up

```pwsh
azd down --purge     # deletes the resource group and purges Foundry (soft-delete) resources
```
