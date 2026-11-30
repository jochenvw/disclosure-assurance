"""Reference ingestion (blob -> indexer -> skillset -> index) and the evidence retrieval skill.

Everything is plain REST against API version 2026-10-01 so the definitions are readable
as JSON. Two retrieval backends sit behind one function, `retrieve`:
  * "foundry-iq": Foundry IQ knowledge base (minimal effort, extractive data, no answer synthesis)
  * "search":     direct Azure AI Search hybrid query (BM25 + vector + semantic ranker)
Both always apply the mandatory authority/approval filter; callers cannot remove it.
"""

import asyncio
import time
from dataclasses import asdict, dataclass
from functools import cache

import httpx
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContentSettings

from . import telemetry
from .config import settings
from .documents import DRAFT_PATH, REFERENCE_PATH, SOURCE_METADATA

API = "2026-10-01"
INDEX = "northstar-documents"
DATASOURCE = "northstar-blobs"
SKILLSET = "northstar-enrichment"
INDEXER = "northstar-indexer"
KNOWLEDGE_SOURCE = "northstar-authoritative"
KNOWLEDGE_BASE = "northstar-reference-kb"
SKILL_VERSION = "evidence-retrieval@1.0.0"

AUTHORITATIVE = "authority eq 'authoritative' and approval_status eq 'approved'"
SOURCE_FIELDS = [
    "chunk_id", "document_id", "title", "document_version", "reporting_period", "effective_date",
    "section", "ordinal", "content", "content_category", "business_entity", "source_uri", "authority",
    "approval_status",
]


@cache
def _credential() -> DefaultAzureCredential:
    return DefaultAzureCredential()


def _headers() -> dict:
    return {"Authorization": "Bearer " + _credential().get_token("https://search.azure.com/.default").token}


def _request(method: str, path: str, body: dict | None = None) -> dict:
    url = f"{settings().search_endpoint}/{path}{'&' if '?' in path else '?'}api-version={API}"
    response = httpx.request(method, url, json=body, headers=_headers(), timeout=120)
    if response.is_error:
        raise RuntimeError(f"{method} {path}: {response.status_code} {response.text}")
    return response.json() if response.content else {}


# ---------------------------------------------------------------- definitions

