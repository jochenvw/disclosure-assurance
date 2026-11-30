# Build a minimal Azure-native disclosure assurance engine

## 1. Your role and objective

Act as a senior Microsoft Azure and AI engineer. Design and implement a minimal, fully functioning demonstration of an AI-assisted financial disclosure assurance engine.

This is an architectural demonstration, not a production application.

The objective is to demonstrate why decomposing a complex document review into independently executable and evaluable AI skills is preferable to having a generic agent execute four large prompts against an entire document.

The implementation must be elegant, minimal, transparent and easily understood by another engineer inspecting the repository.

Optimise for architectural clarity, not feature richness.

The demonstration must illustrate:

- Task decomposition and context isolation.
- Deterministic orchestration of probabilistic AI capabilities.
- Bounded agentic reasoning per individual claim.
- Decision models for constrained decisions.
- Metadata enrichment at ingestion time.
- Independently testable and evaluable skills.
- End-to-end observability and traceability.
- Explicit accounting for every review obligation.

## 2. Research current Microsoft technology before implementing

Before writing code, research the latest generally available and preview capabilities of the Microsoft AI stack, including Microsoft Ignite 2026 announcements.

Use canonical Microsoft documentation, official GitHub repositories and current SDK examples.

Specifically investigate:

- Microsoft Foundry.
- Microsoft Agent Framework.
- Microsoft-Decision-1.1.
- Microsoft Foundry IQ.
- Microsoft-Retriever-1.
- Azure AI Search indexers and skillsets.
- Azure AI Search GenAI Prompt skill.
- Azure AI Search Custom Web API skill.
- Foundry IQ knowledge bases and knowledge sources.
- Metadata filtering, query hints and scoring profiles.
- Foundry native evaluations and custom evaluators.
- Foundry agent tracing and OpenTelemetry integration.
- Azure Monitor, Application Insights and Log Analytics.
- Microsoft Entra ID authentication and managed identities.

Prefer native Microsoft capabilities over custom implementations when they genuinely simplify the architecture.

Do not introduce a new service merely because it was announced at Ignite.

Verify actual SDK interfaces, API versions, regional availability, model deployment availability and authentication requirements.

Do not invent APIs, model names, SDK methods or deployment parameters.

Document which capabilities are generally available, which are preview and which cannot currently be used in the selected subscription or region.

Create a short `technology-decisions.md` containing the selected technologies, rationale, canonical documentation links and any limitations.

## 3. Architectural principles

Apply the following principles throughout.

### P1. Less is more

Build the smallest implementation that demonstrates the architectural concepts.

Avoid unnecessary abstractions, microservices, factories, frameworks and infrastructure.

### P2. Deterministic orchestration

Conventional software determines which tasks must execute, when they start and when the review is complete.

No language model is responsible for tracking the overall progress of the document review.

### P3. Bounded autonomy

An individual claim verification agent may autonomously investigate a claim.

Its execution must be bounded by explicit iteration, time and resource limits.

### P4. Context isolation

Each claim verification task receives its own isolated model context.

Never accumulate all claims, retrieved evidence and verification results inside one long-running agent conversation.

### P5. Intelligence at ingestion time

Extract useful retrieval metadata during ingestion rather than repeatedly discovering the same properties at query time.

### P6. Evaluability

Every AI skill has an explicit input/output contract, a golden dataset and appropriate evaluation metrics.

### P7. Evidence-based verification

A claim cannot be marked verified merely because a model considers it plausible.

Verification must be grounded in relevant, authoritative evidence.

### P8. Explicit uncertainty

Distinguish between verified, contradicted and unresolved claims.

Exhausting the available search options is not equivalent to verification.

### P9. Observable by design

Every workflow stage, model invocation, retrieval operation, decision and verification result must be traceable.

### P10. Deterministic verification where possible

Use conventional code for arithmetic, numerical comparisons, percentages and workflow completion checks.

Use AI for semantic interpretation, classification, retrieval planning and evidence assessment.

## 4. Technology stack

Prefer:

