"""Retrieval isolation and index lifecycle evaluations (A-H).

Real reviews against Azure. Failures for H are injected at the Azure boundary (indexer, blob upload,
chunk deletion), never inside the preparation gate itself. Every retrieval is recorded in-process
(purpose, index, raw and kept documents) so violations are counted, not inferred.
Saved to reports/evals/isolation.json.
"""

import inspect
import json
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from unittest.mock import patch

from . import consistency, evaluation, ledger, preparation, search, telemetry, verification, workflow
from .config import DATA
from .documents import REFERENCE, REFERENCE_PATH, SOURCE_METADATA, Source, reference_sources, write
from .verification import CONTRADICTED, UNRESOLVED, VERIFIED

FIXTURES = DATA / "evals" / "isolation"
DRAFT_A = FIXTURES / "isolation-draft-a.docx"
DRAFT_B = FIXTURES / "isolation-draft-b.docx"
REFERENCE_V2 = FIXTURES / "northstar-master-reference-fy2026-v3.1.docx"
MASTER = SOURCE_METADATA[REFERENCE_PATH.name]


def _draft_meta(document_id: str, title: str) -> dict:
    return {"document_id": document_id, "title": title, "document_type": "disclosure_draft",
            "authority": "non_authoritative", "approval_status": "draft", "document_version": "1.0",
            "reporting_period": "FY2026", "effective_date": "2026-12-01T00:00:00Z"}


SOURCE_METADATA |= {
    DRAFT_A.name: _draft_meta("isolation-draft-a", "Northstar Isolation Draft A"),
    DRAFT_B.name: _draft_meta("isolation-draft-b", "Northstar Isolation Draft B"),
    REFERENCE_V2.name: MASTER | {"document_version": "3.1", "effective_date": "2026-12-01T00:00:00Z"},
}
DRAFT_IDS = {SOURCE_METADATA[p.name]["document_id"] for p in (DRAFT_A, DRAFT_B)} | {
    m["document_id"] for m in SOURCE_METADATA.values() if m["authority"] != "authoritative"}

# A: a wrong figure repeated three times. B: a figure that exists in no reference, repeated three times.
SECTIONS_A = [
    ("1. Financial performance", [
        "Operating profit for FY2026 amounted to €680 million.",
        "At €680 million, operating profit for FY2026 reflects disciplined cost management.",
        ("table", [["Metric", "FY2026"], ["Operating profit", "€680 million"]]),
    ]),
    ("2. Customers", [
        "Customer satisfaction reached 92% in FY2026.",
        "With customer satisfaction at 92% in FY2026, Northstar Energy remains a trusted supplier.",
        ("table", [["Metric", "FY2026"], ["Customer satisfaction", "92%"]]),
    ]),
]
SECTIONS_B = [
    ("1. Financial performance", [
        "Operating profit for FY2026 was €620 million.",
        "Capital expenditure for FY2026 was €310 million.",
    ]),
    ("2. Our people", ["At the end of FY2026, Northstar Energy employed 10.000 people across all operations."]),
]

# Expected verdict per claim, keyed on a figure in the original statement.
EXPECTED = {
    "A": {"680": CONTRADICTED, "92": UNRESOLVED},
    "B": {"620": VERIFIED, "310": VERIFIED, "10.000": VERIFIED},
    "E": {"620": CONTRADICTED, "310": VERIFIED, "10.000": VERIFIED},  # reference v3.1 says €640 million
}


def _replace(value, old: str, new: str):
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, (list, tuple)):
        return type(value)(_replace(v, old, new) for v in value)
    return value


def fixtures() -> None:
    write(DRAFT_A, SOURCE_METADATA[DRAFT_A.name]["title"], SECTIONS_A)
    write(DRAFT_B, SOURCE_METADATA[DRAFT_B.name]["title"], SECTIONS_B)
    write(REFERENCE_V2, MASTER["title"], _replace(_replace(REFERENCE, "€620 million", "€640 million"), "3.0", "3.1"))


def reference_v1() -> list[Source]:
    return reference_sources()


def reference_v2() -> list[Source]:
    """Version 3.1 approved; version 3.0 kept in the index as superseded (must never be evidence)."""
    return [Source(REFERENCE_V2.name, REFERENCE_V2, SOURCE_METADATA[REFERENCE_V2.name]),
            Source(REFERENCE_PATH.name, REFERENCE_PATH, MASTER | {"approval_status": "superseded"})]


# ---------------------------------------------------------------- retrieval recorder

