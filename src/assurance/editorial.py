"""Skills 11-13: strategic alignment, corporate tone of voice and English language quality.

Deliberately simple: one structured model call per logical section, no tools, no loops.
Guidelines come from the approved master reference (versioned), not from the prompt files.
"""

import asyncio
import re
from typing import Literal

from pydantic import BaseModel

from . import llm, telemetry
from .documents import ParsedDocument, Section

STRATEGY_VERSION = "strategic-alignment@1.0.0"
TONE_VERSION = "tone-of-voice@1.0.0"
LANGUAGE_VERSION = "english-language@1.0.0"

FLAGGED = {"misaligned", "unsupported", "ambiguous"}


class StrategyAssessment(BaseModel):
    location: str
    original_passage: str
    classification: Literal["aligned", "misaligned", "unsupported", "ambiguous", "not_applicable"]
    strategic_position: str
    explanation: str
    suggested_revision: str


class StrategyResult(BaseModel):
    assessments: list[StrategyAssessment]


class ToneFinding(BaseModel):
    location: str
    original_passage: str
    guideline: str
    explanation: str
    suggested_revision: str


class ToneResult(BaseModel):
    findings: list[ToneFinding]


class LanguageFinding(BaseModel):
    location: str
    original_text: str
    error_type: Literal["spelling", "grammar", "punctuation", "british_english", "wording"]
    suggestion: str
    explanation: str


class LanguageResult(BaseModel):
    findings: list[LanguageFinding]


def guidelines(reference: ParsedDocument, version: str, *titles: str) -> str:
    """Versioned guideline text taken verbatim from the approved reference sections."""
    sections = [s for s in reference.sections if any(t in s.title for t in titles)]
    body = "\n\n".join(f"{s.title}\n" + "\n".join(b.text for b in s.blocks) for s in sections)
    return f"Source: {reference.title}, version {version}\n\n{body}"


def _prompt(section: Section) -> str:
    return f"Section: {section.title}\n\n{section.text}"


async def strategy(section: Section, positions: str) -> list[dict]:
    """Skill: strategic alignment. Returns one assessment per block of the section."""
    result = await llm.structured("strategic_alignment", f"{llm.instructions('strategic-alignment')}\n\n{positions}",
                                  _prompt(section), StrategyResult)
    return _located(section, result.assessments)


async def tone(section: Section, style_guide: str) -> list[dict]:
    """Skill: corporate tone of voice. Returns violations only."""
    result = await llm.structured("tone_of_voice", f"{llm.instructions('tone-of-voice')}\n\n{style_guide}",
                                  _prompt(section), ToneResult)
    return _located(section, result.findings)


def preserves_meaning(block_text: str, finding: LanguageFinding) -> bool:
    """Code guard: the quoted text must exist, the correction must change something and must not
    touch any figure."""
    digits = lambda s: re.findall(r"\d+", s)  # noqa: E731
    return (finding.original_text in block_text and finding.suggestion != finding.original_text
            and digits(finding.original_text) == digits(finding.suggestion))


async def language(section: Section, guard: bool = True) -> list[dict]:
    """Skill: English language quality. Returns errors only; corrections never alter figures
    (`guard=False` returns the raw model output, used to measure meaning preservation)."""
    result = await llm.structured("english_language", llm.instructions("english-language"), _prompt(section),
                                  LanguageResult)
    blocks = {b.location: b.text for b in section.blocks}
    return [f for f in _located(section, result.findings)
            if not guard or preserves_meaning(blocks[f["location"]], LanguageFinding(**f))]


def section_has(section: Section, location: str) -> bool:
    return any(b.location == location for b in section.blocks)


def _located(section: Section, items: list[BaseModel]) -> list[dict]:
    """Keep items that point at a block of this section; models sometimes echo the '[S1.P1]' prompt brackets."""
    found = [item.model_dump() | {"location": item.location.strip("[] ")} for item in items]
    return [f for f in found if section_has(section, f["location"])]


async def run(skill: str, document: ParsedDocument, reference: ParsedDocument, reference_version: str) -> list[dict]:
    """Run one editorial skill across all logical sections, each in its own model context."""
    span_name, version = {"strategy": ("strategic_alignment", STRATEGY_VERSION),
                          "tone": ("tone_of_voice", TONE_VERSION),
                          "language": ("english_language", LANGUAGE_VERSION)}[skill]
    with telemetry.span(span_name, **{"skill.name": span_name, "skill.version": version}) as span:
        if skill == "strategy":
            context = guidelines(reference, reference_version, "Strategic positions")
            results = await asyncio.gather(*(strategy(s, context) for s in document.sections))
        elif skill == "tone":
            context = guidelines(reference, reference_version, "tone of voice")
            results = await asyncio.gather(*(tone(s, context) for s in document.sections))
        else:
            results = await asyncio.gather(*(language(s) for s in document.sections))
        items = [item for section in results for item in section]
        span.set_attribute("review.items", len(items))
        return items
