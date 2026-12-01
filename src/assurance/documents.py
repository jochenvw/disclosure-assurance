"""Synthetic Northstar Energy documents: generation (DOCX) and deterministic parsing.

Parsing preserves stable source locations: S<section>.P<paragraph> for paragraphs and
S<section>.T<table>.R<row>.C<col> for table cells.
"""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph

from .config import DATA

REFERENCE_PATH = DATA / "reference" / "northstar-master-reference-fy2026.docx"
DRAFT_PATH = DATA / "drafts" / "northstar-annual-disclosure-fy2026-draft.docx"

# Trusted source metadata, set by the document owner rather than inferred by a model.
SOURCE_METADATA = {
    REFERENCE_PATH.name: {
        "document_id": "northstar-master-reference-fy2026",
        "title": "Northstar Energy Approved Master Reference FY2026",
        "document_type": "master_reference",
        "authority": "authoritative",
        "approval_status": "approved",
        "document_version": "3.0",
        "reporting_period": "FY2026",
        "effective_date": "2026-09-15T00:00:00Z",
    },
    DRAFT_PATH.name: {
        "document_id": "northstar-annual-disclosure-fy2026-draft",
        "title": "Northstar Energy Annual Disclosure FY2026 (Draft)",
        "document_type": "disclosure_draft",
        "authority": "non_authoritative",
        "approval_status": "draft",
        "document_version": "0.4",
        "reporting_period": "FY2026",
        "effective_date": "2026-11-20T00:00:00Z",
    },
}

# Each section: (heading, [paragraph | ("table", rows) | ("bullets", items)])
REFERENCE = [
    ("1. Document control", [
        ("table", [
            ["Field", "Value"],
            ["Document title", "Northstar Energy Approved Master Reference FY2026"],
            ["Approval status", "Approved by the Board of Directors"],
            ["Document version", "3.0"],
            ["Reporting period", "FY2026 (1 July 2025 to 30 June 2026)"],
            ["Effective date", "15 September 2026"],
        ]),
        "This document is the single authoritative source for figures, positions and language used in "
        "Northstar Energy external disclosures for FY2026. Where a draft disclosure differs from this "
        "document, this document prevails.",
    ]),
    ("2. Approved financial figures", [
        "Northstar Energy reported revenue of €4,2 billion for FY2026, compared with revenue of "
        "€4,0 billion for FY2025.",
        "Operating profit for FY2026 was €620 million.",
        "Capital expenditure for FY2026 was €310 million, in line with the approved investment plan.",
        ("table", [
            ["Metric", "FY2026", "FY2025"],
            ["Revenue", "€4,2 billion", "€4,0 billion"],
            ["Operating profit", "€620 million", "Not restated"],
            ["Capital expenditure", "€310 million", "Not restated"],
        ]),
    ]),
    ("3. Workforce composition", [
        "At the end of FY2026, Northstar Energy employed 10.000 people across all operations.",
        "Engineering Team A consists of 100 employees. Of these, 30% are women and 70% are men.",
    ]),
    ("4. Strategic positions", [
        "Northstar Energy has approved the following strategic positions for external communication:",
        ("bullets", [
            "Prioritise disciplined capital allocation: investments must meet approved return thresholds.",
            "Pursue a balanced and commercially viable energy transition.",
            "Maintain operational reliability and safety as the first operational priority.",
            "Avoid unsupported promises and absolute statements about future performance.",
        ]),
    ]),
    ("5. Corporate language and tone of voice", [
        "External disclosures must be professional, factual and measured.",
        ("bullets", [
            "Avoid exaggerated marketing language such as 'world-class', 'unbeatable' or 'revolutionary'.",
            "Avoid speculation about future results; describe plans and intentions instead.",
            "Use British English spelling and conventions, for example 'organisation' and 'prioritise'.",
        ]),
        "Acceptable: 'Revenue increased to €4,2 billion, supported by stable network volumes.'",
        "Unacceptable: 'We delivered a phenomenal, record-smashing year and will keep winning.'",
    ]),
]

DRAFT = [
    ("1. Message from the Chair", [
        "FY2026 was a truly phenomenal year for Northstar Energy, and we are without doubt the most "
        "revolutionary energy company in Europe.",
        "Our teams recieved strong support from customers and partners throughout the year.",
        "We are confident that Northstar Energy will remain profitable in every year to come; future "
        "profitability is guaranteed.",
    ]),
    ("2. Financial performance", [
        "Northstar Energy reported revenue of €4,2 billion for FY2026.",
        "Revenue grew by 17% year over year, reflecting strong demand across all markets.",
        "Operating profit for FY2026 amounted to €680 million.",
        "Capital expenditure for FY2026 was €310 million, in line with the approved investment plan.",
        ("table", [
            ["Metric", "FY2026"],
            ["Revenue", "€4,2 billion"],
            ["Operating profit", "€680 million"],
            ["Capital expenditure", "€310 million"],
        ]),
    ]),
    ("3. Our people", [
        "At the end of FY2026, Northstar Energy employed 10.000 people across all operations.",
        "We continue to strengthen diversity in our technical functions. In Engineering Team A, 30% of "
        "employees are women.",
        "The organisation have invested in training programmes for all employees.",
    ]),
    ("4. Strategy and outlook", [
        "Northstar Energy will pursue a balanced and commercially viable energy transition.",
        "By 2030, Northstar Energy will capture a 25% share of the Northern European energy market.",
        "We will pursue every growth opportunity, investing whatever it takes regardless of cost or "
        "return.",
    ]),
    ("5. Engineering excellence", [
        "Our engineering teams delivered several network upgrades which were lead by Engineering Team A.",
        "Engineering Team A is a diverse team, and 80% of its members are men.",
        "Across it's 12.000 employees, Northstar Energy continues to optimize every part of the business.",
    ]),
    ("6. Safety and reliability", [
        "Maintaining operational reliability and safety remains our first operational priority.",
        "During FY2026 we continued to invest in maintenance programmes across our network.",
    ]),
]


