"""Skills 2 and 3: claim extraction (LLM, per section) and claim classification (Decision model),
plus deterministic reconciliation of numerical occurrences against extracted claims."""

import asyncio

from pydantic import BaseModel

from . import llm, numbers, telemetry
from .config import settings
from .decision import choice, decide
from .documents import ParsedDocument, Section

EXTRACTION_VERSION = "claim-extraction@1.0.0"
CLASSIFICATION_VERSION = "claim-classification@1.0.0"


class ExtractedClaim(BaseModel):
    source_location: str
    original_statement: str
    normalised_claim: str
    subject: str
    metric: str | None
    value: float | None
    unit: str | None
    reporting_period: str | None
    population: str | None
    qualifiers: list[str]


class Extraction(BaseModel):
    claims: list[ExtractedClaim]


# Controlled taxonomy (Decision label definitions) and the verification methods each implies.
CATEGORIES = {
    "financial_fact": "A reported financial figure for a period, e.g. revenue, profit or capital expenditure.",
    "derived_financial_fact": "A figure computed from other figures, e.g. growth rates, margins or ratios.",
    "workforce_composition": "Headcount or composition of the workforce or a team, including percentages of a team.",
    "operational_fact": "A past operational event or activity that could be documented, e.g. upgrades or investments made.",
    "qualitative_fact": "A descriptive or promotional statement without a measurable figure.",
    "strategic_statement": "A forward-looking target, commitment, promise or strategic intention.",
}
METHODS = {
    "financial_fact": ["external_reference", "internal_consistency"],
    "derived_financial_fact": ["external_reference", "calculation", "internal_consistency"],
    "workforce_composition": ["external_reference", "internal_consistency"],
    "operational_fact": ["external_reference", "internal_consistency"],
    "qualitative_fact": ["internal_consistency"],
    "strategic_statement": ["strategic_alignment"],
}


async def extract(section: Section, reporting_period: str | None = None) -> list[ExtractedClaim]:
    """Skill: claim extraction. Input: one logical section (+ the document's reporting period).
    Output: structured claims."""
    context = f"Document reporting period: {reporting_period}\n" if reporting_period else ""
    result = await llm.structured("claim_extraction", llm.instructions("claim-extraction"),
                                  f"{context}Section: {section.title}\n\n{section.text}", Extraction)
    valid = {b.location for b in section.blocks}
    claims = [c.model_copy(update={"source_location": c.source_location.strip("[] ")}) for c in result.claims]
    return [c for c in claims if c.source_location in valid]


async def classify(claim: ExtractedClaim) -> tuple[str, float]:
    """Skill: claim classification with Microsoft-Decision-1.1. Output: (category, probability)."""
    state = {"claim": claim.normalised_claim, "original": claim.original_statement, "metric": claim.metric,
             "value": claim.value, "unit": claim.unit, "qualifiers": claim.qualifiers}
    answers = await decide("claim_classification", state, {"category": {
        "type": "choice", "instructions": "Classify the claim into exactly one category.", "criteria": CATEGORIES}})
    return choice(answers["category"])


def claim_record(run_id: str, document_id: str, claim_id: str, claim: ExtractedClaim, category: str,
                 confidence: float) -> dict:
    return claim.model_dump() | {
        "claim_id": claim_id, "run_id": run_id, "document_id": document_id,
        "claim_text": claim.original_statement, "classification": category,
        "classification_confidence": round(confidence, 3), "verification_methods": METHODS[category],
        "skill_version": f"{EXTRACTION_VERSION}+{CLASSIFICATION_VERSION}",
        "model_deployment": f"{settings().chat_deployment}+{settings().decision_deployment}",
    }


async def extract_claims(document: ParsedDocument, run_id: str, reporting_period: str | None = None) -> list[dict]:
    """Extract per section (in parallel, isolated contexts), then classify each claim."""
    with telemetry.span("claim_extraction", **{"skill.name": "claim_extraction", "skill.version": EXTRACTION_VERSION}):
        per_section = await asyncio.gather(*(extract(s, reporting_period) for s in document.sections))
    extracted = [c for section in per_section for c in section]
    with telemetry.span("claim_classification", **{"skill.name": "claim_classification",
                                                   "skill.version": CLASSIFICATION_VERSION}):
        classes = await asyncio.gather(*(classify(c) for c in extracted))
    records, seen = [], {}
    for claim, (category, confidence) in zip(extracted, classes):
        seen[claim.source_location] = seen.get(claim.source_location, 0) + 1
        claim_id = f"{claim.source_location}-{seen[claim.source_location]}"  # stable, readable, traceable
        records.append(claim_record(run_id, document.document_id, claim_id, claim, category, confidence))
    return records


def unexplained_numbers(document: ParsedDocument, claims: list[dict]) -> list[numbers.Occurrence]:
    """Every non-period number in the draft must be explained by a claim at the same location."""
    blocks = [b for s in document.sections for b in s.blocks]
    return [
        o for o in numbers.enumerate_numbers(blocks)
        if not o.is_period and not any(
            c["source_location"] == o.location and c.get("value") is not None and abs(c["value"] - o.value) < 1e-9
            for c in claims)
    ]
