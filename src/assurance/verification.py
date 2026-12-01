"""Skills 5-8: evidence relevance, evidence sufficiency, verification loop decision (all three are
Microsoft-Decision-1.1 questions answered in one request) and claim verification (Agent Framework agent).

Division of labour:
  * The agent (LLM) plans queries, reads evidence and identifies authoritative figures.
  * The Decision model decides relevance, sufficiency and the next action of the loop.
  * Conventional code enforces the iteration limit, the allowed state transitions, the time limit,
    the arithmetic and the final verdict.
"""

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Literal

from agent_framework import tool
from pydantic import BaseModel

from . import llm, numbers, search, telemetry
from .config import settings
from .decision import choice, decide

ASSESSMENT_VERSION = "evidence-assessment@1.0.0"
VERIFICATION_VERSION = "claim-verification@1.0.0"

VERIFIED, CONTRADICTED, UNRESOLVED, NOT_APPLICABLE = "Verified", "Contradicted", "Unresolved", "Not applicable"

# Decision label definitions for the verification loop.
NEXT_ACTIONS = {
    "retrieve_more": "The relevant authoritative figures or statements have not all been found yet; another search could find them.",
    "sufficient_verify": "The evidence states the authoritative value(s) needed and they agree with the claim.",
    "sufficient_contradict": "The evidence states the authoritative value(s) needed and they disagree with the claim.",
    "conflicting": "Authoritative passages disagree with each other about the claimed fact.",
    "exhausted": "The reference material does not appear to cover this claim; further searches are unlikely to help.",
}
TERMINAL = set(NEXT_ACTIONS) - {"retrieve_more"}
RELEVANCE_THRESHOLD = 0.5
MAX_OUTPUT_TOKENS = 4000


@dataclass
class Assessment:
    relevance: dict[str, float]
    sufficiency: float
    next_action: str
    confidence: float

    @property
    def relevant(self) -> list[str]:
        return [k for k, p in self.relevance.items() if p >= RELEVANCE_THRESHOLD]


def _claim_state(claim: dict) -> dict:
    keys = ["normalised_claim", "subject", "metric", "value", "unit", "reporting_period", "population", "qualifiers"]
    return {k: claim.get(k) for k in keys}


async def assess_evidence(claim: dict, passages: list[dict], iteration: int, max_iterations: int) -> Assessment:
    """Skills 5, 6, 7 in one Decision request: relevance per passage, sufficiency, next action."""
    questions = {
        f"relevant_{i}": {"type": "noul", "instructions": (
            f"Is passage {p['id']} relevant to the claim: does it state the same metric for the same entity, "
            "population and period, or an operand needed to derive the claimed figure?")}
        for i, p in enumerate(passages)
    }
    questions["sufficient"] = {"type": "noul", "instructions": (
        "Do the passages together contain every authoritative figure or statement needed to confirm or refute "
        "the claim, for the right entity, population and reporting period?")}
    questions["next_action"] = {"type": "choice", "instructions": (
        f"This is retrieval iteration {iteration} of at most {max_iterations}. Choose the next step of the "
        "verification loop."), "criteria": NEXT_ACTIONS}
    state = {"claim": _claim_state(claim), "passages": [{"id": p["id"], "source": p["location"], "text": p["text"]}
                                                       for p in passages]}
    with telemetry.span("evidence_assessment", **{"skill.name": "evidence_assessment",
                                                  "skill.version": ASSESSMENT_VERSION, "retrieval.iteration": iteration}):
        answers = await decide("evidence_assessment", state, questions)
    action, confidence = choice(answers["next_action"])
    relevance = {p["id"]: float(answers[f"relevant_{i}"]["noul"]) for i, p in enumerate(passages)}
    return Assessment(relevance, float(answers["sufficient"]["noul"]), action, confidence)


def next_state(assessment: Assessment, iteration: int, max_iterations: int) -> str:
    """Allowed transitions, enforced in code. 'Sufficient' needs at least one relevant passage;
    'exhausted' needs at least one reformulated query; a request for more evidence at the
    limit becomes 'iteration_limit'."""
    action = assessment.next_action
    if action in {"sufficient_verify", "sufficient_contradict"} and not assessment.relevant:
        action = "retrieve_more"
    if action == "exhausted" and iteration < 2:
        action = "retrieve_more"
    if action == "retrieve_more" and iteration >= max_iterations:
        return "iteration_limit"
    return action


# ---------------------------------------------------------------- agent contract

