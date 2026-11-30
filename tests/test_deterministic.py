"""Deterministic logic only: no Azure, no models. Run with `uv run pytest`."""

import sys

import pytest

from assurance import numbers
from assurance.config import ROOT
from assurance.documents import DRAFT_PATH, REFERENCE_PATH, parse
from assurance.editorial import LanguageFinding, preserves_meaning
from assurance.evaluation import annotations, match_claims, ratio
from assurance.consistency import check, grouped_pairs
from assurance.ledger import COMPLETED, FAILED, PENDING
from assurance.verification import (CONTRADICTED, UNRESOLVED, VERIFIED, AgentResult, Assessment, Calculation,
                                    Session, decide_verdict, next_state)
from assurance.workflow import EXECUTION_COMPLETE, completion_gate

sys.path.insert(0, str(ROOT / "function"))
import metadata_skill  # noqa: E402


# ---------------------------------------------------------------- numbers

@pytest.mark.parametrize("text, value", [("4,2", 4.2), ("10.000", 10000), ("17%", 17), ("€680", 680), ("1.234,5", 1234.5)])
def test_parse_number_european_format(text, value):
    assert numbers.parse_number(text) == value


def test_normalise_scales_and_dimensions():
    assert numbers.normalise(4.2, "EUR billion") == numbers.Quantity(4.2e9, "EUR")
    assert numbers.normalise(62, "%") == numbers.Quantity(62, "percent")
    assert numbers.normalise(10000, "employees") == numbers.Quantity(10000, "count")


def test_matches_uses_tolerances_and_never_mixes_dimensions():
    assert numbers.matches(numbers.Quantity(16.7, "percent"), numbers.Quantity(17, "percent"))
    assert not numbers.matches(numbers.Quantity(18, "percent"), numbers.Quantity(17, "percent"))
    assert not numbers.matches(numbers.Quantity(17, "percent"), numbers.Quantity(17, "count"))


def test_percent_change():
    assert numbers.calculate("percent_change", 3.6, 4.2) == pytest.approx(16.667, abs=1e-3)


def test_enumerate_numbers_marks_reporting_periods():
    from assurance.documents import Block
    found = numbers.enumerate_numbers([Block("S1.P1", "Revenue in FY2026 was €4,2 billion, up 17%.")])
    assert [(o.text, o.is_period) for o in found] == [("FY2026", True), ("4,2", False), ("17%", False)]


# ---------------------------------------------------------------- documents and golden data

def test_documents_parse_into_stable_locations():
    draft, reference = parse(DRAFT_PATH), parse(REFERENCE_PATH)
    assert draft.sections and reference.sections
    assert all(b.location.startswith(s.id) for s in draft.sections for b in s.blocks)


def test_golden_annotations_point_at_real_draft_locations():
    draft, truth = parse(DRAFT_PATH), annotations()
    locations = {e["location"] for e in truth["expected_claims"]}
    locations |= {loc for e in truth["deliberate_errors"] for loc in e["locations"]}
    assert all(draft.block(loc) for loc in locations), [loc for loc in locations if not draft.block(loc)]
    for m in truth["mutations"]:
        assert m["find"] in draft.block(m["location"]).text


def test_match_claims_uses_each_extracted_claim_once():
    expected = [{"location": "S2.P1", "value": 4.2}, {"location": "S2.P1", "value": 4.2}, {"location": "S1.P1", "value": None}]
    extracted = [{"location": "S2.P1", "value": 4.2}, {"location": "S1.P1", "value": None}]
    assert match_claims(expected, extracted) == 2
    assert ratio(1, 0) is None


# ---------------------------------------------------------------- verification loop and verdict

def assessment(action: str, relevant: bool = True) -> Assessment:
    return Assessment({"P1": 0.9 if relevant else 0.1}, 0.9, action, 0.9)


def test_next_state_enforces_allowed_transitions():
    assert next_state(assessment("sufficient_verify", relevant=False), 1, 3) == "retrieve_more"
    assert next_state(assessment("exhausted"), 1, 3) == "retrieve_more"
    assert next_state(assessment("exhausted"), 2, 3) == "exhausted"
    assert next_state(assessment("retrieve_more"), 3, 3) == "iteration_limit"
    assert next_state(assessment("conflicting"), 1, 3) == "conflicting"


CLAIM = {"claim_id": "C001", "value": 17, "unit": "%"}
EVIDENCE = {"P1": {"id": "P1", "text": "Revenue grew from €3,6 billion in FY2025 to €4,2 billion in FY2026."}}


def session(state: str) -> Session:
    return Session(CLAIM, 3, iterations=1, state=state, pool=dict(EVIDENCE))


def agent(**fields) -> AgentResult:
    return AgentResult(**({"evidence_ids": ["P1"], "authoritative_value": None, "authoritative_unit": None,
                           "calculation": None, "assessment": "supports", "explanation": ""} | fields))