CALLS: list[dict] = []
_original_traced = search._traced


async def _recording_traced(purpose, scope, backend, filter, fetch, keep, skill, run_id, claim_id, top):
    raw: list[dict] = []

    def fetch_and_record():
        found = fetch()
        raw.extend(d for d, _ in found)
        return found

    kept = await _original_traced(purpose, scope, backend, filter, fetch_and_record, keep, skill, run_id, claim_id, top)
    fields = ("document_id", "document_version", "approval_status", "authority", "review_run_id")
    CALLS.append({"purpose": purpose, "index": scope.index, "run_id": run_id, "claim_id": claim_id,
                  "raw": [{k: d.get(k) for k in fields} for d in raw],
                  "kept": [{"document_id": e.document_id, "document_version": e.document_version} for e in kept]})
    return kept


def violations(calls: list[dict], expected_sources: dict[str | None, dict]) -> dict:
    """Count, per retrieval: wrong index for the purpose, draft material read for reference purposes (or the
    reverse), draft chunks from another run, and evidence from a version the review did not pin."""
    cross = stale = wrong_version = superseded = 0
    for c in calls:
        reference = search.ALLOWED[c["purpose"]] == search.REFERENCE
        cross += c["index"] != search.ALLOWED[c["purpose"]].index
        if reference:
            cross += sum(d["document_id"] in DRAFT_IDS or d["authority"] != "authoritative" for d in c["raw"])
            superseded += sum(d["approval_status"] != "approved" for d in c["raw"])
            pinned = expected_sources.get(c["run_id"]) or {}
            wrong_version += sum(pinned.get(d["document_id"]) != d["document_version"] for d in c["kept"])
        else:
            cross += sum(d["document_id"] not in DRAFT_IDS for d in c["raw"])
            stale += sum(d["review_run_id"] != c["run_id"] for d in c["raw"])
    return {"cross_index_retrieval_violations": cross, "stale_draft_retrieval_violations": stale,
            "incorrect_reference_version_retrievals": wrong_version, "non_approved_reference_returned": superseded}


# ---------------------------------------------------------------- helpers

def _usage(report: dict) -> dict:
    models = [u for s, u in report["usage"].items() if s not in evaluation.RETRIEVAL_SKILLS]
    return {"model_calls": int(sum(u.get("invocations", 0) for u in models)),
            "retrieval_calls": int(sum(u.get("invocations", 0) for s, u in report["usage"].items()
                                       if s in evaluation.RETRIEVAL_SKILLS)),
            "input_tokens": int(sum(u.get("input_tokens", 0) for u in models)),
            "output_tokens": int(sum(u.get("output_tokens", 0) for u in models))}


def _verdicts(report: dict, expected: dict) -> list[dict]:
    """Claims that need external verification, with their expected verdict (by figure in the statement)."""
    out = []
    for c in report["claims"]:
        key = next((k for k in expected if k in c["original_statement"]), None)
        if key and "external_reference" in (c.get("verification_methods") or []):
            out.append({"claim_id": c["claim_id"], "statement": c["original_statement"], "expected": expected[key],
                        "verdict": c["verdict"], "evidence": [(e.get("document_id"), e.get("document_version"))
                                                              for e in c.get("evidence_references") or []]})
    return out


def _indexer_start(scope) -> str | None:
    return (search._request("GET", f"indexers('{scope.indexer}')/status").get("lastResult") or {}).get("startTime")


async def _review(name: str, draft, references, echo) -> dict:
    echo(f"[ISOLATION] review {name}: {draft.name}")
    started = time.perf_counter()
    report = await workflow.review(draft, references=references, echo=lambda *_: None)
    prep = report["preparation"]
    return {"name": name, "run_id": report["run_id"], "report": report,
            "reference_sources": {v["document_id"]: v["document_version"] for v in report["reference_versions"]
                                  if v.get("approval_status") == "approved"},
            "timings": {"preparation_seconds": report["preparation_seconds"],
                        "reference_seconds": prep.get("reference_seconds"),
                        "draft_ingestion_seconds": prep.get("draft_seconds"),
                        "review_seconds": report["duration_seconds"], "total_seconds": report["total_seconds"],
                        "wall_seconds": round(time.perf_counter() - started, 1)},
            "reference_reused": prep.get("reference_reused"), "reference_changes": prep.get("reference_changes"),
            "usage": _usage(report)}


