"""Minimal client for Microsoft-Decision-1.1 (Foundry decision API, Entra ID auth)."""

import asyncio
import json
import time
from functools import cache

import httpx
from azure.identity import DefaultAzureCredential

from . import telemetry
from .config import settings

SCOPE = "https://cognitiveservices.azure.com/.default"


@cache
def _credential() -> DefaultAzureCredential:
    return DefaultAzureCredential()


async def decide(skill: str, state, questions: dict, retries: int = 4) -> dict:
    """Ask typed questions about `state`. Returns the `answers` object."""
    cfg = settings()
    body = {"model": cfg.decision_deployment, "state": state if isinstance(state, str) else json.dumps(state), "questions": questions}
    url = f"{cfg.foundry_endpoint}/providers/microsoft/v1/systemone"
    with telemetry.span("decision_model", **{"skill.name": skill, "gen_ai.request.model": cfg.decision_deployment}) as span:
        started = time.perf_counter()
        async with httpx.AsyncClient(timeout=60) as http:
            for attempt in range(retries + 1):
                token = _credential().get_token(SCOPE).token
                response = await http.post(url, json=body, headers={"Authorization": f"Bearer {token}"})
                if response.status_code not in {429, 500, 502, 503} or attempt == retries:
                    break
                retry_ms = response.headers.get("retry-after-ms")
                await asyncio.sleep(float(retry_ms) / 1000 if retry_ms else 2**attempt)
        response.raise_for_status()
        payload = response.json()
        usage = payload.get("usage") or {}
        telemetry.record(skill, cfg.decision_deployment, started, usage.get("input_tokens"), usage.get("output_tokens"))
        answers = payload["answers"]
        for name, answer in answers.items():
            if "choice" in answer:
                span.set_attribute(f"decision.{name}", answer["choice"])
            elif "noul" in answer:
                span.set_attribute(f"decision.{name}", answer["noul"])
        if usage:
            span.set_attribute("gen_ai.usage.input_tokens", usage.get("input_tokens", 0))
            span.set_attribute("gen_ai.usage.output_tokens", usage.get("output_tokens", 0))
        return answers


def choice(answer: dict) -> tuple[str, float]:
    probabilities = answer.get("probabilities") or {}
    return answer["choice"], float(probabilities.get(answer["choice"], 0.0))
