"""Two search spaces in one Azure AI Search service, and the retrieval skills that read them.

  reference index  approved reference material: the source of truth. Persistent; reused when unchanged.
  draft index      the document under review: the subject of verification. Cleared before every review.

Each index has its own blob container, data source, skillset and indexer, so neither pipeline can write
into the other's index. Retrieval functions have a fixed scope: no caller, and therefore no model tool,
passes an index name. `_guard` rejects any purpose/index pair outside ALLOWED in conventional code.
Foundry IQ (knowledge base) serves reference retrieval only; draft context uses direct search.

Plain REST against API version 2026-10-01 so the definitions are readable as JSON.
"""

import asyncio
import time
from dataclasses import asdict, dataclass
from functools import cache

import httpx
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContainerClient, ContentSettings

from . import telemetry
from .config import settings
from .documents import Source

API = "2026-10-01"
KNOWLEDGE_SOURCE = "northstar-authoritative"
KNOWLEDGE_BASE = "northstar-reference-kb"
SKILL_VERSION = "evidence-retrieval@2.0.0"

AUTHORITATIVE = "authority eq 'authoritative' and approval_status eq 'approved'"
SOURCE_FIELDS = [
    "chunk_id", "document_id", "title", "document_version", "reporting_period", "effective_date",
    "section", "ordinal", "content", "content_category", "business_entity", "source_uri", "authority",
    "approval_status", "source_name", "fingerprint",
]
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass(frozen=True)
class Scope:
    """One search space: container -> data source -> skillset -> indexer -> index."""
    name: str
    container: str

    @property
    def draft(self) -> bool:
        return self.name == "draft"

    @property
    def index(self) -> str:
        return settings().draft_search_index if self.draft else settings().reference_search_index

    @property
    def datasource(self) -> str:
        return f"{self.index}-blobs"

    @property
    def skillset(self) -> str:
        return f"{self.index}-enrichment"

    @property
    def indexer(self) -> str:
        return f"{self.index}-indexer"


REFERENCE = Scope("reference", "reference")
DRAFT = Scope("draft", "drafts")

# The only index each retrieval purpose may read. Enforced here, not in prompts.
ALLOWED = {
    "external_verification": REFERENCE,
    "strategic_alignment": REFERENCE,
    "tone_of_voice": REFERENCE,
    "internal_consistency": DRAFT,
}
GUIDELINES = {"strategy": "strategic_alignment", "writing_guidelines": "tone_of_voice"}


class ScopeViolation(PermissionError):
    """A retrieval tried to read an index its purpose may not read."""


def _guard(purpose: str, scope: Scope) -> None:
    if ALLOWED.get(purpose) != scope:
        with telemetry.span("retrieval_scope_enforcement", **{
                "retrieval.purpose": purpose, "retrieval.index": scope.index, "retrieval.allowed": False,
                "error.type": "ScopeViolation"}):
            pass
        raise ScopeViolation(f"retrieval purpose '{purpose}' may not read index '{scope.index}'")


@cache
def _credential() -> DefaultAzureCredential:
    return DefaultAzureCredential()


def _headers() -> dict:
    return {"Authorization": "Bearer " + _credential().get_token("https://search.azure.com/.default").token}


def _request(method: str, path: str, body: dict | None = None, missing_ok: bool = False) -> dict:
    url = f"{settings().search_endpoint}/{path}{'&' if '?' in path else '?'}api-version={API}"
    response = httpx.request(method, url, json=body, headers=_headers(), timeout=120)
    if missing_ok and response.status_code == 404:
        return {}
    if response.is_error:
        raise RuntimeError(f"{method} {path}: {response.status_code} {response.text}")
    return response.json() if response.content else {}


def _q(value: str) -> str:
    """OData string literal."""
    return "'" + str(value).replace("'", "''") + "'"


# ---------------------------------------------------------------- definitions