class Calculation(BaseModel):
    operation: Literal["percent_change", "ratio_percent"]
    a: float
    b: float


class AgentResult(BaseModel):
    evidence_ids: list[str]
    authoritative_value: float | None
    authoritative_unit: str | None
    calculation: Calculation | None
    assessment: Literal["supports", "contradicts", "insufficient", "conflicting"]
    explanation: str


@dataclass
class Session:
    """Everything one verification task knows. Created fresh for every claim (context isolation)."""
    claim: dict
    max_iterations: int
    iterations: int = 0
    state: str = "retrieve_more"
    pool: dict[str, dict] = field(default_factory=dict)
    trail: list[dict] = field(default_factory=list)
    echo: object = None
    sources: dict | None = None  # document_id -> version recorded by the preparation gate (set by code)
    def _claimed_number_in(self, query: str) -> bool:
        value = self.claim.get("value")
        return value is not None and numbers.mentions(query, value)

    async def search_reference(self, query: str) -> str:
        """Search approved, authoritative reference material. Returns passages and an evidence assessment."""
        if self.state != "retrieve_more":
            return json.dumps({"refused": f"Retrieval has ended ({self.state}). Give your final answer."})
        if self.iterations == 0 and self._claimed_number_in(query):
            return json.dumps({"refused": "Search for the metric, entity and period first, without the claimed value."})
        self.iterations += 1
        with telemetry.span("retrieval_iteration", **{"retrieval.iteration": self.iterations, "retrieval.query": query}):
            found = await search.retrieve_reference(query, reporting_period=self.claim.get("reporting_period"),
                                                    sources=self.sources, run_id=self.claim.get("run_id"),
                                                    claim_id=self.claim.get("claim_id"))
            ids = [self._evidence_id(e) for e in found]
            passages = list(self.pool.values())
            if passages:
                assessment = await assess_evidence(self.claim, passages, self.iterations, self.max_iterations)
                self.state = next_state(assessment, self.iterations, self.max_iterations)
                decision = {"next_action": assessment.next_action, "confidence": round(assessment.confidence, 3),
                            "sufficiency": round(assessment.sufficiency, 3), "relevant": assessment.relevant}
            else:
                self.state = "retrieve_more" if self.iterations < self.max_iterations else "iteration_limit"
                decision = {"next_action": "retrieve_more", "relevant": []}
        self.trail.append({"iteration": self.iterations, "query": query, "results": len(found),
                           "decision": decision, "state": self.state})
        if self.echo and self.state == "retrieve_more":
            self.echo(f"[VERIFY] {self.claim['claim_id']} - RETRIEVING MORE EVIDENCE")
        return json.dumps({"passages": [self.pool[i] for i in ids], "assessment": decision,
                           "state": self.state, "searches_left": self.max_iterations - self.iterations})

    def _evidence_id(self, e) -> str:
        """Short ids (E1, E2, ...) that a model can copy reliably; search keys are long base64 strings."""
        known = next((k for k, p in self.pool.items() if p["chunk_id"] == e.chunk_id), None)
        if known:
            return known
        key = f"E{len(self.pool) + 1}"
        self.pool[key] = {"id": key, "chunk_id": e.chunk_id, "location": e.location, "text": e.content,
                          "uri": e.source_uri, "document_id": e.document_id,
                          "document_version": e.document_version, "section": e.section}
        return key

    async def get_passage(self, evidence_id: str) -> str:
        """Return one retrieved passage by evidence id (E1, E2, ...)."""
        return json.dumps(self.pool.get(evidence_id.strip("[] "), {"error": "unknown evidence id"}))

    def calculate(self, operation: Literal["percent_change", "ratio_percent"], a: float, b: float) -> str:
        """Deterministic arithmetic: percent_change from a to b, or ratio_percent of a in b."""
        with telemetry.span("numerical_calculation", **{"calculation.operation": operation}):
            return f"{numbers.calculate(operation, a, b):.4f}"

    def compare(self, claimed_value: float, claimed_unit: str, authoritative_value: float,
                authoritative_unit: str) -> str:
        """Deterministic comparison of two normalised values (units such as 'EUR million', 'percent')."""
        claimed = numbers.normalise(claimed_value, claimed_unit)
        authoritative = numbers.normalise(authoritative_value, authoritative_unit)
        return json.dumps({"claimed": str(claimed), "authoritative": str(authoritative),
                           "match": numbers.matches(claimed, authoritative)})

    def tools(self) -> list:
        return [tool(self.search_reference), tool(self.get_passage), tool(self.calculate), tool(self.compare)]