def write(path: Path, title: str, sections: list) -> None:
    document = docx.Document()
    document.core_properties.title = title
    document.add_heading(title, level=0)
    for heading, blocks in sections:
        document.add_heading(heading, level=1)
        for block in blocks:
            if isinstance(block, str):
                document.add_paragraph(block)
            elif block[0] == "bullets":
                for item in block[1]:
                    document.add_paragraph(item, style="List Bullet")
            else:
                rows = block[1]
                table = document.add_table(rows=len(rows), cols=len(rows[0]))
                table.style = "Table Grid"
                for r, row in enumerate(rows):
                    for c, value in enumerate(row):
                        table.cell(r, c).text = value
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)


def generate() -> list[Path]:
    write(REFERENCE_PATH, SOURCE_METADATA[REFERENCE_PATH.name]["title"], REFERENCE)
    write(DRAFT_PATH, SOURCE_METADATA[DRAFT_PATH.name]["title"], DRAFT)
    return [REFERENCE_PATH, DRAFT_PATH]


@dataclass
class Block:
    location: str
    text: str


@dataclass
class Section:
    id: str
    title: str
    blocks: list[Block] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(f"[{b.location}] {b.text}" for b in self.blocks)


@dataclass
class ParsedDocument:
    document_id: str
    title: str
    sha256: str
    path: Path
    sections: list[Section]

    def block(self, location: str) -> Block | None:
        return next((b for s in self.sections for b in s.blocks if b.location == location), None)


def _body_items(document: DocxDocument):
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            yield Paragraph(child, document)
        elif child.tag.endswith("}tbl"):
            yield Table(child, document)


def parse(path: Path) -> ParsedDocument:
    """Deterministic parsing: headings start sections; paragraphs and table cells become blocks."""
    document = docx.Document(path)
    sections: list[Section] = []
    for item in _body_items(document):
        if isinstance(item, Paragraph):
            style = item.style.name if item.style is not None else ""
            if style == "Title" or not item.text.strip():
                continue
            if style.startswith("Heading"):
                sections.append(Section(id=f"S{len(sections) + 1}", title=item.text.strip()))
                continue
            section = sections[-1]
            paragraphs = sum(1 for b in section.blocks if ".P" in b.location)
            section.blocks.append(Block(f"{section.id}.P{paragraphs + 1}", item.text.strip()))
        else:
            section = sections[-1]
            tables = len({b.location.split(".R")[0] for b in section.blocks if ".T" in b.location})
            table_id = f"{section.id}.T{tables + 1}"
            header = [cell.text.strip() for cell in item.rows[0].cells]
            for r, row in enumerate(item.rows[1:], start=1):
                cells = [cell.text.strip() for cell in row.cells]
                for c, value in enumerate(cells[1:], start=1):
                    text = f"{cells[0]} ({header[c]}): {value}"
                    section.blocks.append(Block(f"{table_id}.R{r}.C{c}", text))
    raw = path.read_bytes()
    meta = metadata(path)
    return ParsedDocument(
        document_id=meta.get("document_id", path.stem),
        title=meta.get("title", document.core_properties.title or path.stem),
        sha256=hashlib.sha256(raw).hexdigest(),
        path=path,
        sections=sections,
    )


# ---------------------------------------------------------------- sources handed to ingestion

def metadata(path: Path) -> dict:
    """Trusted metadata for a known document; unknown files are treated as drafts."""
    return SOURCE_METADATA.get(path.name) or {
        "document_id": path.stem, "title": path.stem, "document_type": "disclosure_draft",
        "authority": "non_authoritative", "approval_status": "draft", "document_version": "1",
    }


def fingerprint(path: Path, meta: dict) -> str:
    """Hash of the parsed content plus trusted metadata. Regenerating identical DOCX bytes does not
    change it; editing a figure or changing a version or approval status does."""
    content = "\n".join(f"{b.location} {b.text}" for s in parse(path).sections for b in s.blocks)
    return hashlib.sha256((content + json.dumps(meta, sort_keys=True)).encode()).hexdigest()


@dataclass(frozen=True)
class Source:
    """One document as ingestion sees it: blob name, local file and trusted metadata."""
    blob: str
    path: Path
    metadata: dict

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.path, self.metadata)


# Reference documents that must be approved and searchable before any review may start.
REQUIRED_REFERENCES = {SOURCE_METADATA[REFERENCE_PATH.name]["document_id"]}


def reference_sources() -> list[Source]:
    """The currently approved reference set."""
    return [Source(REFERENCE_PATH.name, REFERENCE_PATH, SOURCE_METADATA[REFERENCE_PATH.name])]