def index_definition(scope: Scope) -> dict:
    s = settings()
    field = lambda name, type_="Edm.String", **kw: {"name": name, "type": type_, **kw}  # noqa: E731
    filterable = {"filterable": True, "facetable": True}
    run_fields = [field("review_run_id", **filterable)] if scope.draft else []
    return {
        "name": scope.index,
        "fields": [
            field("chunk_id", key=True, searchable=True, analyzer="keyword"),
            field("parent_id", filterable=True),
            field("document_id", **filterable),
            field("title", searchable=True),
            field("document_type", **filterable),
            field("authority", **filterable),
            field("approval_status", **filterable),
            field("document_version", **filterable),
            field("reporting_period", **filterable),
            field("effective_date", "Edm.DateTimeOffset", filterable=True, sortable=True),
            field("ingested_at", "Edm.DateTimeOffset", filterable=True, sortable=True),
            field("source_name", **filterable),
            field("fingerprint", **filterable),
            *run_fields,
            field("content_category", **filterable),
            field("category_confidence", "Edm.Double", filterable=True),
            field("business_entity", **filterable),
            field("section", searchable=True, filterable=True),
            field("ordinal", "Edm.Int32", sortable=True),
            field("source_uri"),
            field("content", searchable=True, analyzer="en.microsoft"),
            field("content_vector", "Collection(Edm.Single)", searchable=True, dimensions=1536,
                  vectorSearchProfile="default", retrievable=False, stored=False),
        ],
        "vectorSearch": {
            "algorithms": [{"name": "hnsw", "kind": "hnsw"}],
            "vectorizers": [{
                "name": "aoai", "kind": "azureOpenAI",
                "azureOpenAIParameters": {
                    "resourceUri": s.foundry_openai_endpoint,
                    "deploymentId": s.embedding_deployment,
                    "modelName": "text-embedding-3-small",
                },
            }],
            "profiles": [{"name": "default", "algorithm": "hnsw", "vectorizer": "aoai"}],
        },
        "semantic": {
            "defaultConfiguration": "default",
            "configurations": [{
                "name": "default",
                "prioritizedFields": {
                    "titleField": {"fieldName": "section"},
                    "prioritizedContentFields": [{"fieldName": "content"}],
                    "prioritizedKeywordsFields": [{"fieldName": "content_category"}],
                },
            }],
        },
        # Optional boost: prefer facts with a later *effective date* (not ingestion time).
        "scoringProfiles": [{
            "name": "authority-recency",
            "text": {"weights": {"section": 2, "content": 1}},
            "functions": [{
                "type": "freshness", "fieldName": "effective_date", "boost": 2,
                "interpolation": "linear", "freshness": {"boostingDuration": "P730D"},
            }],
        }],
    }


