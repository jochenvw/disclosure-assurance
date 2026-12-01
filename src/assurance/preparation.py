"""Deterministic preparation gate. Runs before any review stage; no model decides whether indexes are ready.

Reference index (persistent): discover the approved reference set, detect added, modified and deleted
sources by fingerprint, ingest only what changed, then validate that exactly those versions are searchable.
Draft index (per review): take the lock, delete every chunk and blob, ingest the new draft tagged with the
review run id, then validate that every chunk belongs to this run and draft version.
Any failed check stops the review and is recorded in the ledger.
"""

import time

from . import search, telemetry
from .documents import REQUIRED_REFERENCES, Source, parse, reference_sources
from .search import DRAFT, REFERENCE

READY, NOT_READY = "Ready", "Not ready"
GUIDELINE_CATEGORIES = set(search.GUIDELINES)


class PreparationError(RuntimeError):
    def __init__(self, record: dict):
        failed = record["checks"][-1]
        super().__init__(f"preparation gate failed at '{failed['check']}': {failed['detail']}")
        self.record = record


class Gate:
    """Ordered mandatory checks; the first failure stops preparation."""

    def __init__(self, echo=print):
        self.record: dict = {"checks": [], "outcome": NOT_READY}
        self.echo = echo

    def require(self, check: str, ok: bool, detail="") -> None:
        self.record["checks"].append({"check": check, "ok": bool(ok), "detail": str(detail)[:500]})
        self.echo(f"[PREPARE] {check}: {'ok' if ok else 'FAILED'}{f' ({detail})' if detail and not ok else ''}")
        if not ok:
            raise PreparationError(self.record)


def _settle(read, ready, timeout: float = 30):
    """Search is near-real-time: re-read until the expected state is visible or the timeout passes."""
    deadline = time.time() + timeout
    while True:
        value = read()
        if ready(value) or time.time() > deadline:
            return value
        time.sleep(3)


def _indexer_ok(result: dict) -> bool:
    return result.get("status") == "success" and not result.get("itemsFailed")


# ---------------------------------------------------------------- reference index

def _reference(gate: Gate, sources: list[Source]) -> dict:
    started = time.perf_counter()
    with telemetry.span("reference_version_discovery") as span:
        desired = {s.blob: s for s in sources}
        fingerprints = {blob: s.fingerprint for blob, s in desired.items()}
        approved = [s.metadata for s in sources
                    if s.metadata.get("authority") == "authoritative" and s.metadata.get("approval_status") == "approved"]
        versions = {m["document_id"]: m["document_version"] for m in approved}
        span.set_attribute("reference.versions", ",".join(f"{d}@{v}" for d, v in sorted(versions.items())))
    gate.require("required_reference_material", REQUIRED_REFERENCES <= versions.keys(),
                 f"missing approved: {sorted(REQUIRED_REFERENCES - versions.keys())}")
    gate.require("one_approved_version_per_document", len(versions) == len(approved),
                 "two approved versions of the same document")

    with telemetry.span("reference_change_detection") as span:
        indexed = search.indexed_sources(REFERENCE)
        blobs = search.blob_names(REFERENCE)
        changes = {
            "added": sorted(b for b in desired if b not in indexed),
            "modified": sorted(b for b in desired if b in indexed and indexed[b]["fingerprint"] != fingerprints[b]),
            "deleted": sorted(b for b in set(indexed) | set(blobs) if b not in desired),
        }
        for kind, names in changes.items():
            span.set_attribute(f"reference.{kind}", len(names))

    reused = not any(changes.values())
    ingestion = None
    if reused:
        with telemetry.span("reference_index_reuse", **{"reference.chunks": sum(v["chunks"] for v in indexed.values())}):
            pass
    else:
        with telemetry.span("reference_index_rebuild", **{f"reference.{k}": len(v) for k, v in changes.items()}) as span:
            stale = changes["modified"] + changes["deleted"]
            removed = search.delete_chunks(REFERENCE, search.source_filter(stale)) if stale else 0
            search.delete_blobs(REFERENCE, [b for b in changes["deleted"] if b in blobs])
            for blob in changes["added"] + changes["modified"]:
                search.upload(REFERENCE, desired[blob])
            if changes["added"] or changes["modified"]:
                ingestion = search.run_indexer(REFERENCE)
            span.set_attribute("reference.chunks_removed", removed)
        if ingestion is not None:
            gate.require("reference_indexer_succeeded", _indexer_ok(ingestion),
                         f"{ingestion.get('status')}: {ingestion.get('errorMessage') or ingestion.get('errors')}")

    with telemetry.span("index_readiness_validation", **{"retrieval.index": REFERENCE.index}):
        snapshot = lambda s: {b: v["fingerprint"] for b, v in s.items()}  # noqa: E731
        indexed = _settle(lambda: search.indexed_sources(REFERENCE), lambda s: snapshot(s) == fingerprints)
    gate.require("reference_versions_searchable", snapshot(indexed) == fingerprints,
                 f"expected {sorted(fingerprints)}, indexed {sorted(snapshot(indexed))}")
    categories = [c for b, v in indexed.items() if desired[b].metadata.get("approval_status") == "approved"
                  for c in v["categories"]]
    gate.require("reference_metadata_enriched", all(categories) and GUIDELINE_CATEGORIES <= set(categories),
                 f"categories: {sorted(set(map(str, categories)))}")
    return {
        "reference_versions": [{"document_id": s.metadata["document_id"], "document_version": s.metadata["document_version"],
                                "approval_status": s.metadata.get("approval_status"), "blob": s.blob,
                                "fingerprint": fingerprints[s.blob][:16]} for s in sources],
        "reference_sources": versions,
        "reference_reused": reused,
        "reference_changes": changes,
        "reference_chunk_ids": sorted(i for v in indexed.values() for i in v["chunk_ids"]),
        "reference_ingestion": ingestion and {k: ingestion.get(k) for k in ("status", "itemsProcessed", "itemsFailed")},
        "reference_seconds": round(time.perf_counter() - started, 1),
    }