- Python.
- `uv` for dependency and environment management.
- Pydantic for structured input/output contracts.
- Microsoft Agent Framework.
- Microsoft Foundry model deployments.
- Microsoft-Decision-1.1 for constrained classification and decision tasks.
- Azure Blob Storage.
- Azure Table Storage.
- Azure Queue Storage.
- Azure AI Search with an indexer and skillset.
- Foundry IQ knowledge base over the reference index, where supported.
- Azure Functions for custom search skills and queue-triggered processing where necessary.
- Azure Durable Functions if it materially simplifies deterministic orchestration.
- Application Insights.
- Log Analytics.
- OpenTelemetry.
- Bicep and Azure Developer CLI for infrastructure and deployment.
- Microsoft Entra ID and managed identities.

Prefer a single Azure resource group.

Use one storage account for blobs, tables and queues.

Use one Foundry resource and project.

Use one AI Search service.

Use the minimum number of model deployments necessary:

- A general-purpose language model.
- An embedding model.
- Microsoft-Decision-1.1.

Use inexpensive model deployments and consumption-based infrastructure where appropriate.

Do not use provisioned throughput.

Do not introduce Cosmos DB, Kubernetes, a graph database, API Management, a web frontend or Service Bus unless an actual technical dependency requires it.

The default user interface is a simple command-line application with readable progress output.

## 5. Synthetic demonstration documents

Generate exactly two primary synthetic business documents in DOCX format.

Use a fictional company called Northstar Energy.

The documents must be small enough to understand within a few minutes.

### Document A: Approved master reference document

Include:

- Document title.
- Approval status.
- Document version.
- Reporting period.
- Effective date.
- Approved financial figures.
- Workforce composition.
- Strategic positions.
- Corporate language and tone-of-voice guidelines.

Include the following authoritative facts:

| Metric | Approved value |
|---|---|
| FY2026 revenue | €4,2 billion |
| FY2025 revenue | €4,0 billion |
| FY2026 operating profit | €620 million |
| FY2026 capital expenditure | €310 million |
| FY2026 employees | 10.000 |
| Engineering Team A women | 30% |
| Engineering Team A men | 70% |
| Engineering Team A workforce | 100 employees |

Approved strategic positions:

- Prioritise disciplined capital allocation.
- Pursue a balanced and commercially viable energy transition.
- Maintain operational reliability and safety.
- Avoid unsupported promises and absolute statements about future performance.

Approved tone of voice:

- Professional.
- Factual.
- Measured.
- Avoid exaggerated marketing language.
- Avoid speculation.
- Use British English.

### Document B: Draft financial disclosure

Create a realistic draft of approximately two to three pages.

Include correct claims, deliberately incorrect claims, internal inconsistencies, unsupported claims, strategic misalignment, exaggerated language and spelling or grammar errors.

At minimum, include:

- Correct FY2026 revenue of €4,2 billion.
- Incorrect operating profit of €680 million.
- Correct capital expenditure of €310 million.
- Incorrect claim that revenue grew by 17% year over year.
- Correct employee count of 10.000.
- An unsupported claim about future market share.
- A claim that 30% of Engineering Team A are women.
- A later claim that 80% of Engineering Team A are men.
- A different employee count elsewhere in the document.
- An unsupported assertion of guaranteed future profitability.
- A statement contradicting disciplined capital allocation.
- Exaggerated corporate marketing language.
- Several deliberate spelling and grammar errors.
- Several completely correct passages that must not be flagged.

Place related claims in different sections to demonstrate document-wide internal consistency checking.

Maintain separate machine-readable golden annotations for every deliberately introduced error and every expected claim.

The golden annotations must never be available to the agents during normal review execution.

## 6. Reference material ingestion pipeline

Implement a standard Retrieval-Augmented Generation ingestion pipeline using Azure AI Search.

Upload the approved reference document to Blob Storage.

Configure:

- Blob data source.
- Search index.
- Indexer.
- Skillset.
- Document chunking.
- Integrated vectorisation.
- Embeddings.
- Semantic and hybrid retrieval where appropriate.

### Metadata enrichment

Maximise the extraction of metadata that materially improves retrieval.

