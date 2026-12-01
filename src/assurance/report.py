"""Final report: Markdown for people, JSON for machines. Built only from the ledger and saved evaluation results."""

import json
from collections import Counter
from pathlib import Path

from . import claims as claim_skills
from . import consistency, editorial, ledger, search, telemetry, verification
from .config import REPORTS, settings

REPORTS_DIR = REPORTS
EVALS_DIR = REPORTS / "evals"

SECTIONS = [
    ("external_discrepancy", "External claim discrepancies"),
    ("internal_inconsistency", "Internal inconsistencies"),
    ("strategic_alignment", "Strategic alignment findings"),
    ("tone_of_voice", "Corporate style findings"),
    ("english_language", "English language findings"),
    ("unexplained_number", "Numbers not covered by an extracted claim"),
]


def external_discrepancies(claims: list[dict]) -> list[dict]:
    contradicted = [c for c in claims if c.get("verdict") == verification.CONTRADICTED]
    return [{
        "finding_id": f"EXT-{i:02d}", "kind": "external_discrepancy", "skill_version": verification.VERIFICATION_VERSION,
        "claim_id": c["claim_id"], "location": c["source_location"], "text": c["original_statement"],
        "authoritative_value": c.get("authoritative_value"), "calculation": c.get("calculation"),
        "explanation": c.get("verification_explanation"), "evidence": c.get("evidence_references", []),
        "trace_id": c.get("trace_id"),
    } for i, c in enumerate(contradicted, start=1)]


