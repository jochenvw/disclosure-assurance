# Technology decisions

**Rule applied:** use a native Microsoft capability where it removes code or infrastructure, and nothing else. Status reflects what was verified in the deployment subscription (Sweden Central, November 2026).

## 1. Selected

| Capability | Used for | Status | Why this, not an alternative |
|---|---|---|---|
| Microsoft Foundry: one resource `aif-*`, one project | Model hosting, Entra auth, tracing link to App Insights | GA | One control plane for all three models |
| `gpt-5.4-mini` (DataZoneStandard, capacity 200) | Claim extraction, verification agent, relationship discovery, strategy, tone, language | GA | Cheapest capable chat model; Data Zone keeps processing in the EU. GlobalStandard quota was exhausted |
| `text-embedding-3-small` (GlobalStandard) | Index and query vectors | GA | Cheapest embedding model supported by the Search vectorizer |
| Microsoft-Decision-1.1 (`decision-1-1`, GlobalStandard, capacity 300) | Claim classification, metadata enrichment, evidence relevance, sufficiency, loop decision, relationship classification | GA | Typed choices and probabilities instead of prose, so code can threshold, log and evaluate them |
| Microsoft Agent Framework (Python, `agent-framework-core` 1.x + `-foundry`) | One tool-calling agent per claim; structured outputs for the other skills | GA | Native Foundry client, function-invocation limits, built-in OpenTelemetry `gen_ai` spans |
| Agent Skills format (`src/assurance/skills/*/SKILL.md`) | Versioned prompt and contract per LLM skill | Open format | Prompts are reviewable files with a version, not strings in code |
| Azure AI Search (Basic): indexer, skillset, index projections, integrated vectorizer, semantic ranker, freshness scoring profile | Ingestion and hybrid retrieval | GA (REST `2026-10-01`) | Pull-based ingestion with change tracking; no custom ETL |
| Custom Web API skill → Azure Function (Flex Consumption) | Section chunking + Decision-based metadata during indexing | GA | The GenAI Prompt skill only calls chat-completion models and cannot call Decision |
| Foundry IQ knowledge base (`searchIndex` knowledge source, minimal reasoning effort, extractive data) | Default retrieval backend for the verification agent | GA (`2026-10-01`) | Native retrieval layer for agents; the agent and code control query planning, so no answer synthesis |
| Azure Storage: Blob, Table, Queue (one account) | Documents, ledger (runs, claims, findings), verification tasks | GA | Cheapest durable state and at-least-once queue; Cosmos DB and Service Bus add nothing here |
| Application Insights + Log Analytics, `azure-monitor-opentelemetry` | Traces, spans and KQL | GA | Standard OpenTelemetry; the Foundry project shows the same traces |
| Bicep + Azure Developer CLI | Provision, deploy the Function, clean up | GA | `azd up` / `azd down --purge` |
| Entra ID + managed identities | All data-plane access | GA | No keys in code or config (one exception, below) |

## 2. Considered, not used

| Capability | Status | Reason |
|---|---|---|
| Microsoft-Retriever-1 (Foundry IQ query planning) | Preview | The verification agent already plans queries and Decision controls the loop. A second planner would hide the loop the demo exists to show. It can be enabled on the knowledge base without code changes |
| GenAI Prompt skill | GA | Cannot call Decision (see above) |
| Durable Functions | GA | A linear ten-stage workflow plus a queue is simpler as plain Python |
| Foundry native evaluators (groundedness and similar) | GA | Skill metrics here are exact (labels, locations, verdicts), so deterministic Python scorers over golden data are simpler and reproducible. The scorers are framework-free and could be registered as Foundry custom evaluators |
| Cosmos DB, Service Bus, AKS, API Management, web frontend | GA | No technical dependency |

## 3. Limitations found

| # | Limitation | Effect | Handling |
|---|---|---|---|
| 1 | Tenant policy forces `publicNetworkAccess: Disabled` on Storage and Key Vault | Data plane unreachable from a laptop | Network Security Perimeter (enforced) with an inbound rule for `DEPLOYER_IP` and one for the subscription's managed identities |
| 2 | A corporate VPN that routes Azure prefixes privately makes Storage see a private source IP | No IP rule can admit the laptop | Disconnect the VPN, or run the CLI from Azure compute with a managed identity (used for the measured runs: Azure Container Instances + user-assigned identity) |
| 3 | Search → Function authentication uses a Function key | Only key-based secret in the system | Read at ingestion setup from ARM, never stored; enterprise fix in `architecture.md` §8 |
| 4 | Raising Decision capacity updated ARM, but the data plane kept enforcing the old limit (429s) | Throttling | Delete and recreate the deployment after a capacity change |
| 5 | Models echo location brackets (`[S4.P2]`) and mis-copy long search keys | Findings or evidence silently dropped | Locations normalised in code; agent evidence uses short ids (`E1`, `E2`, …) |
| 6 | Decision deployment names cannot contain "microsoft" | `azd up` failure | Deployment named `decision-1-1` |

## 4. Canonical documentation

- Microsoft-Decision-1.1: https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision
- Microsoft Agent Framework: https://learn.microsoft.com/agent-framework/ and https://github.com/microsoft/agent-framework
- Foundry IQ / agentic retrieval: https://learn.microsoft.com/azure/search/agentic-retrieval-overview
- Microsoft-Retriever-1: https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-use-microsoft-retriever
- Custom Web API skill: https://learn.microsoft.com/azure/search/cognitive-search-custom-skill-web-api
- GenAI Prompt skill: https://learn.microsoft.com/azure/search/cognitive-search-skill-genai-prompt
- Index projections: https://learn.microsoft.com/azure/search/index-projections-concept-intro
- Scoring profiles: https://learn.microsoft.com/azure/search/index-add-scoring-profiles
- Network Security Perimeter: https://learn.microsoft.com/azure/private-link/network-security-perimeter-concepts
- Azure Monitor OpenTelemetry (Python): https://learn.microsoft.com/azure/azure-monitor/app/opentelemetry-enable?tabs=python
- Flex Consumption: https://learn.microsoft.com/azure/azure-functions/flex-consumption-plan
- Azure Developer CLI: https://learn.microsoft.com/azure/developer/azure-developer-cli/