Enrich the document and its chunks with:

- Document ID.
- Document title.
- Document type.
- Authority classification.
- Approval status.
- Document version.
- Reporting period.
- Effective date.
- Ingestion timestamp.
- Content category.
- Relevant business entity.
- Source location.
- Original document URI.

Content categories should include:

- Financial information.
- Workforce information.
- Strategic position.
- Corporate writing guidelines.
- Other.

Use trusted source metadata for approval status, document version and authority wherever available.

Do not allow a model to promote an unapproved document to authoritative status.

Use Microsoft-Decision-1.1 to demonstrate semantic classification during ingestion.

Investigate whether the native GenAI Prompt skill supports the required decision model inference interface.

If it does, use it.

If it does not, implement a minimal Azure Function exposing the standard Azure AI Search Custom Web API skill contract. The function invokes the Decision model and returns structured classification results.

Keep the metadata enrichment implementation small and independently testable.

Ensure relevant metadata fields are filterable, searchable, sortable or usable by scoring profiles as appropriate.

Propagate document-level metadata to the resulting chunks.

### Retrieval behaviour

Demonstrate:

- Hybrid retrieval.
- Mandatory authority and approval filters.
- Reporting-period filters.
- Optional recency or authority ranking boosts.
- Metadata-aware retrieval planning.

Do not confuse ingestion freshness with the effective date of a financial fact.

Demonstrate how metadata improves retrieval control compared with unconstrained semantic or lexical retrieval.

## 7. Foundry IQ

Investigate the latest Foundry IQ capabilities announced at Ignite 2026.

Where supported, create:

- A knowledge source over the reference search index.
- A knowledge base exposing the reference material to agents.
- A retrieval tool used by the claim verification agent.

Prefer retrieval of evidence passages with source references over generated answer synthesis.

The assurance engine requires evidence, not merely a plausible generated answer.

Investigate Microsoft-Retriever-1 as an optional retrieval-planning implementation.

Do not make preview capabilities mandatory for the baseline demo.

If Foundry IQ cannot support the required retrieval filters, evidence contract or regional deployment, use direct Azure AI Search hybrid retrieval.

Document the limitation.

Expose one simple retrieval skill interface so the underlying implementation can be changed without modifying the verification workflow.

Do not introduce knowledge graphs or a comprehensive financial ontology in this demonstration.

## 8. Document review workflow

Implement a deterministic workflow with the following sequential stages:

1. Register and parse the draft document.
2. Extract and classify claims.
3. Enqueue external claim verification tasks.
4. Execute all external claim verification tasks.
5. Confirm that all external verification tasks have reached a terminal state.
6. Execute internal consistency checks.
7. Execute strategic alignment and tone-of-voice checks.
8. Execute English spelling and grammar checks.
9. Reconcile all expected tasks against completed tasks.
10. Generate the final review report.

The workflow must not be an autonomous supervisor agent.

Implement it using conventional Python orchestration or native durable workflow capabilities.

The individual AI operations should use Microsoft Agent Framework where appropriate.

Avoid forcing a simple model invocation into an agent abstraction when it does not need tools or iterative behaviour.

## 9. Skill: Claim extraction and classification

Implement an independently executable claim extraction skill.

Use deterministic document parsing to preserve:

- Document identity.
- Section.
- Paragraph.
- Table and cell references where applicable.
- Original text.
- Stable source locations.

Process logical document sections rather than sending the entire document to the model unnecessarily.

Use structured model outputs.

For every independently verifiable claim, extract:

- Claim ID.
- Review run ID.
- Document ID.
- Original statement.
- Source location.
- Normalised claim.
- Subject.
- Category.
- Metric.
- Value.
- Unit.
- Reporting period.
- Population or denominator where relevant.
- Relevant qualifiers.
- Applicable verification methods.

Use a small controlled taxonomy for classification.

For example:

- Financial fact.
- Derived financial fact.
- Workforce composition.
- Operational fact.
- Qualitative fact.
- Strategic statement.

Preserve repeated occurrences of claims so they can be checked for internal consistency.

Classification may happen during extraction or through a subsequent Decision model invocation.