def test_verdict_recomputes_arithmetic_in_code():
    result = decide_verdict(CLAIM, session("sufficient_verify"), agent(calculation=Calculation(operation="percent_change", a=3.6, b=4.2)))
    assert result["verdict"] == VERIFIED
    wrong = decide_verdict(CLAIM | {"value": 25}, session("sufficient_contradict"),
                           agent(calculation=Calculation(operation="percent_change", a=3.6, b=4.2)))
    assert wrong["verdict"] == CONTRADICTED


def test_verdict_rejects_numbers_not_in_cited_evidence():
    result = decide_verdict(CLAIM, session("sufficient_verify"), agent(calculation=Calculation(operation="percent_change", a=3.5, b=4.2)))
    assert result["verdict"] == UNRESOLVED


@pytest.mark.parametrize("state", ["exhausted", "iteration_limit", "conflicting", "retrieve_more"])
def test_exhaustion_and_limits_are_unresolved(state):
    result = decide_verdict(CLAIM, session(state), agent(calculation=Calculation(operation="percent_change", a=3.6, b=4.2)))
    assert result["verdict"] == UNRESOLVED


def test_verdict_ignores_evidence_outside_the_retrieved_pool():
    assert decide_verdict(CLAIM, session("sufficient_verify"), agent(evidence_ids=["INVENTED"]))["verdict"] == UNRESOLVED


# ---------------------------------------------------------------- completion gate

def claim(claim_id, status, verdict=None, external=True):
    return {"claim_id": claim_id, "status": status, "verdict": verdict,
            "verification_methods": ["external_reference"] if external else ["internal_consistency"]}


STAGES = dict.fromkeys(["consistency", "strategy", "tone", "language"], COMPLETED)


def test_gate_complete_only_when_every_task_is_terminal():
    done = [claim("C1", COMPLETED, VERIFIED), claim("C2", COMPLETED, UNRESOLVED), claim("C3", COMPLETED, external=False)]
    gate = completion_gate(done, STAGES)
    assert gate["execution_status"] == EXECUTION_COMPLETE and gate["coverage"] == 1.0
    assert gate["claims_unresolved"] == ["C2"] and gate["human_review_required"]
    assert completion_gate(done + [claim("C4", PENDING)], STAGES)["outstanding_verification_tasks"] == ["C4"]
    assert completion_gate(done + [claim("C4", FAILED)], STAGES)["execution_status"] != EXECUTION_COMPLETE
    assert completion_gate(done, STAGES | {"language": FAILED})["execution_status"] != EXECUTION_COMPLETE


# ---------------------------------------------------------------- internal consistency

TEAM = [
    {"claim_id": "C1", "value": 62, "unit": "%", "source_location": "S3.P2", "original_statement": "62% women",
     "subject": "Engineering Team A", "metric": "share of women", "reporting_period": "FY2026", "population": "team"},
    {"claim_id": "C2", "value": 45, "unit": "%", "source_location": "S3.P2", "original_statement": "45% men",
     "subject": "Engineering Team A", "metric": "share of men", "reporting_period": "FY2026", "population": "team"},
]


def test_complementary_shares_over_100_percent_are_flagged():
    relation = {"relation": "complementary", "same_scope": 0.9, "probability": 0.9}
    assert check(*TEAM, relation)["check"] == "shares_at_most_100"
    assert check(*TEAM, relation | {"same_scope": 0.1}) is None
    assert check(*TEAM, relation | {"relation": "unrelated"}) is None


def test_equivalent_claims_with_different_values_are_flagged():
    a, b = TEAM[0], TEAM[0] | {"claim_id": "C3", "value": 58}
    assert check(a, b, {"relation": "equivalent", "same_scope": 0.9, "probability": 0.9})["check"] == "equal_values"
    assert grouped_pairs([a, b]) == {frozenset({"C1", "C3"})}


# ---------------------------------------------------------------- editorial guard

def test_language_guard_never_changes_figures():
    block = "Revenue was €4,2 billion and the team recieved awards."
    finding = lambda original, suggestion: LanguageFinding(location="S1.P1", original_text=original, suggestion=suggestion,  # noqa: E731
                                                           error_type="spelling", explanation="")
    assert preserves_meaning(block, finding("recieved", "received"))
    assert not preserves_meaning(block, finding("€4,2 billion", "€4,3 billion"))
    assert not preserves_meaning(block, finding("not in text", "fixed"))


# ---------------------------------------------------------------- metadata enrichment skill

def test_metadata_skill_chunks_on_numbered_headings():
    chunks = metadata_skill.split_sections("Title\n1. Purpose\nText.\n2. Approved financial figures\nRevenue €4,2 billion.")
    assert [c["section"] for c in chunks] == ["Preamble", "1. Purpose", "2. Approved financial figures"]
    assert [c["ordinal"] for c in chunks] == [0, 1, 2]


def test_metadata_skill_never_emits_trusted_fields():
    payload = {"answers": {"category": {"choice": "financial", "probabilities": {"financial": 0.9, "other": 0.1}},
                           "entity": {"choice": "northstar_group"}}}
    enriched = metadata_skill.enrich("1. Figures\nRevenue.", call=lambda body: payload)
    assert enriched[0]["content_category"] == "financial" and enriched[0]["category_confidence"] == 0.9
    assert not {"authority", "approval_status", "document_version"} & set(enriched[0])