# ---------------------------------------------------------------- verdict (deterministic)

def decide_verdict(claim: dict, session: Session, result: AgentResult | None) -> dict:
    """Turn the agent's findings into a verdict. Evidence must come from the retrieved pool and every
    authoritative number must literally appear in the cited evidence; arithmetic is redone here."""
    reason = session.state if session.state != "retrieve_more" else "agent_stopped_before_decision"
    out = {"verdict": UNRESOLVED, "termination_reason": reason, "calculation": None,
           "authoritative_value": None, "evidence": []}
    if result is None:
        return out
    cited = [session.pool[i] for i in dict.fromkeys(e.strip("[] ") for e in result.evidence_ids) if i in session.pool]
    out["evidence"] = cited
    if not cited or session.state not in {"sufficient_verify", "sufficient_contradict"}:
        return out
    evidence_text = " ".join(p["text"] for p in cited)
    if claim.get("value") is None:
        agrees = {"sufficient_verify": "supports", "sufficient_contradict": "contradicts"}[session.state]
        if result.assessment == agrees:
            out["verdict"] = VERIFIED if agrees == "supports" else CONTRADICTED
        return out
    claimed = numbers.normalise(claim["value"], claim.get("unit"))
    if result.calculation:
        c = result.calculation
        if not (numbers.mentions(evidence_text, c.a) and numbers.mentions(evidence_text, c.b)):
            return out
        value = numbers.calculate(c.operation, c.a, c.b)
        authoritative = numbers.Quantity(value, "percent")
        out["calculation"] = f"{c.operation}({c.a:g}, {c.b:g}) = {value:.2f}%"
    elif result.authoritative_value is not None and numbers.mentions(evidence_text, result.authoritative_value):
        authoritative = numbers.normalise(result.authoritative_value, result.authoritative_unit)
    else:
        return out
    out["authoritative_value"] = str(authoritative)
    out["verdict"] = VERIFIED if numbers.matches(claimed, authoritative) else CONTRADICTED
    return out


async def verify(claim: dict, max_iterations: int | None = None, timeout: float | None = None, echo=None,
                 sources: dict | None = None) -> dict:
    """Skill: claim verification. One claim in, one verification result out. Fresh agent and session.
    Its only retrieval tool reads the reference index; `sources` pins the approved versions for this review."""
    cfg = settings()
    max_iterations = max_iterations or cfg.max_retrieval_iterations
    session = Session(claim, max_iterations, echo=echo, sources=sources)
    agent = llm.agent("claim-verifier", llm.instructions("claim-verification"), session.tools(),
                      max_function_calls=max_iterations * 3 + 4)
    prompt = json.dumps({"claim_id": claim["claim_id"], "original_statement": claim["original_statement"],
                         "category": claim.get("classification"), **_claim_state(claim)}, ensure_ascii=False)
    started = time.perf_counter()
    result, error = None, None
    try:
        # The output cap stops a runaway generation from consuming the whole time budget.
        response = await asyncio.wait_for(agent.run(prompt, options={"response_format": AgentResult,
                                                                     "max_tokens": MAX_OUTPUT_TOKENS}),
                                          timeout or cfg.max_claim_seconds)
        llm.record_usage("claim_verification", response, started)
        result = response.value or AgentResult.model_validate_json(response.text)
    except TimeoutError:
        session.state = "timeout"
    except Exception as exc:  # recorded as Unresolved; the worker decides about retries for infrastructure errors
        error = f"{type(exc).__name__}: {exc}"
        session.state = "agent_error"
    outcome = decide_verdict(claim, session, result)
    return {
        "claim_id": claim["claim_id"],
        "verdict": outcome["verdict"],
        "original_claim": claim["original_statement"],
        "authoritative_value": outcome["authoritative_value"],
        "calculation": outcome["calculation"],
        "evidence_references": [{k: p[k] for k in ("id", "chunk_id", "location", "uri", "document_id",
                                                     "document_version", "text")} for p in outcome["evidence"]],
        "verification_explanation": result.explanation if result else (error or session.state),
        "agent_assessment": result.assessment if result else None,
        "retrieval_iterations": session.iterations,
        "termination_reason": outcome["termination_reason"],
        "retrieval_trail": session.trail,
        "duration_seconds": round(time.perf_counter() - started, 2),
    }
