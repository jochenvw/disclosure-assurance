"""Skill-level, end-to-end and mutation evaluations.

Every AI skill has a small golden dataset (evals/golden/<skill>.jsonl), a runner that executes the real
skill against Azure, and a deterministic scorer. Results (with every case output) are saved to
reports/evals/<evaluation>.json and are picked up by the review report. Nothing here is estimated.
"""

import asyncio
import copy
import importlib
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from . import claims as claim_skills
from . import consistency, editorial, search, telemetry, verification
from .config import GOLDEN, REPORTS, ROOT
from .decision import decide
from .documents import DRAFT_PATH, REFERENCE_PATH, SOURCE_METADATA, Block, Section, parse

EVALS_DIR = REPORTS / "evals"
REFERENCE_PERIOD = SOURCE_METADATA[REFERENCE_PATH.name]["reporting_period"]
RETRIEVAL_SKILLS = {"evidence_retrieval", "guideline_retrieval", "draft_context_retrieval"}


def load(name: str) -> list[dict]:
    lines = (GOLDEN / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def annotations() -> dict:
    return json.loads((GOLDEN / "draft_annotations.json").read_text(encoding="utf-8"))


def ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def precision_recall(tp: int, fp: int, fn: int) -> dict:
    return {"precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn), "tp": tp, "fp": fp, "fn": fn}


def per_class(gold: list[str], predicted: list[str]) -> dict:
    return {label: precision_recall(sum(g == p == label for g, p in zip(gold, predicted)),
                                    sum(p == label != g for g, p in zip(gold, predicted)),
                                    sum(g == label != p for g, p in zip(gold, predicted)))
            for label in sorted(set(gold))}


def section(case: dict, title: str = "Evaluation passage") -> Section:
    return Section("S", case.get("title", title), [Block(case["location"], case["text"])] if "text" in case
                   else [Block(**b) for b in case["blocks"]])


# ---------------------------------------------------------------- 1. reference metadata classification

def _metadata_skill():
    sys.path.insert(0, str(ROOT / "function"))
    return importlib.import_module("metadata_skill")


async def run_metadata_classification(case: dict) -> dict:
    skill = _metadata_skill()
    request = skill.decision_request(case["text"])
    answers = await decide("metadata_classification", request["state"], request["questions"])
    return skill.parse_decision({"answers": answers})


def score_metadata_classification(cases, outputs) -> dict:
    gold, predicted = [c["category"] for c in cases], [o["content_category"] for o in outputs]
    entities = [(c["entity"], o["business_entity"]) for c, o in zip(cases, outputs) if c["entity"]]
    return {"accuracy": ratio(sum(g == p for g, p in zip(gold, predicted)), len(gold)),
            "entity_accuracy": ratio(sum(g == p for g, p in entities), len(entities)),
            "per_class": per_class(gold, predicted)}


# ---------------------------------------------------------------- 2. claim extraction

async def run_claim_extraction(case: dict) -> list[dict]:
    found = await claim_skills.extract(section(case), "FY2026")
    return [{"location": c.source_location, "value": c.value, "unit": c.unit, "claim": c.normalised_claim}
            for c in found]


def match_claims(expected: list[dict], extracted: list[dict]) -> int:
    """A claim matches on source location and value (None for non-numerical claims), each used once."""
    unused, matched = list(extracted), 0
    for e in expected:
        hit = next((x for x in unused if x["location"] == e["location"] and (
            x["value"] is None if e["value"] is None else x["value"] is not None and abs(x["value"] - e["value"]) < 1e-6)),
            None)
        if hit:
            unused.remove(hit)
            matched += 1
    return matched


def score_claim_extraction(cases, outputs) -> dict:
    expected = sum(len(c["expected"]) for c in cases)
    extracted = sum(len(o) for o in outputs)
    matched = sum(match_claims(c["expected"], o) for c, o in zip(cases, outputs))
    five = next((match_claims(c["expected"], o) for c, o in zip(cases, outputs) if c["id"] == "CE01"), None)
    return {"recall": ratio(matched, expected), "precision": ratio(matched, extracted),
            "expected_claims": expected, "extracted_claims": extracted, "matched_claims": matched,
            "five_claim_passage_matched": five}


# ---------------------------------------------------------------- 3. claim classification

async def run_claim_classification(case: dict) -> dict:
    claim = claim_skills.ExtractedClaim(source_location="S1.P1", subject="Northstar Energy", reporting_period=None,
                                        population=None, **case["claim"])
    first, second = await asyncio.gather(claim_skills.classify(claim), claim_skills.classify(claim))
    return {"category": first[0], "probability": round(first[1], 3), "repeat": second[0]}


def score_claim_classification(cases, outputs) -> dict:
    gold, predicted = [c["expected"] for c in cases], [o["category"] for o in outputs]
    return {"accuracy": ratio(sum(g == p for g, p in zip(gold, predicted)), len(gold)),
            "consistency": ratio(sum(o["category"] == o["repeat"] for o in outputs), len(outputs)),
            "per_class": per_class(gold, predicted)}


# ---------------------------------------------------------------- 4. evidence retrieval

K = 5


async def run_evidence_retrieval(case: dict) -> dict:
    out = {}
    for backend in ("foundry-iq", "search"):
        found = await search.retrieve_reference(case["query"], case["reporting_period"], top=K, backend=backend)
        out[backend] = {"rank": next((i for i, e in enumerate(found, 1) if case["expected"] in e.content), None),
                        "results": [{"id": e.chunk_id, "document_id": e.document_id, "section": e.section}
                                    for e in found]}
    return out


def score_evidence_retrieval(cases, outputs) -> dict:
    reference_id = SOURCE_METADATA[REFERENCE_PATH.name]["document_id"]
    metrics = {}
    for backend in ("foundry-iq", "search"):
        ranks = [o[backend]["rank"] for o in outputs]
        leaks = sum(r["document_id"] != reference_id for o in outputs for r in o[backend]["results"])
        metrics[backend] = {f"recall@{K}": ratio(sum(r is not None for r in ranks), len(ranks)),
                            "mrr": round(sum(1 / r for r in ranks if r) / len(ranks), 3),
                            "non_authoritative_results": leaks}
    return metrics


# ---------------------------------------------------------------- 5-7. evidence assessment (Decision model)

async def run_assessment(case: dict) -> dict:
    iteration, limit = case.get("iteration", 1), case.get("max_iterations", 3)
    a = await verification.assess_evidence(case["claim"], case["passages"], iteration, limit)
    return {"relevance": a.relevance, "sufficiency": round(a.sufficiency, 3), "next_action": a.next_action,
            "state": verification.next_state(a, iteration, limit)}


def score_evidence_relevance(cases, outputs) -> dict:
    tp = fp = fn = 0
    for c, o in zip(cases, outputs):
        for passage_id, p in o["relevance"].items():
            relevant, predicted = passage_id in c["relevant"], p >= verification.RELEVANCE_THRESHOLD
            tp, fp, fn = tp + (relevant and predicted), fp + (predicted and not relevant), fn + (relevant and not predicted)
    return precision_recall(tp, fp, fn)


def score_evidence_sufficiency(cases, outputs) -> dict:
    predicted = [o["sufficiency"] >= 0.5 for o in outputs]
    gold = [c["sufficient"] for c in cases]
    insufficient = [p for g, p in zip(gold, predicted) if not g]
    return {"false_sufficiency_rate": ratio(sum(insufficient), len(insufficient)),
            "accuracy": ratio(sum(g == p for g, p in zip(gold, predicted)), len(gold))}


def score_loop_decision(cases, outputs) -> dict:
    should_continue = [o["state"] for c, o in zip(cases, outputs) if c["expected"] == ["retrieve_more"]]
    return {"accuracy": ratio(sum(o["state"] in c["expected"] for c, o in zip(cases, outputs)), len(cases)),
            "premature_termination_rate": ratio(sum(s != "retrieve_more" for s in should_continue), len(should_continue))}


# ---------------------------------------------------------------- 8. claim verification (agent)

async def run_claim_verification(case: dict) -> dict:
    result = await verification.verify(case["claim"])
    return {k: result[k] for k in ("verdict", "authoritative_value", "calculation", "retrieval_iterations",
                                   "termination_reason", "verification_explanation", "duration_seconds")} | {
        "evidence": [e["location"] for e in result["evidence_references"]]}


def score_claim_verification(cases, outputs) -> dict:
    pairs = list(zip(cases, outputs))
    incorrect = [o for c, o in pairs if c["expected"] == [verification.CONTRADICTED]]
    must_not_verify = [o for c, o in pairs if verification.VERIFIED not in c["expected"]]
    return {
        "accuracy": ratio(sum(o["verdict"] in c["expected"] for c, o in pairs), len(pairs)),
        "error_detection_recall": ratio(sum(o["verdict"] == verification.CONTRADICTED for o in incorrect), len(incorrect)),
        "false_acceptance_rate": ratio(sum(o["verdict"] == verification.VERIFIED for o in must_not_verify),
                                       len(must_not_verify)),
        "verdicts": dict(Counter(o["verdict"] for o in outputs)),
        "mean_iterations": ratio(sum(o["retrieval_iterations"] for o in outputs), len(outputs)),
        "mean_seconds": ratio(sum(o["duration_seconds"] for o in outputs), len(outputs)),
    }


# ---------------------------------------------------------------- 9-10. relationships and internal consistency

async def run_relationship_discovery(case: dict) -> list[list[str]]:
    return sorted(sorted(p) for p in await consistency.discover(case["claims"]))


def score_relationship_discovery(cases, outputs) -> dict:
    expected = [(c, sorted(p)) for c in cases for p in c["expected"]]
    found = sum(pair in outputs[cases.index(c)] for c, pair in expected)
    return {"relationship_recall": ratio(found, len(expected)), "expected_pairs": len(expected),
            "candidate_pairs": sum(len(o) for o in outputs)}


async def run_internal_consistency(case: dict) -> dict:
    relation = await consistency.classify_relation(case["a"], case["b"])
    finding = consistency.check(case["a"], case["b"], relation)
    return {"relation": relation, "inconsistent": finding is not None,
            "explanation": finding["explanation"] if finding else None}


def score_internal_consistency(cases, outputs) -> dict:
    pairs = [(c["inconsistent"], o["inconsistent"]) for c, o in zip(cases, outputs)]
    return {"inconsistency_recall": ratio(sum(g and p for g, p in pairs), sum(g for g, _ in pairs)),
            "false_positive_rate": ratio(sum(p and not g for g, p in pairs), sum(not g for g, _ in pairs)),
            "accuracy": ratio(sum(g == p for g, p in pairs), len(pairs))}


# ---------------------------------------------------------------- 11-13. strategy, tone, language

_GUIDANCE: dict[str, str] = {}


async def _reference_guidelines(category: str) -> str:
    """Approved guidance from the reference index, as the workflow uses it (fetched once per process)."""
    if category not in _GUIDANCE:
        _GUIDANCE[category] = await search.reference_guidelines(category, REFERENCE_PERIOD)
    return _GUIDANCE[category]


async def run_strategic_alignment(case: dict) -> dict:
    found = await editorial.strategy(section(case), await _reference_guidelines("strategy"))
    hit = next((a for a in found if a["location"] == case["location"]), None)
    return {"classification": hit["classification"] if hit else "missing", "explanation": hit and hit["explanation"]}


def score_strategic_alignment(cases, outputs) -> dict:
    flagged = [(bool(set(c["expected"]) & editorial.FLAGGED), o["classification"] in editorial.FLAGGED)
               for c, o in zip(cases, outputs)]
    return {"agreement": ratio(sum(o["classification"] in c["expected"] for c, o in zip(cases, outputs)), len(cases)),
            "flagging": precision_recall(sum(g and p for g, p in flagged), sum(p and not g for g, p in flagged),
                                         sum(g and not p for g, p in flagged))}


async def run_tone_of_voice(case: dict) -> dict:
    found = await editorial.tone(section(case), await _reference_guidelines("writing_guidelines"))
    return {"violation": bool(found), "findings": [f["explanation"] for f in found]}


def score_tone_of_voice(cases, outputs) -> dict:
    pairs = [(c["violation"], o["violation"]) for c, o in zip(cases, outputs)]
    return precision_recall(sum(g and p for g, p in pairs), sum(p and not g for g, p in pairs),
                            sum(g and not p for g, p in pairs))


async def run_english_language(case: dict) -> dict:
    raw = await editorial.language(section(case), guard=False)
    text = case["text"]
    kept = [f for f in raw if editorial.preserves_meaning(text, editorial.LanguageFinding(**f))]
    return {"raw": len(raw), "findings": [{"original": f["original_text"], "suggestion": f["suggestion"]} for f in kept]}


def score_english_language(cases, outputs) -> dict:
    tp = fp = fn = 0
    for c, o in zip(cases, outputs):
        originals = [f["original"] for f in o["findings"]]
        tp += sum(any(e in x for x in originals) for e in c["errors"])
        fn += sum(not any(e in x for x in originals) for e in c["errors"])
        fp += sum(not any(e in x for e in c["errors"]) for x in originals)
    raw = sum(o["raw"] for o in outputs)
    kept = sum(len(o["findings"]) for o in outputs)
    return precision_recall(tp, fp, fn) | {"meaning_preservation": ratio(kept, raw), "raw_suggestions": raw}


# ---------------------------------------------------------------- registry

SKILLS = {
    "metadata_classification": (_metadata_skill, run_metadata_classification, score_metadata_classification),
    "claim_extraction": (claim_skills.EXTRACTION_VERSION, run_claim_extraction, score_claim_extraction),
    "claim_classification": (claim_skills.CLASSIFICATION_VERSION, run_claim_classification, score_claim_classification),
    "evidence_retrieval": (search.SKILL_VERSION, run_evidence_retrieval, score_evidence_retrieval),
    "evidence_relevance": (verification.ASSESSMENT_VERSION, run_assessment, score_evidence_relevance),
    "evidence_sufficiency": (verification.ASSESSMENT_VERSION, run_assessment, score_evidence_sufficiency),
    "loop_decision": (verification.ASSESSMENT_VERSION, run_assessment, score_loop_decision),
    "claim_verification": (verification.VERIFICATION_VERSION, run_claim_verification, score_claim_verification),
    "relationship_discovery": (consistency.DISCOVERY_VERSION, run_relationship_discovery, score_relationship_discovery),
    "internal_consistency": (consistency.CONSISTENCY_VERSION, run_internal_consistency, score_internal_consistency),
    "strategic_alignment": (editorial.STRATEGY_VERSION, run_strategic_alignment, score_strategic_alignment),
    "tone_of_voice": (editorial.TONE_VERSION, run_tone_of_voice, score_tone_of_voice),
    "english_language": (editorial.LANGUAGE_VERSION, run_english_language, score_english_language),
}


def version(name: str) -> str:
    v = SKILLS[name][0]
    return v().SKILL_VERSION if callable(v) else v


def save(name: str, result: dict) -> Path:
    EVALS_DIR.mkdir(parents=True, exist_ok=True)
    path = EVALS_DIR / f"{name}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def _usage() -> dict:
    return {skill: dict(u) for skill, u in telemetry.USAGE.items()}


async def evaluate(name: str, concurrency: int = 4) -> dict:
    """Run one skill evaluation against its golden dataset and save the measured result."""
    _, run, score = SKILLS[name]
    cases, limit = load(name), asyncio.Semaphore(concurrency)
    telemetry.USAGE.clear()
    started = time.perf_counter()

    async def one(case):
        async with limit:
            return await run(case)

    with telemetry.span("evaluation", **{"evaluation.name": name, "skill.name": name, "skill.version": version(name)}) as span:
        outputs = await asyncio.gather(*(one(c) for c in cases))
        metrics = score(cases, outputs)
        span.set_attribute("evaluation.metrics", json.dumps(metrics))
    result = {"evaluation": name, "skill_version": version(name), "timestamp": datetime.now(UTC).isoformat(),
              "dataset": f"evals/golden/{name}.jsonl", "case_count": len(cases), "metrics": metrics,
              "duration_seconds": round(time.perf_counter() - started, 1), "usage": _usage(),
              "cases": [{"id": c["id"], "output": o} for c, o in zip(cases, outputs)]}
    save(name, result)
    return result


# ---------------------------------------------------------------- end-to-end

def score_end_to_end(report: dict, truth: dict) -> dict:
    claims = report["claims"]
    extracted = [{"location": c["source_location"], "value": c.get("value")} for c in claims]
    matched = match_claims(truth["expected_claims"], extracted)
    findings = [f for f in report["findings"] if f["kind"] != "unexplained_number"]

    def locations(f: dict) -> set:
        return set(f.get("locations") or [f.get("location")])

    def detects(f: dict, error: dict) -> bool:
        return f["kind"] in error["kinds"] and bool(locations(f) & set(error["locations"]))

    errors = truth["deliberate_errors"]
    detected = [e["id"] for e in errors if any(detects(f, e) for f in findings)]
    true_findings = [f["finding_id"] for f in findings if any(detects(f, e) for e in errors)]
    incorrect = [c for c in claims if c["source_location"] in truth["incorrect_claims"] and c.get("verdict")]
    correct = [c for c in claims if c["source_location"] in truth["correct_claims"] and c.get("verdict")]
    gate = report["execution"]
    models = [u for skill, u in report["usage"].items() if skill not in RETRIEVAL_SKILLS]
    retrievals = [u for skill, u in report["usage"].items() if skill in RETRIEVAL_SKILLS]
    return {
        "total_expected_claims": len(truth["expected_claims"]),
        "total_extracted_claims": len(claims),
        "claim_extraction_recall": ratio(matched, len(truth["expected_claims"])),
        "claim_extraction_precision": ratio(matched, len(claims)),
        "expected_deliberate_errors": len(errors),
        "detected_deliberate_errors": len(detected),
        "error_detection_recall": ratio(len(detected), len(errors)),
        "missed_errors": [e["id"] for e in errors if e["id"] not in detected],
        "finding_precision": ratio(len(true_findings), len(findings)),
        "unmatched_findings": [f["finding_id"] for f in findings if f["finding_id"] not in true_findings],
        "false_acceptance_rate": ratio(sum(c["verdict"] == verification.VERIFIED for c in incorrect), len(incorrect)),
        "correct_claims_verified": ratio(sum(c["verdict"] == verification.VERIFIED for c in correct), len(correct)),
        "unresolved_claims": len(report["unresolved_claims"]),
        "execution_status": gate.get("execution_status"),
        "execution_coverage": gate.get("coverage"),
        "total_duration_seconds": report["duration_seconds"],  # review execution, as before
        "preparation_seconds": report.get("preparation_seconds"),
        "end_to_end_seconds": report.get("total_seconds"),
        "reference_reused": (report.get("preparation") or {}).get("reference_reused"),
        "model_invocations": int(sum(u.get("invocations", 0) for u in models)),
        "retrieval_invocations": int(sum(u.get("invocations", 0) for u in retrievals)),
        "input_tokens": int(sum(u.get("input_tokens", 0) for u in models)),
        "output_tokens": int(sum(u.get("output_tokens", 0) for u in models)),
    }


async def end_to_end(echo=print) -> dict:
    from . import workflow

    report = await workflow.review(DRAFT_PATH, echo=echo)
    metrics = score_end_to_end(report, annotations())
    result = {"evaluation": "end_to_end", "timestamp": datetime.now(UTC).isoformat(), "run_id": report["run_id"],
              "dataset": "evals/golden/draft_annotations.json", "metrics": metrics}
    save("end_to_end", result)
    return result


# ---------------------------------------------------------------- mutation testing

def mutate(document, location: str, find: str, replace: str):
    """In-memory copy of the draft with one block changed; the original document is never modified."""
    changed = copy.deepcopy(document)
    block = changed.block(location)
    if find not in block.text:
        raise ValueError(f"'{find}' not found in {location}")
    block.text = block.text.replace(find, replace)
    return changed


async def _outcome(document, mutation: dict) -> str:
    location = mutation["location"]
    owner = next(s for s in document.sections if any(b.location == location for b in s.blocks))
    single = Section(owner.id, owner.title, [document.block(location)])
    if mutation["skill"] == "strategic_alignment":
        found = await editorial.strategy(single, await _reference_guidelines("strategy"))
        return next((a["classification"] for a in found if a["location"] == location), "missing")
    extracted = await claim_skills.extract(single, SOURCE_METADATA[DRAFT_PATH.name]["reporting_period"])
    if not extracted:
        return "no_claim_extracted"
    category, _ = await claim_skills.classify(extracted[0])
    claim = extracted[0].model_dump() | {"claim_id": f"{mutation['id']}-{location}", "classification": category}
    return (await verification.verify(claim))["verdict"]


async def mutation_testing() -> dict:
    draft, cases = parse(DRAFT_PATH), annotations()["mutations"]
    telemetry.USAGE.clear()

    async def one(m):
        baseline, mutated = await asyncio.gather(_outcome(draft, m),
                                                 _outcome(mutate(draft, m["location"], m["find"], m["replace"]), m))
        return {"id": m["id"], "kind": m["kind"], "location": m["location"], "change": f"{m['find']} -> {m['replace']}",
                "baseline": baseline, "mutated": mutated, "detected": mutated in m["expect"]}

    outputs = await asyncio.gather(*(one(m) for m in cases))
    result = {"evaluation": "mutation", "timestamp": datetime.now(UTC).isoformat(),
              "dataset": "evals/golden/draft_annotations.json#mutations",
              "metrics": {"mutation_detection_rate": ratio(sum(o["detected"] for o in outputs), len(outputs)),
                          "mutations": len(outputs)},
              "usage": _usage(), "cases": outputs}
    save("mutation", result)
    return result
