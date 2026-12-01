"""Deterministic review workflow. Plain Python decides what runs, when, and when the review is complete.

Stages: 0 preparation gate (reference + draft index readiness), 1 parse, 2 extract+classify, 3 dispatch, 4 verify (queue worker), 5 verification gate,
6 internal consistency, 7 strategy + tone, 8 language, 9 completion gate, 10 report.
"""

import asyncio
import json
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path

from . import claims as claim_skills
from . import consistency, editorial, ledger, preparation, report, search, telemetry, verification
from .config import settings
from .documents import DRAFT_PATH, REQUIRED_REFERENCES, Source, metadata, parse
from .ledger import COMPLETED, FAILED, PENDING, RUNNING, TERMINAL

EDITORIAL_STAGES = ["consistency", "strategy", "tone", "language"]
EXECUTION_COMPLETE = "Review execution complete"
PREPARATION_FAILED = "Preparation failed"


def new_run_id() -> str:
    return datetime.now(UTC).strftime("R%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def needs_verification(claim: dict) -> bool:
    return "external_reference" in claim["verification_methods"]


# ---------------------------------------------------------------- stage 4: queue worker

async def handle(message, echo=print) -> None:
    """Process one queue message. Idempotent: terminal claims are skipped; failures are retried by
    the queue (visibility timeout) until MAX_ATTEMPTS, then moved to the poison queue and marked Failed."""
    cfg, queue = settings(), ledger.queue()
    body = json.loads(message.content)
    run_id, claim_id = body["run_id"], body["claim_id"]
    claim = ledger.claim(run_id, claim_id)
    if claim.get("status") in TERMINAL:  # duplicate delivery
        await asyncio.to_thread(queue.delete_message, message)
        return
    if message.dequeue_count > cfg.max_attempts:
        ledger.save_claim(run_id, {"claim_id": claim_id, "status": FAILED, "verdict": verification.UNRESOLVED,
                                   "termination_reason": "max_attempts_exceeded"})
        await asyncio.to_thread(ledger.queue(ledger.POISON_QUEUE).send_message, message.content)
        await asyncio.to_thread(queue.delete_message, message)
        echo(f"[VERIFY] {claim_id} - FAILED (moved to poison queue)")
        return
    with telemetry.scope(run_id=run_id, stage="verification", skill="claim_verification", claim_id=claim_id), \
            telemetry.span("claim_verification", context=telemetry.context_from(body.get("trace", {})), **{
            "review.run_id": run_id, "claim.id": claim_id, "gen_ai.agent.name": "claim-verifier",
            "skill.name": "claim_verification", "skill.version": verification.VERIFICATION_VERSION,
            "queue.dequeue_count": message.dequeue_count}) as span:
        ledger.save_claim(run_id, {"claim_id": claim_id, "status": RUNNING, "attempt_count": message.dequeue_count,
                                   "trace_id": telemetry.current_trace_id()})
        sources = ledger.get_run(run_id).get("reference_sources")
        result = await verification.verify(claim, echo=echo, sources=sources)
        if result["termination_reason"] == "agent_error":  # infrastructure/model error: let the queue retry
            span.set_attribute("error.type", "agent_error")
            ledger.save_claim(run_id, {"claim_id": claim_id, "status": PENDING,
                                       "verification_explanation": result["verification_explanation"]})
            await asyncio.to_thread(queue.update_message, message, visibility_timeout=5)
            echo(f"[VERIFY] {claim_id} - ERROR, will retry ({result['verification_explanation'][:80]})")
            return
        with telemetry.span("final_verdict", **{"claim.verdict": result["verdict"],
                                                "verification.termination_reason": result["termination_reason"]}):
            span.set_attribute("claim.verdict", result["verdict"])
            span.set_attribute("verification.iterations", result["retrieval_iterations"])
            ledger.save_claim(run_id, {**result, "status": COMPLETED, "trace_id": telemetry.current_trace_id(),
                                       "model_deployment": f"{cfg.chat_deployment}+{cfg.decision_deployment}",
                                       "skill_version": verification.VERIFICATION_VERSION})
    await asyncio.to_thread(queue.delete_message, message)
    echo(f"[VERIFY] {claim_id} - {result['verdict'].upper()} "
         f"({result['retrieval_iterations']} iteration(s), {result['termination_reason']})")


async def drain(concurrency: int = 4, echo=print) -> None:
    """Local worker: receive until the queue is empty, processing up to `concurrency` claims at a time."""
    queue = ledger.queue()
    visibility = settings().max_claim_seconds + 60
    while True:
        batch = await asyncio.to_thread(
            lambda: list(queue.receive_messages(max_messages=concurrency, visibility_timeout=visibility)))
        if not batch:
            # Messages scheduled for retry become visible again after a few seconds.
            await asyncio.sleep(6)
            batch = await asyncio.to_thread(
                lambda: list(queue.receive_messages(max_messages=concurrency, visibility_timeout=visibility)))
            if not batch:
                return
        await asyncio.gather(*(handle(m, echo) for m in batch))


# ---------------------------------------------------------------- completion gate (deterministic)

def completion_gate(claims: list[dict], stages: dict) -> dict:
    """Reconcile expected work against completed work. No model is involved."""
    expected = [c for c in claims if needs_verification(c)]
    status = lambda s: [c["claim_id"] for c in expected if c.get("status") == s]  # noqa: E731
    outstanding = [c["claim_id"] for c in expected if c.get("status") not in TERMINAL]
    verdicts = {v: [c["claim_id"] for c in expected if c.get("verdict") == v]
                for v in (verification.VERIFIED, verification.CONTRADICTED, verification.UNRESOLVED)}
    missing_stages = [s for s in EDITORIAL_STAGES if stages.get(s) != COMPLETED]
    complete = not outstanding and not status(FAILED) and not missing_stages
    return {
        "execution_status": EXECUTION_COMPLETE if complete else "Review execution failed or incomplete",
        "expected_verification_tasks": len(expected),
        "completed_verification_tasks": len(status(COMPLETED)),
        "failed_verification_tasks": status(FAILED),
        "outstanding_verification_tasks": outstanding,
        "claims_verified": verdicts[verification.VERIFIED],
        "claims_contradicted": verdicts[verification.CONTRADICTED],
        "claims_unresolved": verdicts[verification.UNRESOLVED],
        "claims_not_applicable": len([c for c in claims if not needs_verification(c)]),
        "stages": {s: stages.get(s, "Not run") for s in EDITORIAL_STAGES},
        "coverage": round(len(status(COMPLETED)) / len(expected), 3) if expected else 1.0,
        # The engine never approves a disclosure for publication.
        "human_review_required": True,
    }


# ---------------------------------------------------------------- findings

def _findings(kind: str, prefix: str, items: list[dict], version: str) -> list[dict]:
    return [{"finding_id": f"{prefix}-{i:02d}", "kind": kind, "skill_version": version, **item}
            for i, item in enumerate(items, start=1)]


# ---------------------------------------------------------------- the workflow

async def review(draft: Path = DRAFT_PATH, run_id: str | None = None, concurrency: int = 4, echo=print,
                 references: list[Source] | None = None) -> dict:
    """Run (or resume, when run_id exists) a complete review. Returns the report dictionary.
    Stage 0 (preparation gate) must pass before any claim is extracted; `references` overrides the
    approved reference set (evaluations only)."""
    telemetry.setup()
    resume = run_id is not None
    run_id = run_id or new_run_id()
    started = time.perf_counter()
    echo = telemetry.echo(echo)
    with telemetry.scope(run_id=run_id), telemetry.span("document_review_run", **{"review.run_id": run_id}):
        # 0. Preparation gate: both indexes ready, or no review
        document, meta = parse(draft), metadata(draft)
        if not resume:
            telemetry.USAGE.clear()  # usage recorded on the run is this run's only
            ledger.save_run(run_id, document_id=document.document_id, document_title=document.title,
                            document_sha256=document.sha256, draft_version=meta["document_version"],
                            started_at=ledger.now(), trace_id=telemetry.current_trace_id(), status=ledger.PREPARING)
        echo(f"[REVIEW] {run_id}: draft '{document.title}' v{meta['document_version']} received "
             f"({len(document.sections)} sections)")
        try:
            with telemetry.scope(stage="preparation"):
                prep = preparation.prepare(run_id, Source(draft.name, draft, meta), references, resume, echo)
        except preparation.PreparationError as exc:
            ledger.release_draft_lock(run_id)
            ledger.save_run(run_id, status=PREPARATION_FAILED, preparation=exc.record, completed_at=ledger.now(),
                            preparation_seconds=exc.record.get("preparation_seconds"))
            echo(f"[PREPARE] {exc} - review not started")
            telemetry.shutdown()
            raise
        sources = prep["reference_sources"]
        master = sorted(REQUIRED_REFERENCES)[0]
        ledger.save_run(run_id, status=RUNNING, preparation=prep, reference_versions=prep["reference_versions"],
                        reference_sources=sources, reference_id=master, reference_version=sources[master],
                        preparation_seconds=prep["preparation_seconds"])
        echo(f"[PREPARE] Ready in {prep['preparation_seconds']}s - reference "
             f"{'reused' if prep['reference_reused'] else 'updated'} "
             f"({', '.join(f'{d} v{v}' for d, v in sources.items())}), draft index holds this run only")
        try:
            result = await _execute(run_id, document, meta, sources, resume, concurrency, echo, started)
        finally:
            ledger.release_draft_lock(run_id)
    telemetry.shutdown()
    return result


async def _execute(run_id: str, document, meta: dict, sources: dict, resume: bool, concurrency: int, echo,
                   started: float) -> dict:
    """Stages 2-10, after the preparation gate."""
    review_started = time.perf_counter()
    period, version = meta.get("reporting_period"), meta["document_version"]

    # 2. Extract and classify claims (skipped on resume: the ledger already holds them)
    if not resume:
        with telemetry.scope(stage="extraction"):
            records = await claim_skills.extract_claims(document, run_id, period)
        for record in records:
            status = PENDING if needs_verification(record) else COMPLETED
            verdict = None if needs_verification(record) else verification.NOT_APPLICABLE
            ledger.save_claim(run_id, {**record, "status": status, "verdict": verdict, "attempt_count": 0,
                                       "created_at": ledger.now()})
        unexplained = [vars(o) for o in claim_skills.unexplained_numbers(document, records)]
        for f in _findings("unexplained_number", "NUM", unexplained, claim_skills.EXTRACTION_VERSION):
            ledger.save_finding(run_id, f)
        ledger.save_run(run_id, claim_count=len(records), unexplained_numbers=unexplained,
                        expected_verification_tasks=[r["claim_id"] for r in records if needs_verification(r)])
        echo(f"[EXTRACT] {len(records)} claims extracted and classified; "
             f"{len(unexplained)} unexplained numerical occurrence(s)")

    # 3. Dispatch: everything the ledger says still needs doing
    with telemetry.scope(stage="dispatch"), telemetry.span("claim_dispatch", **{"review.run_id": run_id}) as span:
        todo = [c for c in ledger.claims(run_id) if needs_verification(c) and c.get("status") not in TERMINAL]
        for c in todo:
            ledger.enqueue(run_id, c["claim_id"], telemetry.carrier())
        span.set_attribute("dispatch.count", len(todo))
    echo(f"[QUEUE] {len(todo)} verification tasks dispatched")

    # 4. Execute verification tasks (each task scopes itself: stage, skill, claim)
    await drain(concurrency, echo)

    # 5. Every verification task must be terminal; recover what the queue lost, once
    with telemetry.scope(stage="verification_gate"), telemetry.span("verification_gate", **{"review.run_id": run_id}):
        lost = [c for c in ledger.claims(run_id) if needs_verification(c) and c.get("status") not in TERMINAL]
        if lost:
            echo(f"[GATE] {len(lost)} task(s) not terminal; re-dispatching once")
            for c in lost:
                ledger.enqueue(run_id, c["claim_id"], telemetry.carrier())
            await drain(concurrency, echo)
            for c in ledger.claims(run_id):
                if needs_verification(c) and c.get("status") not in TERMINAL:
                    ledger.save_claim(run_id, {"claim_id": c["claim_id"], "status": FAILED,
                                               "termination_reason": "not_processed"})
    claims = ledger.claims(run_id)
    echo("[GATE] External verification tasks accounted for")

    # 6-8. Internal consistency (draft index only), strategy and tone (guidance from the reference index),
    # language (no retrieval). Each stage's outcome is recorded.
    async def guided(skill: str, category: str) -> list[dict]:
        guidance = await search.reference_guidelines(category, period, sources=sources, run_id=run_id)
        return await editorial.run(skill, document, guidance)

    stages, findings = dict(ledger.get_run(run_id).get("stages") or {}), []
    planned = [
        ("consistency", "[CONSISTENCY] Internal consistency review",
         lambda: consistency.review(claims, run_id, version)),
        ("strategy", "[STRATEGY] Strategic alignment review", lambda: guided("strategy", "strategy")),
        ("tone", "[TONE] Tone of voice review", lambda: guided("tone", "writing_guidelines")),
        ("language", "[LANGUAGE] English language review", lambda: editorial.run("language", document)),
    ]
    for stage, label, run in planned:
        try:
            with telemetry.scope(stage=stage):
                output = await run()
        except Exception as exc:
            stages[stage] = FAILED
            echo(f"{label}: FAILED ({type(exc).__name__}: {exc})")
            continue
        if stage == "consistency":
            relations, items = output
            ledger.save_run(run_id, relations=relations)
            new = _findings("internal_inconsistency", "INT", items, consistency.CONSISTENCY_VERSION)
        elif stage == "strategy":
            new = _findings("strategic_alignment", "STR",
                            [a for a in output if a["classification"] in editorial.FLAGGED], editorial.STRATEGY_VERSION)
        elif stage == "tone":
            new = _findings("tone_of_voice", "TON", output, editorial.TONE_VERSION)
        else:
            new = _findings("english_language", "LNG", output, editorial.LANGUAGE_VERSION)
        for f in new:
            ledger.save_finding(run_id, f)
        findings += new
        stages[stage] = COMPLETED
        echo(f"{label}: {len(new)} finding(s)")
    ledger.save_run(run_id, stages=stages)

    # 9. Completion gate
    with telemetry.scope(stage="completion"), \
            telemetry.span("completion_reconciliation", **{"review.run_id": run_id}) as span:
        gate = completion_gate(claims, stages)
        span.set_attribute("review.execution_status", gate["execution_status"])
        span.set_attribute("review.coverage", gate["coverage"])
    # duration_seconds is review execution only (comparable with runs before the preparation gate existed).
    ledger.save_run(run_id, status=COMPLETED if gate["execution_status"] == EXECUTION_COMPLETE else FAILED,
                    gate=gate, completed_at=ledger.now(),
                    duration_seconds=round(time.perf_counter() - review_started, 1),
                    total_seconds=round(time.perf_counter() - started, 1),
                    usage={k: dict(v) for k, v in telemetry.USAGE.items()})
    echo(f"[COMPLETE] {gate['execution_status']} - verified {len(gate['claims_verified'])}, "
         f"contradicted {len(gate['claims_contradicted'])}, unresolved {len(gate['claims_unresolved'])}, "
         f"failed {len(gate['failed_verification_tasks'])}")

    # 10. Report
    with telemetry.scope(stage="report"), telemetry.span("report_generation", **{"review.run_id": run_id}):
        result = report.build(run_id)
        paths = report.write(result)
    echo(f"[REPORT] {paths[0]} and {paths[1].name}")
    return result