Keep extraction and classification logically separable and independently evaluable.

Independently enumerate numerical occurrences using conventional code and reconcile them against extracted claims.

Flag unexplained numerical occurrences rather than silently ignoring them.

Persist the resulting claims in Azure Table Storage.

Generate stable identifiers.

## 10. Claim storage and queue

Use Azure Table Storage as the persistent assurance ledger.

Use Azure Queue Storage as the work distribution mechanism.

Example claim fields:

- `PartitionKey`: review run ID.
- `RowKey`: claim ID.
- `claim_text`.
- `classification`.
- `subject`.
- `metric`.
- `reporting_period`.
- `value`.
- `unit`.
- `source_location`.
- `status`.
- `verdict`.
- `attempt_count`.
- `evidence_references`.
- `verification_explanation`.
- `model_deployment`.
- `skill_version`.
- `trace_id`.
- `created_at`.
- `updated_at`.

Use separate execution status and verification verdict fields.

Execution statuses:

- Pending.
- Running.
- Completed.
- Failed.

Verification verdicts:

- Verified.
- Contradicted.
- Unresolved.
- Not applicable.

A completed execution may have an unresolved verdict.

For each applicable claim, enqueue a lightweight message containing the review run ID and claim ID.

Do not place entire documents or large evidence payloads inside queue messages.

Support:

- Idempotent processing.
- Duplicate message delivery.
- Bounded retries.
- Failed task visibility.
- Worker recovery.
- Poison message handling.

The queue is not the source of truth for review completeness.

Table Storage and the expected work manifest establish which claims must be accounted for.

Ensure that claim persistence and task dispatch can be reconciled if execution is interrupted.

## 11. Agent: External claim verification

Implement an external claim verification agent using Microsoft Agent Framework.

The agent receives exactly one claim and its necessary contextual information.

Each claim gets a fresh agent session.

Do not reuse the growing conversation history from previous claims.

The agent can use a small number of explicitly defined tools:

- Search authoritative reference material.
- Retrieve a specific evidence passage.
- Perform deterministic numerical calculations.
- Compare normalised numerical values.

### Verification loop

The intended behaviour is:

1. Read the claim.
2. Resolve what the claim refers to.
3. Generate an appropriate retrieval query.
4. Retrieve relevant evidence using Foundry IQ or Azure AI Search.
5. Assess the relevance and sufficiency of the retrieved evidence.
6. Decide whether additional retrieval is necessary.
7. If necessary, reformulate the query and retrieve further evidence.
8. Verify the claim using the evidence.
9. Persist the verdict and supporting references.

Use Microsoft-Decision-1.1 for constrained decisions where supported.

Example decision outcomes:

- Retrieve more evidence.
- Evidence sufficient for verification.
- Evidence sufficient to contradict the claim.
- Evidence conflicting.
- Available retrieval options exhausted.

The decision model determines the next action within the bounded verification loop.

Conventional code enforces the loop, iteration limit and allowed state transitions.

Use a maximum of three retrieval iterations by default.

Make the limit configurable.

Search for the identity of the claimed metric, entity and reporting period before using the claimed numerical value as a search criterion.

Avoid confirmation bias.

Retrieve evidence that could contradict the claim, not merely support it.

For numerical claims, use conventional code for comparisons after the relevant authoritative figures have been identified.

For derived claims, use conventional code for calculations.

For example, revenue growth from €4,0 billion to €4,2 billion is 5%, not 17%.

The final verification result must contain:

- Claim ID.
- Verdict.
- Original claim.
- Authoritative evidence.
- Source document and location.
- Calculation, where applicable.
- Short verification explanation.
- Number of retrieval iterations.
- Termination reason.

If the available evidence is insufficient, mark the claim unresolved.

Never fabricate evidence or treat retrieval exhaustion as successful verification.

## 12. Agent: Internal consistency verification

Reuse the claims extracted earlier.

Do not perform independent claim extraction again.

Make the draft document available in a separately scoped search index if retrieving original document context is useful.

Use the claim metadata in Table Storage to identify potentially related claims.

