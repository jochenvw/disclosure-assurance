"""Deterministic numerical logic: parsing, normalisation, calculations and comparisons.

Models identify *which* figures matter; this module does the arithmetic (principle P10).
Northstar documents use European number formatting: "4,2" is 4.2 and "10.000" is 10000.
"""

import re
from dataclasses import dataclass

SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "bn": 1e9, "m": 1e6}
NUMBER = re.compile(r"(?<![\w.,])(?:FY)?\d{1,3}(?:\.\d{3})+(?:,\d+)?(?!\d)|(?:FY)?\d+(?:,\d+)?%?")


def parse_number(text: str) -> float:
    """'4,2' -> 4.2, '10.000' -> 10000, '17%' -> 17, '€680' -> 680."""
    cleaned = text.strip().lstrip("€$£").rstrip("%").replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", cleaned):
        cleaned = cleaned.replace(".", "")
    return float(cleaned.replace(",", "."))


@dataclass(frozen=True)
class Quantity:
    value: float
    dimension: str  # "EUR", "percent", "count"

    def __str__(self) -> str:
        if self.dimension == "EUR":
            return f"€{self.value / 1e6:,.0f} million" if self.value < 1e9 else f"€{self.value / 1e9:,.2f} billion"
        if self.dimension == "percent":
            return f"{self.value:g}%"
        return f"{self.value:,.0f}"


def normalise(value: float, unit: str | None) -> Quantity:
    """Normalise a value and a free-text unit ('EUR billion', '%', 'employees') to base units."""
    unit = (unit or "").lower()
    if "%" in unit or "percent" in unit:
        return Quantity(value, "percent")
    scale = next((factor for word, factor in SCALES.items() if re.search(rf"\b{word}\b", unit)), 1.0)
    dimension = "EUR" if any(token in unit for token in ("eur", "€")) else "count"
    return Quantity(value * scale, dimension)


def parse_quantity(text: str) -> Quantity | None:
    """'€4,2 billion' -> Quantity(4.2e9, 'EUR'); '30%' -> Quantity(30, 'percent')."""
    match = re.search(r"(€)?\s*(\d[\d.,]*)\s*(%|billion|million|thousand|bn)?", text)
    if not match:
        return None
    currency, number, unit = match.groups()
    return normalise(parse_number(number), f"{'EUR ' if currency else ''}{unit or ''}")


def percent_change(old: float, new: float) -> float:
    return (new - old) / old * 100


def ratio_percent(part: float, whole: float) -> float:
    return part / whole * 100


CALCULATIONS = {"percent_change": percent_change, "ratio_percent": ratio_percent}


def calculate(operation: str, a: float, b: float) -> float:
    return CALCULATIONS[operation](a, b)


def matches(claimed: Quantity, authoritative: Quantity, percent_tolerance: float = 0.5,
            relative_tolerance: float = 0.005) -> bool:
    """Equality with explicit tolerances: half a percentage point for rounded percentages,
    0.5% relative for amounts. Different dimensions never match."""
    if claimed.dimension != authoritative.dimension:
        return False
    if claimed.dimension == "percent":
        return abs(claimed.value - authoritative.value) <= percent_tolerance
    return abs(claimed.value - authoritative.value) <= relative_tolerance * max(abs(authoritative.value), 1)


@dataclass(frozen=True)
class Occurrence:
    location: str
    text: str
    value: float
    is_period: bool


def enumerate_numbers(blocks) -> list[Occurrence]:
    """Every numerical occurrence in the given blocks, found with a regex, not a model."""
    found = []
    for block in blocks:
        for match in NUMBER.finditer(block.text):
            token = match.group()
            is_period = token.startswith("FY") or bool(re.fullmatch(r"(19|20)\d\d", token))
            found.append(Occurrence(block.location, token, parse_number(token.removeprefix("FY")), is_period))
    return found


def mentions(text: str, number: float) -> bool:
    """True when `number` appears in `text`, in any formatting (used to ground cited evidence)."""
    return any(abs(parse_number(m.group().removeprefix("FY")) - number) < 1e-9 for m in NUMBER.finditer(text))
