"""Reference metadata classification skill (Azure AI Search enrichment skill).

Purpose: split a reference document into section-sized chunks and classify each chunk
with Microsoft-Decision-1.1. Trusted fields (authority, approval status, version) are
never produced here: they come from source metadata, so a model cannot promote a document.

Input contract  (per record): {"text": str}
Output contract (per record): {"chunks": [{"section", "ordinal", "text",
                                           "content_category", "category_confidence",
                                           "business_entity"}]}
"""

import json
import os
import re
import urllib.request

SKILL_VERSION = "metadata-classification@1.0.0"

CATEGORIES = {
    "financial": "Financial figures: revenue, profit, capital expenditure, financial results",
    "workforce": "Workforce information: employee numbers, team composition, gender split",
    "strategy": "Strategic positions, priorities, capital allocation, energy transition",
    "writing_guidelines": "Corporate language, tone of voice and writing style rules",
    "other": "Document control, titles, approvals or anything else",
}

ENTITIES = {
    "northstar_group": "Northstar Energy as a whole (group level)",
    "engineering_team_a": "Engineering Team A specifically",
    "other": "No specific business entity",
}

HEADING = re.compile(r"^\d+\.\s+\S")


def split_sections(text: str, max_chars: int = 2000) -> list[dict]:
    """Deterministic chunking on numbered headings ("2. Approved financial figures")."""
    sections, title, lines = [], "Preamble", []
    for line in text.splitlines():
        if HEADING.match(line.strip()):
            sections.append((title, lines))
            title, lines = line.strip(), []
        lines.append(line)
    sections.append((title, lines))

    chunks = []
    for title, body in sections:
        body_text = "\n".join(body).strip()
        for start in range(0, len(body_text), max_chars):
            piece = body_text[start : start + max_chars]
            if piece:
                chunks.append({"section": title, "ordinal": len(chunks), "text": piece})
    return chunks


def decision_request(text: str) -> dict:
    return {
        "state": text,
        "questions": {
            "category": {
                "type": "choice",
                "instructions": "Which content category best describes this passage of a corporate reference document?",
                "criteria": CATEGORIES,
            },
            "entity": {
                "type": "choice",
                "instructions": "Which business entity is this passage primarily about?",
                "criteria": ENTITIES,
            },
        },
    }


def parse_decision(payload: dict) -> dict:
    answers = payload["answers"]
    category = answers["category"]
    return {
        "content_category": category["choice"],
        "category_confidence": round(max(category.get("probabilities", {}).values(), default=0.0), 3),
        "business_entity": answers["entity"]["choice"],
    }


def call_decision(body: dict) -> dict:
    """POST to the Foundry decision endpoint with a managed-identity token."""
    from azure.identity import DefaultAzureCredential

    token = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
    request = urllib.request.Request(
        os.environ["FOUNDRY_ENDPOINT"].rstrip("/") + "/providers/microsoft/v1/systemone",
        data=json.dumps({"model": os.environ["DECISION_DEPLOYMENT"], **body}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def classify(text: str, call=call_decision) -> dict:
    return parse_decision(call(decision_request(text)))


def enrich(text: str, call=call_decision) -> list[dict]:
    return [{**chunk, **classify(chunk["text"], call)} for chunk in split_sections(text)]