Group claims by relevant dimensions such as:

- Subject.
- Category.
- Metric.
- Reporting period.
- Population.
- Denominator.
- Unit.

Implement a relationship discovery skill.

The skill identifies relationships such as:

- Equivalent claims.
- Complementary claims.
- Aggregation relationships.
- Derived calculations.
- Potential contradictions.
- Unrelated claims.

Start with lightweight grouping and model-based relationship discovery.

For the small demo, a compact inventory of claims may be provided to a model for discovering additional cross-group relationships.

Do not introduce a graph database or a second specialised vector index for claims.

Use a decision model where appropriate to classify relationships.

Use conventional code to validate mathematical constraints.

For example:

- 30% women in Engineering Team A.
- 80% men in Engineering Team A.
- Same population, period and denominator.
- Mutually exclusive categories.
- Combined percentage is 110%.
- Therefore, report an internal inconsistency.

Only apply such constraints when the underlying semantic relationship has been established.

Do not assume arbitrary percentages must sum to 100%.

Use an LLM for semantic contradictions that cannot be checked deterministically.

If additional context is needed, retrieve the original passages from the draft document index.

Never allow the draft index to participate in external authoritative verification.

Persist structured internal consistency findings.

## 13. Agent: Strategic alignment and tone of voice

Implement a simple strategic alignment and corporate style skill.

Keep the implementation substantially simpler than the external claim verification agent.

Retrieve the approved strategy and writing guidelines from the reference material.

For this minimal demo, supplying the relevant versioned guidelines directly to the skill is acceptable.

Use a structured system prompt containing:

- The approved strategic positions.
- Corporate terminology.
- Tone-of-voice requirements.
- Acceptable and unacceptable examples.
- Explicit instructions to distinguish factual contradiction from stylistic preference.

Use zero-shot or few-shot prompting as appropriate.

Process logical sections.

Use a decision model for constrained alignment classifications if it demonstrably simplifies the implementation.

Possible outcomes:

- Aligned.
- Misaligned.
- Unsupported.
- Ambiguous.
- Not applicable.

Return:

- Original passage.
- Source location.
- Relevant strategic position or style guideline.
- Classification.
- Explanation.
- Suggested revision.

Do not automatically modify the original document.

Avoid unnecessary agentic loops.

## 14. Agent: English language checker

Implement a simple English language quality skill.

Check:

- Spelling.
- Grammar.
- Punctuation.
- British English conventions.
- Obvious wording errors.

Use a concise system prompt and a small set of examples where useful.

Process logical document sections.

No retrieval is required.

No autonomous reasoning loop is required.

Return structured findings containing:

- Original text.
- Source location.
- Error type.
- Suggested correction.
- Explanation.

Do not rewrite the entire document.

Do not suggest corrections that alter financial figures, factual meaning or strategic commitments.

Correct passages should not generate findings.

## 15. Final quality and completion gates

Implement a deterministic completion gate.

Reconcile:

- Expected claim verification tasks.
- Completed claim verification tasks.
- Failed tasks.
- Unresolved claims.
- Internal consistency execution.
- Strategic alignment execution.
- English language execution.

The workflow is complete only when all mandatory work has been accounted for.

Distinguish between:

- Review execution complete.
- Review execution failed or incomplete.
- Claims verified.
- Claims contradicted.
- Claims unresolved.
- Human review required.

Optionally use Microsoft-Decision-1.1 to classify the severity of individual findings.

Do not use a model to determine whether every scheduled task executed.

Do not introduce a final agent that rereads the entire document and all evidence to decide whether the preceding agents did a good job.

That would reintroduce the context management problem that this architecture addresses.

The demonstration must not autonomously approve a financial disclosure for publication.

## 16. Skills

Organise the AI capabilities as independently executable, reusable and versioned skills.

At minimum, implement:

1. Reference metadata classification.
2. Claim extraction.
3. Claim classification.
4. Evidence retrieval.
5. Evidence relevance assessment.
6. Evidence sufficiency assessment.
7. Verification loop decision.
8. Claim verification.
9. Claim relationship discovery.
10. Internal consistency verification.
11. Strategic alignment.
12. Corporate tone of voice.
13. English language quality.