def prepare_reference(sources: list[Source] | None = None, echo=print) -> dict:
    """Reference index only (used by `assurance ingest` and `assurance reset`)."""
    gate = Gate(echo)
    with telemetry.span("index_preparation", **{"preparation.scope": "reference"}):
        gate.record |= _reference(gate, reference_sources() if sources is None else sources)
    gate.record["outcome"] = READY
    return gate.record


# ---------------------------------------------------------------- draft index

def _draft(gate: Gate, run_id: str, draft: Source, resume: bool) -> dict:
    from . import ledger

    started = time.perf_counter()
    holder = ledger.acquire_draft_lock(run_id)
    gate.require("no_other_active_review", holder is None, f"draft index in use by {holder}")
    version, fingerprint = draft.metadata["document_version"], draft.fingerprint
    if not resume:
        with telemetry.span("draft_index_clearing", **{"retrieval.index": DRAFT.index}) as span:
            removed, blobs = search.delete_chunks(DRAFT), search.delete_blobs(DRAFT)
            remaining = _settle(lambda: search.count(DRAFT), lambda n: n == 0)
            span.set_attribute("draft.chunks_removed", removed)
            span.set_attribute("draft.blobs_removed", len(blobs))
        gate.require("draft_index_cleared", remaining == 0, f"{remaining} chunk(s) remain")
        with telemetry.span("draft_ingestion", **{"review.run_id": run_id, "draft.version": version}):
            search.upload(DRAFT, draft, review_run_id=run_id)
            ingestion = search.run_indexer(DRAFT, reset=True)
        gate.require("draft_indexer_succeeded", _indexer_ok(ingestion),
                     f"{ingestion.get('status')}: {ingestion.get('errorMessage') or ingestion.get('errors')}")

    with telemetry.span("index_readiness_validation", **{"retrieval.index": DRAFT.index, "review.run_id": run_id}):
        current = lambda s: draft.blob in s and s[draft.blob]["review_run_id"] == run_id  # noqa: E731
        indexed = _settle(lambda: search.indexed_sources(DRAFT), current)
    foreign = {b: {"review_run_id": v["review_run_id"], "document_version": v["document_version"]}
               for b, v in indexed.items()
               if b != draft.blob or v["fingerprint"] != fingerprint or v["review_run_id"] != run_id
               or v["document_version"] != version}
    gate.require("no_stale_draft_documents", not foreign, f"foreign chunks: {foreign}")
    gate.require("draft_version_confirmed", current(indexed), f"draft {draft.blob} v{version} not indexed for {run_id}")
    titles = {s.title for s in parse(draft.path).sections}
    missing = titles - set(indexed[draft.blob]["sections"])
    gate.require("draft_sections_indexed", not missing, f"missing sections: {sorted(missing)}")
    return {"draft": {"document_id": draft.metadata["document_id"], "document_version": version, "blob": draft.blob,
                      "fingerprint": fingerprint[:16], "chunks": indexed[draft.blob]["chunks"]},
            "draft_seconds": round(time.perf_counter() - started, 1)}


# ---------------------------------------------------------------- the gate

def prepare(run_id: str, draft: Source, references: list[Source] | None = None, resume: bool = False,
            echo=print) -> dict:
    """Both indexes ready, or PreparationError. Infrastructure errors are failed checks too."""
    gate = Gate(echo)
    started = time.perf_counter()
    with telemetry.span("index_preparation", **{"review.run_id": run_id, "preparation.scope": "all"}) as span:
        try:
            gate.record |= _reference(gate, reference_sources() if references is None else references)
            gate.record |= _draft(gate, run_id, draft, resume)
            with telemetry.span("retrieval_scope_configuration"):
                scopes = search.scope_configuration()
            gate.require("retrieval_scopes_configured", all(scopes.values()),
                         f"misconfigured: {[k for k, ok in scopes.items() if not ok]}")
            gate.record["outcome"] = READY
        except PreparationError:
            raise
        except Exception as exc:
            gate.record["checks"].append({"check": "preparation_error", "ok": False,
                                          "detail": f"{type(exc).__name__}: {exc}"[:500]})
            echo(f"[PREPARE] preparation_error: FAILED ({type(exc).__name__}: {str(exc)[:200]})")
            raise PreparationError(gate.record) from exc
        finally:
            gate.record["preparation_seconds"] = round(time.perf_counter() - started, 1)
            span.set_attribute("preparation.outcome", gate.record["outcome"])
            span.set_attribute("preparation.failed_check",
                               next((c["check"] for c in gate.record["checks"] if not c["ok"]), ""))
            span.set_attribute("preparation.reference_reused", bool(gate.record.get("reference_reused")))
            span.set_attribute("preparation.reference_seconds", gate.record.get("reference_seconds") or 0)
            span.set_attribute("preparation.draft_seconds", gate.record.get("draft_seconds") or 0)
    return gate.record