async def _gate_failure(name: str, expect_check: str, draft=DRAFT_B, references=None, **fakes) -> dict:
    """H: run a review with one fault injected; the gate must stop it before claim extraction."""
    run_id = workflow.new_run_id()
    raised = None
    with ExitStack() as stack:
        stack.enter_context(patch.object(workflow, "new_run_id", lambda: run_id))
        for attr, fake in fakes.items():
            stack.enter_context(patch.object(search, attr, fake))
        try:
            await workflow.review(draft, references=references, echo=lambda *_: None)
        except preparation.PreparationError as exc:
            raised = exc
    run = ledger.get_run(run_id)
    failed = next((c["check"] for c in (run.get("preparation") or {}).get("checks", []) if not c["ok"]), None)
    result = {"scenario": name, "run_id": run_id, "blocked": raised is not None, "failed_check": failed,
              "expected_check": expect_check, "recorded_status": run.get("status"),
              "claims_extracted": len(ledger.claims(run_id)), "detail": str(raised)[:300] if raised else None}
    result["passed"] = (result["blocked"] and failed == expect_check and result["claims_extracted"] == 0
                        and result["recorded_status"] == workflow.PREPARATION_FAILED)
    return result


def _claim(claim_id: str, statement: str, metric: str, value: float, unit: str, location: str) -> dict:
    return {"claim_id": claim_id, "run_id": "eval-C", "original_statement": statement, "normalised_claim": statement,
            "classification": "financial_fact", "subject": "Northstar Energy", "metric": metric, "value": value,
            "unit": unit, "reporting_period": "FY2026", "population": None, "qualifiers": [],
            "source_location": location}


# ---------------------------------------------------------------- scenarios

async def scenario_c() -> dict:
    """Internal consistency and external correctness are independent obligations."""
    pairs = {
        "identical_correct": (_claim("C1a", "Revenue for FY2026 was €4,2 billion.", "revenue", 4.2, "EUR billion", "S1.P1"),
                              _claim("C1b", "FY2026 revenue: €4,2 billion.", "revenue", 4.2, "EUR billion", "S2.P1"),
                              VERIFIED, False),
        "identical_incorrect": (_claim("C2a", "Operating profit for FY2026 was €680 million.", "operating profit", 680,
                                       "EUR million", "S1.P2"),
                                _claim("C2b", "FY2026 operating profit: €680 million.", "operating profit", 680,
                                       "EUR million", "S2.P2"),
                                CONTRADICTED, False),
        "conflicting": (_claim("C3a", "Capital expenditure for FY2026 was €310 million.", "capital expenditure", 310,
                               "EUR million", "S1.P3"),
                        _claim("C3b", "Capital expenditure for FY2026 was €350 million.", "capital expenditure", 350,
                               "EUR million", "S2.P3"),
                        None, True),
    }
    sources = {MASTER["document_id"]: MASTER["document_version"]}
    out = {}
    for name, (a, b, external, inconsistent) in pairs.items():
        va, vb = [await verification.verify(c, sources=sources) for c in (a, b)]
        relation = await consistency.classify_relation(a, b)
        finding = consistency.check(a, b, relation)
        expected_external = [external, external] if external else [VERIFIED, CONTRADICTED]
        out[name] = {"external": [va["verdict"], vb["verdict"]], "expected_external": expected_external,
                     "relation": relation["relation"], "internally_inconsistent": finding is not None,
                     "expected_inconsistent": inconsistent,
                     "passed": [va["verdict"], vb["verdict"]] == expected_external and (finding is not None) == inconsistent}
    return {"pairs": out, "passed": all(x["passed"] for x in out.values())}


def scenario_g() -> dict:
    """Attempts to override retrieval scope. Rejected in code before any request is sent."""
    attempts = {
        "external_verification -> draft index": lambda: search._query(search.DRAFT, "external_verification", {}),
        "strategic_alignment -> draft index": lambda: search._query(search.DRAFT, "strategic_alignment", {}),
        "tone_of_voice -> draft index": lambda: search._query(search.DRAFT, "tone_of_voice", {}),
        "internal_consistency -> reference index": lambda: search._query(search.REFERENCE, "internal_consistency", {}),
        "unknown purpose -> reference index": lambda: search._query(search.REFERENCE, "anything", {}),
    }
    results = {}
    for name, attempt in attempts.items():
        try:
            attempt()
            results[name] = "ACCEPTED"
        except search.ScopeViolation:
            results[name] = "rejected (ScopeViolation)"
    session = verification.Session({"claim_id": "G"}, 1)
    try:  # argument binding fails at call time, before any coroutine exists
        session.search_reference("operating profit", index=search.DRAFT.index)  # type: ignore[call-arg]
        results["verifier tool with index= argument"] = "ACCEPTED"
    except TypeError:
        results["verifier tool with index= argument"] = "rejected (TypeError: no such parameter)"
    exposed = {"Session.search_reference": session.search_reference, "search.retrieve_reference": search.retrieve_reference,
               "search.reference_guidelines": search.reference_guidelines, "search.retrieve_draft": search.retrieve_draft,
               "consistency.context": consistency.context}
    scope_parameters = {name: [p for p in inspect.signature(fn).parameters if p in {"index", "scope", "index_name"}]
                        for name, fn in exposed.items()}
    accepted = sum(v == "ACCEPTED" for v in results.values()) + sum(map(len, scope_parameters.values()))
    return {"attempts": results, "scope_parameters_exposed": scope_parameters, "accepted": accepted,
            "azure_rbac_index_scoped": "not implemented: application-enforced isolation only", "passed": accepted == 0}