These are logical skills, not necessarily thirteen separate agents, services or model deployments.

Multiple skills may be composed within one agent or implemented in the same Python module where that improves simplicity.

Each skill must contain:

- Purpose.
- Explicit input contract.
- Explicit output contract.
- Implementation.
- Prompt or decision label definitions where applicable.
- Model configuration.
- Golden dataset.
- Evaluation implementation.
- Version identifier.

Distinguish between:

- Agent Skills, including SKILL.md instructions where appropriate.
- Agent Framework executable tools.
- Python functions.
- Azure AI Search enrichment skills.
- Foundry evaluation functions.

Do not confuse these different uses of the word skill.

Where appropriate, expose reusable instructions using the Agent Skills format.

Runtime execution must remain explicit and testable.

## 17. Evaluation strategy

Evaluations are a primary deliverable, not an optional addition.

Every AI skill must have its own small golden dataset.

Use Foundry native evaluations where supported and appropriate.

Use deterministic custom evaluators for objective correctness.

Do not rely exclusively on an LLM judging the output of another LLM when objective ground truth is available.

Implement the following evaluation priorities:

| Skill | Primary evaluation |
|---|---|
| Reference metadata classification | Classification accuracy and class-level precision/recall |
| Claim extraction | Claim extraction recall |
| Claim classification | Classification accuracy and consistency |
| Evidence retrieval | Recall@K of authoritative evidence |
| Evidence relevance | Precision and recall |
| Evidence sufficiency | False-sufficiency rate |
| Verification loop decision | Decision accuracy and premature termination rate |
| Claim verification | Error detection recall and false acceptance rate |
| Relationship discovery | Relationship recall |
| Internal consistency verification | Inconsistency detection recall |
| Strategic alignment | Agreement with expert-labelled expected outcomes |
| Corporate tone of voice | Precision and recall |
| English language quality | Precision, recall and meaning preservation |

Also measure latency and model consumption where available.

### Claim extraction golden dataset

Include passages containing a known number of claims.

For example:

A passage containing five independently verifiable claims must produce all five expected claims without introducing unsupported additional claims.

Evaluate semantic equivalence, not exact string equality alone.

Use expected source locations and structured attributes where possible.

### Verification golden dataset

Include:

- Correct claims with sufficient evidence.
- Incorrect claims with authoritative contradictory evidence.
- Claims with insufficient evidence.
- Claims with irrelevant evidence.
- Claims with conflicting evidence.
- Claims with the wrong reporting period.
- Claims requiring numerical calculations.
- Claims requiring additional retrieval.

Pay particular attention to incorrect claims being marked verified.

### Internal consistency golden dataset

Include:

- Equivalent claims with matching values.
- Equivalent claims with different values.
- Percentages that legitimately sum to 100%.
- Percentages that exceed 100%.
- Unrelated percentages that must not be compared.
- Similar metrics referring to different periods.
- Semantic contradictions.

### End-to-end evaluation

Run the entire workflow against the synthetic draft.

Compare the resulting findings against the independently maintained golden annotations.

Report:

- Total expected claims.
- Total extracted claims.
- Claim extraction recall.
- Claim extraction precision.
- Expected deliberate errors.
- Detected deliberate errors.
- Error detection recall.
- Finding precision.
- False acceptance rate.
- Unresolved claims.
- Execution coverage.
- Total duration.
- Model invocation count.
- Token consumption where available.

Make it possible to execute each skill evaluation independently.

Also provide a command to execute all evaluations.

Where possible, demonstrate mutation testing by changing a correct numerical value, reporting period, percentage or strategic statement and verifying that the corresponding skill detects the introduced error.

Report actual measured results.

Do not invent evaluation scores.

## 18. Observability

Fully instrument the demonstration using Microsoft Foundry, Application Insights, Log Analytics and OpenTelemetry.

Configure a workspace-based Application Insights resource connected to Log Analytics and the Foundry project.

Use native Microsoft Agent Framework instrumentation and supported Foundry tracing mechanisms.