def latest_evaluations() -> dict:
    """Most recent saved result per evaluation (evaluations run separately via `assurance eval`)."""
    results = {}
    for path in sorted(EVALS_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        results[data["evaluation"]] = {k: v for k, v in data.items() if k not in {"cases", "evaluation"}}
    return results


def build(run_id: str) -> dict:
    cfg, run, claims = settings(), ledger.get_run(run_id), ledger.claims(run_id)
    findings = external_discrepancies(claims) + ledger.findings(run_id)
    return {
        "run_id": run_id,
        "target_document": {"id": run.get("document_id"), "title": run.get("document_title"),
                            "sha256": run.get("document_sha256")},
        "reference_document": {"id": run.get("reference_id"), "version": run.get("reference_version")},
        "draft_version": run.get("draft_version"),
        "reference_versions": run.get("reference_versions") or [],
        "preparation": {k: v for k, v in (run.get("preparation") or {}).items() if k != "reference_chunk_ids"},
        "started_at": run.get("started_at"),
        "preparation_seconds": run.get("preparation_seconds"),
        "duration_seconds": run.get("duration_seconds"),
        "total_seconds": run.get("total_seconds"),
        "trace_id": run.get("trace_id"),
        "models": {"chat": cfg.chat_deployment, "decision": cfg.decision_deployment,
                   "embedding": cfg.embedding_deployment, "retrieval_backend": cfg.retrieval_backend},
        "skill_versions": [claim_skills.EXTRACTION_VERSION, claim_skills.CLASSIFICATION_VERSION, search.SKILL_VERSION,
                           verification.ASSESSMENT_VERSION, verification.VERIFICATION_VERSION,
                           consistency.DISCOVERY_VERSION, consistency.CONSISTENCY_VERSION,
                           editorial.STRATEGY_VERSION, editorial.TONE_VERSION, editorial.LANGUAGE_VERSION],
        "total_claims": len(claims),
        "verdicts": dict(Counter(c.get("verdict") or "Pending" for c in claims)),
        "claims": [{k: c.get(k) for k in ("claim_id", "source_location", "original_statement", "classification",
                                          "value", "unit", "reporting_period",
                                          "verification_methods", "status", "verdict", "authoritative_value",
                                          "calculation", "retrieval_iterations", "termination_reason",
                                          "evidence_references", "trace_id")} for c in claims],
        "findings": findings,
        "unresolved_claims": [{"claim_id": c["claim_id"], "statement": c["original_statement"],
                               "termination_reason": c.get("termination_reason"),
                               "explanation": c.get("verification_explanation")}
                              for c in claims if c.get("verdict") == verification.UNRESOLVED],
        "execution": run.get("gate", {}),
        "usage": run.get("usage") or {k: dict(v) for k, v in telemetry.USAGE.items()},
        "evaluations": latest_evaluations(),
    }


def _cell(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def _finding_lines(f: dict) -> list[str]:
    location = f.get("location") or ", ".join(f.get("locations", []))
    head = f"- **{f['finding_id']}** `{location}`"
    if f["kind"] == "external_discrepancy":
        lines = [f"{head} {f['text']}",
                 f"  - Authoritative: {f['authoritative_value']}" + (f" ({f['calculation']})" if f["calculation"] else ""),
                 f"  - {f['explanation']}"]
        lines += [f"  - Evidence `{e['location']}`: \"{e['text'][:240]}\"" for e in f["evidence"]]
        return lines
    if f["kind"] == "internal_inconsistency":
        return [f"{head} {' / '.join(f['claims'])} ({f['relation']}, {f['check']}): {f['explanation']}",
                *[f"  - \"{s}\"" for s in f["statements"]]]
    if f["kind"] == "strategic_alignment":
        return [f"{head} **{f['classification']}**: \"{f['original_passage']}\"",
                f"  - Position: {f['strategic_position']}", f"  - {f['explanation']}",
                f"  - Suggested: {f['suggested_revision']}"]
    if f["kind"] == "tone_of_voice":
        return [f"{head} \"{f['original_passage']}\"", f"  - Guideline: {f['guideline']}",
                f"  - {f['explanation']}", f"  - Suggested: {f['suggested_revision']}"]
    if f["kind"] == "english_language":
        return [f"{head} {f['error_type']}: \"{f['original_text']}\" → \"{f['suggestion']}\" ({f['explanation']})"]
    return [f"{head} `{f['text']}` is not covered by any extracted claim"]


def markdown(r: dict) -> str:
    gate, prep = r["execution"], r.get("preparation") or {}
    out = [
        f"# Disclosure assurance report: {r['target_document']['title']}",
        "",
        "> Automated review aid. Human review is required; this report never approves a disclosure for publication.",
        "",
        "| | |", "|---|---|",
        f"| Run | `{r['run_id']}` |",
        f"| Target document | {r['target_document']['id']} (sha256 `{(r['target_document']['sha256'] or '')[:12]}`) |",
        f"| Reference document | {r['reference_document']['id']} v{r['reference_document']['version']} |",
        f"| Draft version | {r.get('draft_version')} |",
        f"| Started | {r['started_at']} |",
        f"| Preparation / review / total | {r.get('preparation_seconds')} s / {r['duration_seconds']} s / "
        f"{r.get('total_seconds')} s |",
        f"| Trace id | `{r['trace_id']}` |",
        f"| Models | {', '.join(f'{k}: {v}' for k, v in r['models'].items())} |",
        f"| Skills | {', '.join(r['skill_versions'])} |",
        "",
        "## Preparation gate",
        "",
        f"**{prep.get('outcome', 'not recorded')}**. Reference index "
        f"{'reused (unchanged)' if prep.get('reference_reused') else 'updated'}; changes: {prep.get('reference_changes')}.",
        "",
        "| Reference document | Version | Approval | Fingerprint |",
        "|---|---|---|---|",
        *[f"| {v['document_id']} | {v['document_version']} | {v.get('approval_status')} | `{v.get('fingerprint')}` |"
          for v in r.get("reference_versions", [])],
        "",
        "Checks: " + ", ".join(f"{c['check']} {'ok' if c['ok'] else 'FAILED'}" for c in prep.get("checks", [])),
        "",
        "## Execution completeness",
        "",
        f"**{gate.get('execution_status')}**. Verification tasks: {gate.get('completed_verification_tasks')}"
        f"/{gate.get('expected_verification_tasks')} completed, failed {gate.get('failed_verification_tasks')}, "
        f"outstanding {gate.get('outstanding_verification_tasks')}. Stages: {gate.get('stages')}. "
        f"Human review required: **{gate.get('human_review_required')}**.",
        "",
        f"## Claims ({r['total_claims']})",
        "",
        "Verdicts: " + ", ".join(f"{k} {v}" for k, v in sorted(r["verdicts"].items())),
        "",
        "| Claim | Location | Statement | Class | Verdict | Authoritative | Iter. | Termination |",
        "|---|---|---|---|---|---|---|---|",
    ]
    out += [f"| {c['claim_id']} | {c['source_location']} | {_cell(c['original_statement'])} | {c['classification']} "
            f"| {c['verdict']} | {_cell(c['authoritative_value'])} | {_cell(c['retrieval_iterations'])} "
            f"| {_cell(c['termination_reason'])} |" for c in r["claims"]]
    for kind, title in SECTIONS:
        items = [f for f in r["findings"] if f["kind"] == kind]
        out += ["", f"## {title} ({len(items)})", ""]
        out += [line for f in items for line in _finding_lines(f)] or ["None."]
    out += ["", f"## Unresolved claims ({len(r['unresolved_claims'])})", ""]
    out += [f"- **{u['claim_id']}** {u['statement']} ({u['termination_reason']}): {u['explanation']}"
            for u in r["unresolved_claims"]] or ["None."]
    out += ["", "## Model consumption", "", "| Skill | Invocations | Seconds | Input tokens | Output tokens |",
            "|---|---|---|---|---|"]
    out += [f"| {skill} | {u.get('invocations', 0):g} | {u.get('seconds', 0):.1f} | "
            f"{u.get('input_tokens', 'n/a')} | {u.get('output_tokens', 'n/a')} |" for skill, u in r["usage"].items()]
    out += ["", "## Evaluation results (separate runs)", ""]
    out += [f"- **{name}** ({e.get('timestamp', '')}): " +
            ", ".join(f"{k} {v}" for k, v in e.get("metrics", {}).items())
            for name, e in sorted(r["evaluations"].items())] or ["No evaluation results saved yet (`assurance eval all`)."]
    return "\n".join(out) + "\n"


def write(result: dict) -> tuple[Path, Path]:
    REPORTS_DIR.mkdir(exist_ok=True)
    md, js = REPORTS_DIR / f"{result['run_id']}.md", REPORTS_DIR / f"{result['run_id']}.json"
    md.write_text(markdown(result), encoding="utf-8")
    js.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return md, js