def skillset_definition(scope: Scope, function_key: str) -> dict:
    """Same skills for both pipelines; only the projection target (and the run id field) differ."""
    s = settings()
    chunk = lambda name: f"/document/chunks/*/{name}"  # noqa: E731
    parent_fields = ["document_id", "title", "document_type", "authority", "approval_status",
                     "document_version", "reporting_period", "effective_date", "fingerprint"]
    parent_fields += ["review_run_id"] if scope.draft else []
    mappings = [{"name": f, "source": f"/document/{f}"} for f in parent_fields]
    mappings += [{"name": f, "source": chunk(f)} for f in
                 ["section", "ordinal", "content_category", "category_confidence", "business_entity"]]
    mappings += [
        {"name": "content", "source": chunk("text")},
        {"name": "content_vector", "source": chunk("vector")},
        {"name": "ingested_at", "source": "/document/metadata_storage_last_modified"},
        {"name": "source_uri", "source": "/document/metadata_storage_path"},
        {"name": "source_name", "source": "/document/metadata_storage_name"},
    ]
    return {
        "name": scope.skillset,
        "description": f"{scope.name}: section chunking + Microsoft-Decision-1.1 classification, embeddings.",
        "skills": [
            {
                "@odata.type": "#Microsoft.Skills.Custom.WebApiSkill",
                "name": "decision-metadata-classification",
                "uri": f"https://{s.function_app}.azurewebsites.net/api/enrich",
                "httpHeaders": {"x-functions-key": function_key},
                "httpMethod": "POST",
                "timeout": "PT230S",
                "batchSize": 1,
                "context": "/document",
                "inputs": [{"name": "text", "source": "/document/content"}] + [
                    {"name": f, "source": f"/document/{f}"}  # correlation only: logged with token usage
                    for f in ["document_id"] + (["review_run_id"] if scope.draft else [])],
                "outputs": [{"name": "chunks", "targetName": "chunks"}],
            },
            {
                "@odata.type": "#Microsoft.Skills.Text.AzureOpenAIEmbeddingSkill",
                "name": "embeddings",
                "context": "/document/chunks/*",
                "resourceUri": s.foundry_openai_endpoint,
                "deploymentId": s.embedding_deployment,
                "modelName": "text-embedding-3-small",
                "dimensions": 1536,
                "inputs": [{"name": "text", "source": chunk("text")}],
                "outputs": [{"name": "embedding", "targetName": "vector"}],
            },
        ],
        "indexProjections": {
            "selectors": [{
                "targetIndexName": scope.index,
                "parentKeyFieldName": "parent_id",
                "sourceContext": "/document/chunks/*",
                "mappings": mappings,
            }],
            "parameters": {"projectionMode": "skipIndexingParentDocuments"},
        },
    }


def _arm_id(provider: str) -> str:
    s = settings()
    return f"/subscriptions/{s.subscription_id}/resourceGroups/{s.resource_group}/providers/{provider}"