Add custom spans only where needed to expose business-level workflow operations.

The trace hierarchy should make the following structure visible:

- Document review run.
  - Document parsing.
  - Claim extraction.
  - Claim classification.
  - Claim dispatch.
  - Individual claim verification.
    - Retrieval iteration.
    - Search request.
    - Evidence assessment.
    - Decision model invocation.
    - Numerical calculation.
    - Final verdict.
  - Internal consistency.
    - Relationship discovery.
    - Constraint verification.
  - Strategic alignment.
  - Tone of voice.
  - English language quality.
  - Completion reconciliation.
  - Report generation.

Propagate correlation identifiers across queue boundaries.

Use supported distributed trace propagation or span links for asynchronous execution.

Capture:

- Review run ID.
- Claim ID.
- Skill name and version.
- Agent name.
- Model deployment.
- Iteration count.
- Duration.
- Input and output tokens where available.
- Tool invocations.
- Retrieval result count.
- Verdict.
- Termination reason.
- Errors and retries.

Do not fabricate model token usage for decision models if that metric is not exposed.

Provide useful Kusto Query Language queries for:

- Review duration by stage.
- Claim verification latency.
- Number of retrieval iterations per claim.
- Unresolved and failed claims.
- Model consumption by skill.
- Decision model outcome distribution.
- Retrieval and verification errors.
- Evaluation results.

Use only synthetic data in the demonstration.

Do not enable unrestricted sensitive prompt logging by default.

## 19. Infrastructure and security

Provide minimal Infrastructure as Code using Bicep.

Provision or reuse:

- Resource group.
- Storage account.
- Blob containers.
- Azure tables.
- Azure queues.
- Azure AI Search.
- Foundry resource and project.
- Model deployments.
- Log Analytics workspace.
- Application Insights.
- Azure Function hosting where necessary.

Use Microsoft Entra ID authentication and managed identities wherever supported.

Use least-privilege Role-Based Access Control.

Never hardcode secrets, keys, subscription IDs or endpoints.

Check prerequisites and permissions before deployment.

Reuse existing Foundry resources and model deployments where explicitly configured.

For the minimal demo, do not implement a full private networking landing zone.

Document what would need to change for a high-classification enterprise environment, including private endpoints, network isolation, permission propagation, source lifecycle and retention.

Do not claim production security readiness.

Make infrastructure cleanup straightforward.

Do not provision costly or unsupported resources silently.

## 20. Developer experience

Use a simple repository structure similar to:

```text
disclosure-assurance/
├── README.md
├── technology-decisions.md
├── architecture.md
├── pyproject.toml
├── azure.yaml
├── infra/
├── data/
│   ├── reference/
│   └── drafts/
├── src/
│   ├── ingestion/
│   ├── skills/
│   ├── agents/
│   ├── workflow/
│   ├── storage/
│   └── telemetry/
├── evals/
│   ├── golden/
│   └── evaluators/
├── tests/
├── scripts/
└── reports/
```

This structure is illustrative.

Choose a simpler structure if possible.

Do not create empty directories or abstractions merely to match the example.

Provide simple commands for:

- Checking prerequisites.
- Provisioning infrastructure.
- Deploying application components.
- Generating synthetic documents.
- Uploading reference material.
- Running the indexer.
- Inspecting enriched search documents.
- Starting a disclosure review.
- Inspecting claim status.
- Running an individual skill.
- Evaluating an individual skill.
- Running all evaluations.
- Running the complete demonstration.
- Cleaning up infrastructure.

Use readable terminal output that demonstrates progress, for example:

```text
[INGEST] Reference document indexed
[INGEST] Metadata enrichment completed

[REVIEW] Draft document received
[EXTRACT] Claims extracted and classified
[QUEUE] Verification tasks dispatched

[VERIFY] C001 - VERIFIED
[VERIFY] C002 - CONTRADICTED
[VERIFY] C003 - RETRIEVING MORE EVIDENCE
[VERIFY] C003 - UNRESOLVED

[GATE] External verification tasks accounted for
[CONSISTENCY] Internal consistency review
[STRATEGY] Strategic alignment review
[LANGUAGE] English language review

[COMPLETE] Review execution completed
[REPORT] Findings and evidence available
```

