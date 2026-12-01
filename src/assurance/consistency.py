"""Skills 9 and 10: claim relationship discovery and internal consistency verification.

Reuses the claims already in the ledger (no second extraction). Candidate pairs come from deterministic
grouping plus one LLM pass over a compact claim inventory; Microsoft-Decision-1.1 classifies each
relationship; conventional code checks mathematical constraints only once the relationship is established.
"""

import asyncio
import itertools

from pydantic import BaseModel

from . import llm, numbers, search, telemetry
from .decision import choice, decide

DISCOVERY_VERSION = "relationship-discovery@1.0.0"
CONSISTENCY_VERSION = "internal-consistency@1.0.0"

RELATIONS = {
    "equivalent": "Both claims state the same metric for the same entity, population and period (values may differ).",
    "complementary": "Both claims are shares of mutually exclusive groups of the same population, e.g. % women and % men of one team.",
    "aggregation": "One claim is a part of the total stated by the other claim.",
    "derived": "One claim's figure is calculated from the other claim's figure.",
    "contradiction": "The claims cannot both be true in meaning, although no figure can be compared.",
    "unrelated": "The claims are about different things, different populations or different periods.",
}


class Pair(BaseModel):
    a: str
    b: str
    reason: str


class Discovery(BaseModel):
    pairs: list[Pair]


def _inventory(claims: list[dict]) -> list[dict]:
    keys = ["claim_id", "normalised_claim", "subject", "metric", "value", "unit", "reporting_period", "population"]
    return [{k: c.get(k) for k in keys} for c in claims]


def grouped_pairs(claims: list[dict]) -> set[frozenset]:
    """Deterministic grouping on subject, metric, period and population."""
    key = lambda c: tuple(str(c.get(k) or "").lower() for k in ("subject", "metric", "reporting_period", "population"))  # noqa: E731
    numeric = sorted((c for c in claims if c.get("metric")), key=key)
    return {frozenset((a["claim_id"], b["claim_id"]))
            for _, group in itertools.groupby(numeric, key) for a, b in itertools.combinations(list(group), 2)}


async def discover(claims: list[dict]) -> set[frozenset]:
    """Skill: relationship discovery. Input: claim inventory. Output: candidate related pairs."""
    ids = {c["claim_id"] for c in claims}
    prompt = "\n".join(str(c) for c in _inventory(claims))
    result = await llm.structured("relationship_discovery", llm.instructions("relationship-discovery"), prompt, Discovery)
    llm_pairs = {frozenset((p.a, p.b)) for p in result.pairs if p.a in ids and p.b in ids and p.a != p.b}
    return grouped_pairs(claims) | llm_pairs


async def classify_relation(a: dict, b: dict) -> dict:
    """Decision model: relationship type and whether both claims share population, period and denominator."""
    answers = await decide("relationship_classification", {"claim_a": _inventory([a])[0], "claim_b": _inventory([b])[0]}, {
        "relation": {"type": "choice", "instructions": "How are claim A and claim B related?", "criteria": RELATIONS},
        "same_scope": {"type": "noul", "instructions": (
            "Do both claims refer to the same entity, the same population or denominator and the same reporting period?")},
    })
    relation, probability = choice(answers["relation"])
    return {"a": a["claim_id"], "b": b["claim_id"], "relation": relation, "probability": round(probability, 3),
            "same_scope": round(float(answers["same_scope"]["noul"]), 3)}


def check(a: dict, b: dict, relation: dict) -> dict | None:
    """Skill: internal consistency verification (deterministic constraints on an established relationship)."""
    kind, same_scope = relation["relation"], relation["same_scope"] >= 0.5
    has_values = a.get("value") is not None and b.get("value") is not None
    finding = {"claims": [a["claim_id"], b["claim_id"]], "locations": [a["source_location"], b["source_location"]],
               "statements": [a["original_statement"], b["original_statement"]], "relation": kind}
    if kind == "equivalent" and has_values:
        qa, qb = numbers.normalise(a["value"], a.get("unit")), numbers.normalise(b["value"], b.get("unit"))
        if not numbers.matches(qa, qb):
            return finding | {"check": "equal_values", "explanation": f"Equivalent claims state different values: {qa} vs {qb}."}
    if kind == "complementary" and has_values and same_scope:
        qa, qb = numbers.normalise(a["value"], a.get("unit")), numbers.normalise(b["value"], b.get("unit"))
        if qa.dimension == qb.dimension == "percent" and qa.value + qb.value > 100.5:
            return finding | {"check": "shares_at_most_100", "explanation": (
                f"Mutually exclusive shares of the same population sum to {qa.value + qb.value:g}% (> 100%).")}
    if kind == "contradiction" and relation["probability"] >= 0.5:
        return finding | {"check": "semantic", "explanation": "The Decision model classified these statements as contradictory."}
    return None


async def context(finding: dict, run_id: str, draft_version: str) -> dict:
    """Surrounding draft passages for a finding, from the draft index (current run and version only).
    Context helps the human reviewer; it never decides consistency and never touches reference material."""
    passages = await search.retrieve_draft(" ".join(finding["statements"]), run_id, draft_version, top=3,
                                           claim_id=",".join(finding["claims"]))
    return finding | {"draft_context": [{"chunk_id": p.chunk_id, "section": p.section, "review_run_id": run_id,
                                         "document_version": p.document_version} for p in passages]}


async def review(claims: list[dict], run_id: str | None = None,
                 draft_version: str | None = None) -> tuple[list[dict], list[dict]]:
    """Run discovery, relationship classification and constraint checks. Returns (relations, findings).
    With `run_id`, each finding is annotated with draft context from the draft index."""
    by_id = {c["claim_id"]: c for c in claims}
    with telemetry.span("relationship_discovery", **{"skill.name": "relationship_discovery", "skill.version": DISCOVERY_VERSION}) as span:
        pairs = sorted(tuple(sorted(p)) for p in await discover(claims))
        relations = await asyncio.gather(*(classify_relation(by_id[a], by_id[b]) for a, b in pairs))
        span.set_attribute("consistency.pairs", len(pairs))
    with telemetry.span("constraint_verification", **{"skill.name": "internal_consistency", "skill.version": CONSISTENCY_VERSION}) as span:
        findings = [f for r in relations if (f := check(by_id[r["a"]], by_id[r["b"]], r))]
        span.set_attribute("consistency.findings", len(findings))
    if run_id and draft_version:
        findings = list(await asyncio.gather(*(context(f, run_id, draft_version) for f in findings)))
    return list(relations), findings