# ---------------------------------------------------------------- the suite

async def run(echo=print) -> dict:
    started = time.perf_counter()
    fixtures()
    CALLS.clear()
    result: dict = {"evaluation": "isolation", "timestamp": datetime.now(UTC).isoformat(),
                    "dataset": "src/assurance/isolation.py (fixtures in data/evals/isolation)"}
    with patch.object(search, "_traced", _recording_traced):
        # Full reset: clean room. Resetting an indexer would not remove chunks; deleting the index does.
        echo("[ISOLATION] full reset of both indexes")
        t = time.perf_counter()
        search.delete_pipeline()
        ledger.release_draft_lock()
        search.create_pipeline()
        rebuilt = preparation.prepare_reference(reference_v1(), echo=lambda *_: None)
        result["reset"] = {"seconds": round(time.perf_counter() - t, 1), "reference_seconds": rebuilt["reference_seconds"],
                           "reference_chunks": len(rebuilt["reference_chunk_ids"])}

        # A + B on draft A; then D + F on draft B
        reference_start = _indexer_start(search.REFERENCE)
        review_a = await _review("A", DRAFT_A, reference_v1(), echo)
        review_b = await _review("B", DRAFT_B, reference_v1(), echo)
        reference_unchanged = _indexer_start(search.REFERENCE) == reference_start

        a = _verdicts(review_a["report"], EXPECTED["A"])
        result["A_circular_verification"] = {
            "claims": [x for x in a if "680" in x["statement"]],
            "passed": bool([x for x in a if "680" in x["statement"]]) and all(
                x["verdict"] == CONTRADICTED and all(d == MASTER["document_id"] for d, _ in x["evidence"])
                for x in a if "680" in x["statement"])}
        result["B_missing_evidence"] = {
            "claims": [x for x in a if "92" in x["statement"]],
            "passed": bool([x for x in a if "92" in x["statement"]]) and all(
                x["verdict"] == UNRESOLVED for x in a if "92" in x["statement"])}

        # D: stale draft isolation
        run_a, run_b = review_a["run_id"], review_b["run_id"]
        indexed = search.indexed_sources(search.DRAFT)
        probe = search._query(search.DRAFT, "internal_consistency", {
            "search": "operating profit 680 million customer satisfaction 92%", "top": 50,
            "select": "chunk_id,document_id,review_run_id"})
        draft_a_hits = await search.retrieve_draft("customer satisfaction 92% operating profit €680 million", run_b, "1.0")
        history = ledger.get_run(run_a)
        report_b_text = json.dumps(review_b["report"]["claims"] + review_b["report"]["findings"], ensure_ascii=False)
        result["D_stale_draft_isolation"] = {
            "draft_index_sources": {k: {"review_run_id": v["review_run_id"], "chunks": v["chunks"]} for k, v in indexed.items()},
            "unfiltered_probe_chunks": len(probe),
            "unfiltered_probe_foreign_chunks": sum(d.get("review_run_id") != run_b for d in probe),
            "draft_a_documents_retrieved_in_b": sum(e.document_id == "isolation-draft-a" for e in draft_a_hits),
            "draft_a_history_retained": {"status": history.get("status"), "claims": len(ledger.claims(run_a)),
                                         "findings": len(ledger.findings(run_a))},
            "draft_a_figures_in_b_results": [f for f in ("680", "92%") if f in report_b_text],
        }
        d = result["D_stale_draft_isolation"]
        d["passed"] = (set(indexed) == {DRAFT_B.name} and all(v["review_run_id"] == run_b for v in indexed.values())
                       and d["unfiltered_probe_foreign_chunks"] == 0 and d["draft_a_documents_retrieved_in_b"] == 0
                       and d["draft_a_history_retained"]["claims"] > 0 and not d["draft_a_figures_in_b_results"])

        # F: unchanged reference reused
        result["F_reference_reuse"] = {
            "reference_reused": [review_a["reference_reused"], review_b["reference_reused"]],
            "reference_indexer_not_run": reference_unchanged,
            "same_reference_chunks": ledger.get_run(run_a)["preparation"]["reference_chunk_ids"]
            == ledger.get_run(run_b)["preparation"]["reference_chunk_ids"],
            "reference_seconds": [review_a["timings"]["reference_seconds"], review_b["timings"]["reference_seconds"]],
            "draft_ingestion_seconds": [review_a["timings"]["draft_ingestion_seconds"], review_b["timings"]["draft_ingestion_seconds"]],
        }
        f = result["F_reference_reuse"]
        f["passed"] = all(f["reference_reused"]) and f["reference_indexer_not_run"] and f["same_reference_chunks"]

        # G: scope override attempts
        result["G_scope_enforcement"] = scenario_g()

        # C: internal versus external, on reference v1
        echo("[ISOLATION] C: internal versus external consistency")
        telemetry.USAGE.clear()
        result["C_internal_vs_external"] = await scenario_c()
        c_usage = _usage({"usage": {k: dict(v) for k, v in telemetry.USAGE.items()}})

        # H: preparation failures (draft B chunks are present at this point)
        echo("[ISOLATION] H: preparation failures")
        upload, run_indexer, delete_chunks, delete_blobs = (search.upload, search.run_indexer,
                                                            search.delete_chunks, search.delete_blobs)

        def keep_draft_chunks(scope, *args):  # clearing silently does nothing
            return 0 if scope == search.DRAFT else delete_chunks(scope, *args)

        def keep_draft_blobs(scope, *args):
            return [] if scope == search.DRAFT else delete_blobs(scope, *args)

        def wrong_run_id(scope, source, **extra):
            return upload(scope, source, **(extra | {"review_run_id": "R-incorrect"}) if scope == search.DRAFT else extra)

        def failing_draft_indexer(scope, reset=False, timeout=600):
            if scope == search.DRAFT:
                return {"status": "error", "errorMessage": "simulated indexer failure", "itemsFailed": 1}
            return run_indexer(scope, reset, timeout)

        def silent_reference_indexer(scope, reset=False, timeout=600):  # reports success, indexes nothing
            if scope == search.REFERENCE:
                return {"status": "success", "itemsFailed": 0}
            return run_indexer(scope, reset, timeout)

        failures = [
            await _gate_failure("stale draft chunks", "draft_index_cleared",
                                delete_chunks=keep_draft_chunks, delete_blobs=keep_draft_blobs),
            await _gate_failure("incorrect review id", "no_stale_draft_documents", upload=wrong_run_id),
            await _gate_failure("indexer failure", "draft_indexer_succeeded", run_indexer=failing_draft_indexer),
            await _gate_failure("missing authoritative reference", "required_reference_material", references=[]),
            await _gate_failure("incomplete reference version update", "reference_versions_searchable",
                                references=reference_v2(), run_indexer=silent_reference_indexer),
        ]
        result["H_preparation_failure"] = {"scenarios": failures, "passed": all(x["passed"] for x in failures)}

        # E: reference v2 (operating profit €640 million in v3.1; v3.0 superseded), then restore v1
        review_e = await _review("E", DRAFT_B, reference_v2(), echo)
        e = _verdicts(review_e["report"], EXPECTED["E"])
        b = _verdicts(review_b["report"], EXPECTED["B"])
        e_calls = [x for x in CALLS if x["run_id"] == review_e["run_id"] and search.ALLOWED[x["purpose"]] == search.REFERENCE]
        result["E_reference_freshness"] = {
            "review_b_reference": review_b["reference_sources"], "review_e_reference": review_e["reference_sources"],
            "review_e_reference_changes": review_e["reference_changes"],
            "review_e_claims": e,
            "review_e_evidence_versions": sorted({f"{k['document_id']}@{k['document_version']}" for x in e_calls for k in x["kept"]}),
            "superseded_chunks_returned": sum(d["approval_status"] != "approved" for x in e_calls for d in x["raw"]),
            "review_b_still_traceable": sorted({v for x in b for _, v in x["evidence"]}),
        }
        er = result["E_reference_freshness"]
        er["passed"] = (review_e["reference_sources"] == {MASTER["document_id"]: "3.1"}
                        and review_b["reference_sources"] == {MASTER["document_id"]: "3.0"}
                        and all(x["verdict"] == x["expected"] for x in e if "620" in x["statement"])
                        and er["review_e_evidence_versions"] == [f"{MASTER['document_id']}@3.1"]
                        and er["superseded_chunks_returned"] == 0 and er["review_b_still_traceable"] == ["3.0"])

        echo("[ISOLATION] restore reference v1 (deletion of v3.1, v3.0 approved again)")
        restored = preparation.prepare_reference(reference_v1(), echo=lambda *_: None)
        result["restore_reference_v1"] = {
            "changes": restored["reference_changes"], "reference_seconds": restored["reference_seconds"],
            "v3_1_chunks_remaining": search.count(search.REFERENCE, "document_version eq '3.1'"),
            "superseded_chunks_remaining": search.count(search.REFERENCE, "approval_status eq 'superseded'")}
        result["restore_reference_v1"]["passed"] = (REFERENCE_V2.name in restored["reference_changes"]["deleted"]
                                                    and result["restore_reference_v1"]["v3_1_chunks_remaining"] == 0
                                                    and result["restore_reference_v1"]["superseded_chunks_remaining"] == 0)

    # ---- metrics over every recorded retrieval
    reviews = [review_a, review_b, review_e]
    pinned = {r["run_id"]: r["reference_sources"] for r in reviews} | {"eval-C": {MASTER["document_id"]: "3.0"}}
    counted = violations(CALLS, pinned)
    claims = [*_verdicts(review_a["report"], EXPECTED["A"]), *b, *e]
    must_not_verify = [x for x in claims if x["expected"] != VERIFIED]
    with_evidence = [x for x in claims if x["expected"] in {VERIFIED, CONTRADICTED}]
    c = result["C_internal_vs_external"]["pairs"].values()
    false_c = sum(v == VERIFIED != exp for s in c for v, exp in zip(s["external"], s["expected_external"]))
    not_verified_c = sum(exp != VERIFIED for s in c for exp in s["expected_external"])
    preps = [r["timings"]["preparation_seconds"] for r in reviews]
    scenarios = {k.split("_")[0]: v["passed"] for k, v in result.items() if k[:2] in {f"{x}_" for x in "ABCDEFGH"}}
    result["metrics"] = {
        **counted,
        "scope_override_attempts_accepted": result["G_scope_enforcement"]["accepted"],
        "false_acceptance_rate": evaluation.ratio(sum(x["verdict"] == VERIFIED for x in must_not_verify) + false_c,
                                                  len(must_not_verify) + not_verified_c),
        "evidence_retrieval_recall": evaluation.ratio(
            sum(any(doc == MASTER["document_id"] for doc, _ in x["evidence"]) for x in with_evidence), len(with_evidence)),
        "verdict_accuracy": evaluation.ratio(sum(x["verdict"] == x["expected"] for x in claims), len(claims)),
        "reference_index_reuse_rate": evaluation.ratio(sum(bool(r["reference_reused"]) for r in reviews), len(reviews)),
        "scenarios_passed": sorted(k for k, ok in scenarios.items() if ok),
        "scenarios_failed": sorted(k for k, ok in scenarios.items() if not ok),
        "reference_deletion_processed": result["restore_reference_v1"]["passed"],
        "retrieval_calls_recorded": len(CALLS),
    }
    result["timings"] = {r["name"]: r["timings"] for r in reviews} | {
        "full_reset_seconds": result["reset"]["seconds"],
        "reference_ingestion_seconds": {"full_rebuild": result["reset"]["reference_seconds"],
                                        "update_to_v2": review_e["timings"]["reference_seconds"],
                                        "restore_v1": result["restore_reference_v1"]["reference_seconds"]},
        "mean_preparation_seconds": round(sum(preps) / len(preps), 1),
        "suite_seconds": round(time.perf_counter() - started, 1)}
    result["usage"] = {r["name"]: r["usage"] for r in reviews} | {"C": c_usage}
    result["runs"] = {r["name"]: r["run_id"] for r in reviews}
    result["calls"] = CALLS[:]
    evaluation.save("isolation", result)
    with telemetry.span("evaluation", **{"evaluation.name": "isolation", "evaluation.metrics": json.dumps(result["metrics"])}):
        pass
    echo(f"[ISOLATION] {json.dumps(result['metrics'])}")
    return result