def _function_key() -> str:
    """Fetched at setup time from ARM; never stored in the repository."""
    url = (f"https://management.azure.com{_arm_id('Microsoft.Web/sites/' + settings().function_app)}"
           "/host/default/listKeys?api-version=2024-04-01")
    token = _credential().get_token("https://management.azure.com/.default").token
    response = httpx.post(url, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    response.raise_for_status()
    return response.json()["functionKeys"]["default"]


def create_pipeline() -> None:
    """Idempotent: both pipelines, plus the Foundry IQ knowledge base over the reference index only."""
    storage_id = _arm_id("Microsoft.Storage/storageAccounts/" + settings().storage_account)
    key = _function_key()
    for scope in (REFERENCE, DRAFT):
        _container(scope)
        _request("PUT", f"indexes('{scope.index}')", index_definition(scope))
        _request("PUT", f"datasources('{scope.datasource}')", {
            "name": scope.datasource, "type": "azureblob",
            "credentials": {"connectionString": f"ResourceId={storage_id};"},
            "container": {"name": scope.container},
        })
        _request("PUT", f"skillsets('{scope.skillset}')", skillset_definition(scope, key))
        _request("PUT", f"indexers('{scope.indexer}')", {
            "name": scope.indexer, "dataSourceName": scope.datasource, "skillsetName": scope.skillset,
            "targetIndexName": scope.index,
            "parameters": {"configuration": {"dataToExtract": "contentAndMetadata", "parsingMode": "default"}},
        })
    _request("PUT", f"knowledgesources('{KNOWLEDGE_SOURCE}')", {
        "name": KNOWLEDGE_SOURCE, "kind": "searchIndex",
        "description": "Approved, authoritative Northstar reference material only. Never the draft index.",
        "searchIndexParameters": {
            "searchIndexName": REFERENCE.index,
            "semanticConfigurationName": "default",
            "baseFilter": AUTHORITATIVE,
            "searchFields": [{"name": "content"}, {"name": "section"}],
            "sourceDataFields": [{"name": f} for f in SOURCE_FIELDS],
        },
    })
    _request("PUT", f"knowledgebases('{KNOWLEDGE_BASE}')", {
        "name": KNOWLEDGE_BASE,
        "knowledgeSources": [{"name": KNOWLEDGE_SOURCE}],
        "retrievalReasoningEffort": {"kind": "minimal"},
        "outputMode": "extractiveData",
    })


def delete_pipeline() -> None:
    """Delete the knowledge base, both pipelines and both indexes (with every chunk in them).
    Resetting an indexer would not do this: it only clears change tracking, never the target index."""
    _request("DELETE", f"knowledgebases('{KNOWLEDGE_BASE}')", missing_ok=True)
    _request("DELETE", f"knowledgesources('{KNOWLEDGE_SOURCE}')", missing_ok=True)
    for scope in (REFERENCE, DRAFT):
        for kind, name in (("indexers", scope.indexer), ("skillsets", scope.skillset),
                           ("datasources", scope.datasource), ("indexes", scope.index)):
            _request("DELETE", f"{kind}('{name}')", missing_ok=True)
        delete_blobs(scope)


def scope_configuration() -> dict[str, bool]:
    """Deterministic check that each pipeline writes only into its own index and that Foundry IQ
    can only see the reference index."""
    checks = {"indexes_distinct": REFERENCE.index != DRAFT.index and REFERENCE.container != DRAFT.container,
              "allowlist_fixed": ALLOWED["external_verification"] == REFERENCE
              and ALLOWED["internal_consistency"] == DRAFT}
    for scope in (REFERENCE, DRAFT):
        indexer = _request("GET", f"indexers('{scope.indexer}')")
        skillset = _request("GET", f"skillsets('{scope.skillset}')")
        datasource = _request("GET", f"datasources('{scope.datasource}')")
        checks[f"{scope.name}_indexer_target"] = (indexer["targetIndexName"], indexer["dataSourceName"],
                                                  indexer["skillsetName"]) == (scope.index, scope.datasource,
                                                                               scope.skillset)
        checks[f"{scope.name}_projection_target"] = all(
            s["targetIndexName"] == scope.index for s in skillset["indexProjections"]["selectors"])
        checks[f"{scope.name}_container"] = datasource["container"]["name"] == scope.container
    source = _request("GET", f"knowledgesources('{KNOWLEDGE_SOURCE}')")["searchIndexParameters"]
    base = _request("GET", f"knowledgebases('{KNOWLEDGE_BASE}')")
    checks["knowledge_source_reference_only"] = (source["searchIndexName"] == REFERENCE.index
                                                 and source.get("baseFilter") == AUTHORITATIVE)
    checks["knowledge_base_reference_only"] = [k["name"] for k in base["knowledgeSources"]] == [KNOWLEDGE_SOURCE]
    return checks


# ---------------------------------------------------------------- lifecycle operations (code only, never tools)

def _container(scope: Scope) -> ContainerClient:
    container = BlobServiceClient(settings().blob_endpoint, credential=_credential()).get_container_client(
        scope.container)
    if not container.exists():
        container.create_container()
    return container


def upload(scope: Scope, source: Source, **extra: str) -> None:
    """Upload with *trusted* metadata (authority, approval, version, fingerprint, review run id)."""
    metadata = {k: str(v) for k, v in {**source.metadata, "fingerprint": source.fingerprint, **extra}.items()
                if v is not None}
    _container(scope).upload_blob(source.blob, source.path.read_bytes(), overwrite=True, metadata=metadata,
                                  content_settings=ContentSettings(content_type=DOCX))


def blob_names(scope: Scope) -> list[str]:
    return [b.name for b in _container(scope).list_blobs()]


def delete_blobs(scope: Scope, names: list[str] | None = None) -> list[str]:
    container = _container(scope)
    names = blob_names(scope) if names is None else names
    for name in names:
        container.delete_blob(name, delete_snapshots="include")
    return names


def _chunks(scope: Scope, select: list[str], filter: str | None = None) -> list[dict]:
    body = {"search": "*", "top": 1000, "select": ",".join(select), "filter": filter, "orderby": "document_id, ordinal"}
    return _request("POST", f"indexes('{scope.index}')/docs/search", {k: v for k, v in body.items() if v})["value"]


def indexed_chunks(scope: Scope) -> list[dict]:
    select = SOURCE_FIELDS + ["document_type", "ingested_at", "category_confidence"]
    return _chunks(scope, select + (["review_run_id"] if scope.draft else []))


def indexed_sources(scope: Scope) -> dict[str, dict]:
    """What the index holds, per source blob. A source whose chunks disagree is marked 'mixed'."""
    sources: dict[str, dict] = {}
    for c in _chunks(scope, ["chunk_id", "source_name", "fingerprint", "document_id", "document_version",
                             "approval_status", "content_category", "ingested_at", "section"]
                     + (["review_run_id"] if scope.draft else [])):
        entry = sources.setdefault(c["source_name"], {
            "fingerprint": c.get("fingerprint"), "document_id": c.get("document_id"),
            "document_version": c.get("document_version"), "approval_status": c.get("approval_status"),
            "review_run_id": c.get("review_run_id"), "chunks": 0, "chunk_ids": [], "categories": [],
            "sections": [], "ingested_at": c.get("ingested_at")})
        if (entry["fingerprint"], entry["review_run_id"]) != (c.get("fingerprint"), c.get("review_run_id")):
            entry["fingerprint"] = "mixed"
        entry["chunks"] += 1
        entry["chunk_ids"].append(c["chunk_id"])
        entry["categories"].append(c.get("content_category"))
        entry["sections"].append(c.get("section"))
    return sources


def delete_chunks(scope: Scope, filter: str | None = None) -> int:
    """Delete index documents by key. The only way to remove stale chunks: indexer resets do not."""
    keys = [c["chunk_id"] for c in _chunks(scope, ["chunk_id"], filter)]
    for start in range(0, len(keys), 500):
        _request("POST", f"indexes('{scope.index}')/docs/index", {
            "value": [{"@search.action": "delete", "chunk_id": k} for k in keys[start:start + 500]]})
    return len(keys)


def source_filter(names: list[str]) -> str:
    return " or ".join(f"source_name eq {_q(n)}" for n in names)


def count(scope: Scope, filter: str | None = None) -> int:
    body = {"search": "*", "top": 0, "count": True, "filter": filter}
    return _request("POST", f"indexes('{scope.index}')/docs/search", {k: v for k, v in body.items() if v
                                                                       is not None})["@odata.count"]


def run_indexer(scope: Scope, reset: bool = False, timeout: int = 600) -> dict:
    """Run once and wait for *this* run to finish (not the previous run's result)."""
    status = lambda: _request("GET", f"indexers('{scope.indexer}')/status").get("lastResult") or {}  # noqa: E731
    deadline = time.time() + timeout
    while status().get("status") == "inProgress" and time.time() < deadline:
        time.sleep(5)
    previous = status().get("startTime")
    if reset:
        _request("POST", f"indexers('{scope.indexer}')/reset")
    _request("POST", f"indexers('{scope.indexer}')/run")
    while time.time() < deadline:
        time.sleep(5)
        last = status()
        if last.get("startTime") != previous and last.get("status") in {"success", "transientFailure", "error"} \
                and last.get("endTime"):
            return last
    raise TimeoutError(f"Indexer {scope.indexer} did not finish in time")


# ---------------------------------------------------------------- retrieval skills (fixed scope)

@dataclass
class Evidence:
    chunk_id: str
    document_id: str
    title: str
    document_version: str
    reporting_period: str
    section: str
    content: str
    content_category: str
    source_uri: str
    score: float

    @property
    def location(self) -> str:
        return f"{self.document_id} v{self.document_version} / {self.section}"

    def to_dict(self) -> dict:
        return asdict(self) | {"location": self.location}


def _evidence(doc: dict, score: float) -> Evidence:
    return Evidence(
        chunk_id=doc.get("chunk_id", ""), document_id=doc.get("document_id", ""), title=doc.get("title", ""),
        document_version=doc.get("document_version", ""), reporting_period=doc.get("reporting_period", ""),
        section=doc.get("section", ""), content=doc.get("content", ""),
        content_category=doc.get("content_category", ""), source_uri=doc.get("source_uri", ""), score=score,
    )


def _query(scope: Scope, purpose: str, body: dict) -> list[dict]:
    """The single choke point for direct index queries."""
    _guard(purpose, scope)
    return _request("POST", f"indexes('{scope.index}')/docs/search", {k: v for k, v in body.items()
                                                                       if v is not None})["value"]


def search(query: str, filter: str | None = None, top: int = 5, hybrid: bool = True, semantic: bool = True,
           scoring_profile: str | None = None, select: list[str] = SOURCE_FIELDS) -> list[dict]:
    """Direct hybrid query of the reference index (BM25 + vector + semantic ranker)."""
    body = {"search": query, "top": top, "select": ",".join(select), "filter": filter,
            "scoringProfile": scoring_profile}
    if hybrid:
        body["vectorQueries"] = [{"kind": "text", "text": query, "fields": "content_vector", "k": 20}]
    if semantic:
        body |= {"queryType": "semantic", "semanticConfiguration": "default"}
    return _query(REFERENCE, "external_verification", body)


def _reference_filter(reporting_period: str | None) -> str:
    return AUTHORITATIVE + (f" and reporting_period eq {_q(reporting_period)}" if reporting_period else "")


def admissible(doc: dict, reporting_period: str | None = None, sources: dict | None = None) -> bool:
    """Evidence rule, checked on every returned passage: authoritative, approved, the right period and,
    when the review recorded its reference set, exactly the recorded document version."""
    return (doc.get("authority") == "authoritative" and doc.get("approval_status") == "approved"
            and (not reporting_period or doc.get("reporting_period") == reporting_period)
            and (sources is None or sources.get(doc.get("document_id")) == doc.get("document_version")))


def _search_reference(query: str, reporting_period: str | None, top: int) -> list[tuple[dict, float]]:
    docs = search(query, filter=_reference_filter(reporting_period), top=top)
    return [(d, d.get("@search.rerankerScore") or d.get("@search.score", 0.0)) for d in docs]


def _foundry_iq_reference(query: str, reporting_period: str | None, top: int) -> list[tuple[dict, float]]:
    params = {
        "knowledgeSourceName": KNOWLEDGE_SOURCE, "kind": "searchIndex", "alwaysQuerySource": True,
        "failOnError": True, "includeReferences": True, "includeReferenceSourceData": True,
        "maxOutputDocuments": 50,
    }
    if reporting_period:
        params["filterAddOn"] = f"reporting_period eq {_q(reporting_period)}"
    body = {
        "intents": [{"type": "semantic", "search": query}],
        "retrievalReasoningEffort": {"kind": "minimal"},
        "outputMode": "extractiveData",
        "maxRuntimeInSeconds": 30,
        "maxOutputDocuments": top,
        "maxOutputSizeInTokens": 5000,
        "knowledgeSourceParams": [params],
    }
    result = _request("POST", f"knowledgebases('{KNOWLEDGE_BASE}')/retrieve", body)
    return [(ref.get("sourceData") or {}, ref.get("rerankerScore") or 0.0) for ref in result.get("references", [])]


async def _traced(purpose: str, scope: Scope, backend: str, filter: str, fetch, keep, skill: str,
                  run_id: str | None, claim_id: str | None, top: int) -> list[Evidence]:
    """Run one retrieval, drop inadmissible results, and record what was read (ids and versions, not text)."""
    _guard(purpose, scope)
    with telemetry.span("search_request", **{
            "skill.name": skill, "skill.version": SKILL_VERSION, "review.run_id": run_id, "claim.id": claim_id,
            "retrieval.purpose": purpose, "retrieval.index": scope.index, "retrieval.backend": backend,
            "retrieval.filter": filter}) as span:
        started = time.perf_counter()
        found = await asyncio.to_thread(fetch)
        kept = [_evidence(d, score) for d, score in found if keep(d)][:top]
        telemetry.record(skill, backend, started)
        span.set_attribute("retrieval.result_count", len(kept))
        span.set_attribute("retrieval.rejected_count", len(found) - len([d for d, _ in found if keep(d)]))
        span.set_attribute("retrieval.document_ids", ",".join(sorted({e.document_id for e in kept})))
        span.set_attribute("retrieval.document_versions",
                           ",".join(sorted({f"{e.document_id}@{e.document_version}" for e in kept})))
        span.set_attribute("retrieval.duration_ms", round((time.perf_counter() - started) * 1000))
        return kept


async def retrieve_reference(query: str, reporting_period: str | None = None, top: int = 5,
                             backend: str | None = None, *, sources: dict | None = None,
                             run_id: str | None = None, claim_id: str | None = None) -> list[Evidence]:
    """Evidence retrieval skill (external verification): approved, authoritative reference passages only.
    The reference index is fixed; `sources` (document_id -> version) is set by the workflow, never a model."""
    backend = backend or settings().retrieval_backend
    fetch = _foundry_iq_reference if backend == "foundry-iq" else _search_reference
    return await _traced("external_verification", REFERENCE, backend, _reference_filter(reporting_period),
                         lambda: fetch(query, reporting_period, top),
                         lambda d: admissible(d, reporting_period, sources),
                         "evidence_retrieval", run_id, claim_id, top)


async def reference_guidelines(category: str, reporting_period: str | None = None, *, sources: dict | None = None,
                               run_id: str | None = None) -> str:
    """Approved strategic positions ('strategy') or writing guidelines ('writing_guidelines') from the
    reference index, with source and version. The draft is assessed against these; it is never a source."""
    purpose = GUIDELINES[category]
    filter = f"{_reference_filter(reporting_period)} and content_category eq {_q(category)}"
    body = {"search": "*", "filter": filter, "select": ",".join(SOURCE_FIELDS), "orderby": "document_id, ordinal",
            "top": 50}
    found = await _traced(purpose, REFERENCE, "search", filter,
                          lambda: [(d, 0.0) for d in _query(REFERENCE, purpose, body)],
                          lambda d: admissible(d, reporting_period, sources), "guideline_retrieval", run_id, None, 50)
    if not found:
        raise LookupError(f"No approved '{category}' guidance in the reference index")
    return "\n\n".join(f"Source: {e.title}, version {e.document_version}, {e.section}\n{e.content}" for e in found)


async def retrieve_draft(query: str, run_id: str, draft_version: str, top: int = 3, *,
                         claim_id: str | None = None) -> list[Evidence]:
    """Draft context retrieval (internal consistency): the current review run and draft version only.
    The draft index is fixed; results from any other run are rejected even if the filter were bypassed."""
    filter = f"review_run_id eq {_q(run_id)} and document_version eq {_q(draft_version)}"
    body = {"search": query, "top": top, "filter": filter, "select": ",".join(SOURCE_FIELDS + ["review_run_id"]),
            "vectorQueries": [{"kind": "text", "text": query, "fields": "content_vector", "k": 10}]}
    return await _traced("internal_consistency", DRAFT, "search", filter,
                         lambda: [(d, d.get("@search.score", 0.0)) for d in _query(DRAFT, "internal_consistency", body)],
                         lambda d: d.get("review_run_id") == run_id and d.get("document_version") == draft_version,
                         "draft_context_retrieval", run_id, claim_id, top)