def index_definition() -> dict:
    s = settings()
    field = lambda name, type_="Edm.String", **kw: {"name": name, "type": type_, **kw}  # noqa: E731
    filterable = {"filterable": True, "facetable": True}
    return {
        "name": INDEX,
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


def skillset_definition(function_key: str) -> dict:
    s = settings()
    chunk = lambda name: f"/document/chunks/*/{name}"  # noqa: E731
    parent_fields = ["document_id", "title", "document_type", "authority", "approval_status",
                     "document_version", "reporting_period", "effective_date"]
    mappings = [{"name": f, "source": f"/document/{f}"} for f in parent_fields]
    mappings += [{"name": f, "source": chunk(f)} for f in
                 ["section", "ordinal", "content_category", "category_confidence", "business_entity"]]
    mappings += [
        {"name": "content", "source": chunk("text")},
        {"name": "content_vector", "source": chunk("vector")},
        {"name": "ingested_at", "source": "/document/metadata_storage_last_modified"},
        {"name": "source_uri", "source": "/document/metadata_storage_path"},
    ]
    return {
        "name": SKILLSET,
        "description": "Section chunking + Microsoft-Decision-1.1 classification (custom skill), embeddings.",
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
                "inputs": [{"name": "text", "source": "/document/content"}],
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
                "targetIndexName": INDEX,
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


# ---------------------------------------------------------------- ingestion

def upload_documents() -> list[str]:
    """Upload both DOCX files with *trusted* source metadata (authority, approval, version)."""
    service = BlobServiceClient(settings().blob_endpoint, credential=_credential())
    container = service.get_container_client("documents")
    uploaded = []
    for path in (REFERENCE_PATH, DRAFT_PATH):
        container.upload_blob(
            path.name, path.read_bytes(), overwrite=True, metadata=SOURCE_METADATA[path.name],
            content_settings=ContentSettings(
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        )
        uploaded.append(path.name)
    return uploaded


def create_pipeline() -> None:
    storage_id = _arm_id("Microsoft.Storage/storageAccounts/" + settings().storage_account)
    _request("PUT", f"indexes('{INDEX}')", index_definition())
    _request("PUT", f"datasources('{DATASOURCE}')", {
        "name": DATASOURCE, "type": "azureblob",
        "credentials": {"connectionString": f"ResourceId={storage_id};"},
        "container": {"name": "documents"},
    })
    _request("PUT", f"skillsets('{SKILLSET}')", skillset_definition(_function_key()))
    _request("PUT", f"indexers('{INDEXER}')", {
        "name": INDEXER, "dataSourceName": DATASOURCE, "skillsetName": SKILLSET, "targetIndexName": INDEX,
        "parameters": {"configuration": {"dataToExtract": "contentAndMetadata", "parsingMode": "default"}},
    })
    _request("PUT", f"knowledgesources('{KNOWLEDGE_SOURCE}')", {
        "name": KNOWLEDGE_SOURCE, "kind": "searchIndex",
        "description": "Approved, authoritative Northstar reference material only.",
        "searchIndexParameters": {
            "searchIndexName": INDEX,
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


def run_indexer(timeout: int = 600) -> dict:
    _request("POST", f"indexers('{INDEXER}')/reset")
    _request("POST", f"indexers('{INDEXER}')/run")
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(10)
        status = _request("GET", f"indexers('{INDEXER}')/status")
        last = status.get("lastResult") or {}
        if last.get("status") in {"success", "transientFailure", "error"} and last.get("endTime"):
            return last
    raise TimeoutError("Indexer did not finish in time")


def indexed_chunks() -> list[dict]:
    body = {"search": "*", "top": 100, "select": ",".join(SOURCE_FIELDS + ["document_type", "ingested_at",
                                                                          "category_confidence"]),
            "orderby": "document_id, ordinal"}
    return _request("POST", f"indexes('{INDEX}')/docs/search", body)["value"]


# ---------------------------------------------------------------- retrieval skill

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


def search(query: str, filter: str | None = None, top: int = 5, hybrid: bool = True,
           semantic: bool = True, scoring_profile: str | None = None) -> list[dict]:
    """Direct Azure AI Search query. Used by `retrieve` and by the retrieval comparison demo."""
    body = {"search": query, "top": top, "select": ",".join(SOURCE_FIELDS), "filter": filter}
    if hybrid:
        body["vectorQueries"] = [{"kind": "text", "text": query, "fields": "content_vector", "k": 20}]
    if semantic:
        body |= {"queryType": "semantic", "semanticConfiguration": "default"}
    if scoring_profile:
        body["scoringProfile"] = scoring_profile
    body = {k: v for k, v in body.items() if v is not None}
    return _request("POST", f"indexes('{INDEX}')/docs/search", body)["value"]


def _filter(reporting_period: str | None) -> str:
    return AUTHORITATIVE + (f" and reporting_period eq '{reporting_period}'" if reporting_period else "")


def _retrieve_search(query: str, reporting_period: str | None, top: int) -> list[Evidence]:
    docs = search(query, filter=_filter(reporting_period), top=top)
    return [_evidence(d, d.get("@search.rerankerScore") or d.get("@search.score", 0.0)) for d in docs]


def _retrieve_foundry_iq(query: str, reporting_period: str | None, top: int) -> list[Evidence]:
    params = {
        "knowledgeSourceName": KNOWLEDGE_SOURCE, "kind": "searchIndex", "alwaysQuerySource": True,
        "failOnError": True, "includeReferences": True, "includeReferenceSourceData": True,
        "maxOutputDocuments": 50,
    }
    if reporting_period:
        params["filterAddOn"] = f"reporting_period eq '{reporting_period}'"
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
    evidence = []
    for ref in result.get("references", []):
        data = ref.get("sourceData") or {}
        # Defence in depth: the knowledge source already filters, but never trust it blindly.
        if data.get("authority") == "authoritative" and data.get("approval_status") == "approved":
            evidence.append(_evidence(data, ref.get("rerankerScore") or 0.0))
    return evidence[:top]


async def retrieve(query: str, reporting_period: str | None = None, top: int = 5,
                   backend: str | None = None) -> list[Evidence]:
    """Evidence retrieval skill: authoritative, approved passages with source references."""
    backend = backend or settings().retrieval_backend
    with telemetry.span("search_request", **{"skill.name": "evidence_retrieval", "skill.version": SKILL_VERSION,
                                             "retrieval.backend": backend,
                                             "retrieval.reporting_period": reporting_period}) as span:
        started = time.perf_counter()
        fn = _retrieve_foundry_iq if backend == "foundry-iq" else _retrieve_search
        results = await asyncio.to_thread(fn, query, reporting_period, top)
        telemetry.record("evidence_retrieval", backend, started)
        span.set_attribute("retrieval.result_count", len(results))
        return results