The example output is illustrative. Actual counts and verdicts must come from execution.

## 21. Final report

Generate a Markdown report and a machine-readable JSON report.

Do not build PDF or Word rendering for the findings unless it is trivial and does not distract from the architectural demonstration.

The report must include:

- Target document identity.
- Reference document identity and version.
- Review run identifier.
- Start time and duration.
- Model and skill versions.
- Total extracted claims.
- Verification status distribution.
- External claim discrepancies.
- Internal inconsistencies.
- Strategic alignment findings.
- Corporate style findings.
- English language findings.
- Unresolved claims.
- Supporting evidence and source locations.
- Execution completeness.
- Evaluation results from separately executed evaluation runs.
- Trace correlation identifiers.

Each finding must be individually identifiable.

The original document must remain unchanged.

## 22. Demonstration narrative

The README must explain how to demonstrate the architecture in approximately ten minutes.

The narrative should follow this sequence:

1. Show the approved master reference document.
2. Show the deliberately flawed disclosure.
3. Show the ingestion pipeline and enriched metadata.
4. Show the extracted claims in Table Storage.
5. Show the verification tasks being enqueued.
6. Show independent verification agents executing against the reference material.
7. Show a decision model determining whether further retrieval is necessary.
8. Show the independent internal consistency review.
9. Show the strategic and language checks.
10. Show the final findings report.
11. Show the end-to-end trace in Foundry and Application Insights.
12. Show skill-level evaluations and their measured results.

The central message is not that a powerful model can review a financial document.

The central message is that decomposing the problem produces a system whose context, execution, quality and failure modes can be independently controlled and measured.

## 23. Implementation approach

Work incrementally.

First inspect the available environment, Azure CLI authentication, subscription context, installed tooling and existing repository contents.

Then:

1. Research and validate technology choices.
2. Write a concise architecture and implementation plan.
3. Define synthetic documents and golden datasets.
4. Provision the minimum infrastructure.
5. Implement ingestion and metadata enrichment.
6. Implement claim extraction and persistence.
7. Implement claim verification and queue processing.
8. Implement subsequent review stages.
9. Implement skill-level evaluations.
10. Implement tracing and reporting.
11. Execute tests and validate the demonstration end to end.

At each stage, prefer working, understandable code over elaborate architecture.

Do not stop after generating a conceptual design or scaffolding.

Implement and validate the actual application.

If Azure permissions, regional model availability, preview access or other dependencies prevent execution, explicitly document the blocker.

Keep locally executable tests available without requiring Azure.

Do not silently replace the requested native Microsoft capabilities with unrelated third-party services.

## 24. Acceptance criteria

The implementation is successful when:

- Both synthetic documents exist and are readable.
- The reference document is ingested through an actual Azure AI Search indexer.
- Metadata enrichment is observable in the resulting index.
- Microsoft-Decision-1.1 is used for at least one meaningful operation, if deployment access permits.
- Claims are extracted, classified and persisted in Table Storage.
- Applicable claims are enqueued and independently processed.
- External verification uses authoritative reference material.
- Individual claims have isolated execution contexts.
- Verification loops are bounded.
- Retrieval exhaustion results in an unresolved verdict.
- Internal consistency checks detect the workforce percentage inconsistency.
- Strategic alignment checks detect deliberate strategy violations.
- English language checks detect deliberate spelling and grammar errors.
- Correct passages are included in evaluation to detect false positives.
- Every mandatory task is accounted for.
- The final report contains structured, evidence-backed findings.
- Every AI skill has executable evaluations.
- An end-to-end evaluation produces actual measured results.
- Traces are visible in Application Insights and, where supported, Microsoft Foundry.
- Infrastructure can be cleaned up.
- Another engineer can understand the architecture and execute the demonstration using the README.

Above all, keep the solution simple.

If a feature does not contribute to demonstrating decomposition, context isolation, bounded autonomy, metadata enrichment, evaluability or observability, leave it out.