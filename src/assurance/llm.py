"""Chat model access through Microsoft Agent Framework (Foundry project endpoint, Entra ID)."""

import re
import time
from functools import cache
from pathlib import Path

from agent_framework import Agent, FunctionInvocationConfiguration, Message
from agent_framework.foundry import FoundryChatClient
from azure.identity.aio import DefaultAzureCredential
from pydantic import BaseModel

from . import telemetry
from .config import settings

SKILLS_DIR = Path(__file__).parent / "skills"


QUESTION = re.compile(r"^## (\w+) \((choice|noul)\)\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
LABEL = re.compile(r"^- `(\w+)`: (.+)$", re.MULTILINE)


@cache
def instructions(skill: str) -> str:
    """Prompt body of an Agent Skill (skills/<skill>/SKILL.md), without the YAML front matter."""
    text = (SKILLS_DIR / skill / "SKILL.md").read_text(encoding="utf-8")
    return re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL).strip()


def questions(skill: str, **values) -> dict:
    """Decision questions of a Decision skill: each `## name (choice|noul)` section of its SKILL.md.
    The section text is the question; `- `label`: definition` lines are the choice criteria."""
    result = {}
    for name, kind, body in QUESTION.findall(instructions(skill)):
        text = " ".join(line.strip() for line in LABEL.sub("", body).splitlines() if line.strip())
        result[name] = {"type": kind, "instructions": text.format(**values)}
        if kind == "choice":
            result[name]["criteria"] = dict(LABEL.findall(body))
    return result


@cache
def credential() -> DefaultAzureCredential:
    return DefaultAzureCredential()


def client(max_function_calls: int | None = None) -> FoundryChatClient:
    config = FunctionInvocationConfiguration(max_function_calls=max_function_calls) if max_function_calls else None
    return FoundryChatClient(
        project_endpoint=settings().project_endpoint,
        model=settings().chat_deployment,
        credential=credential(),
        function_invocation_configuration=config,
    )


def record_usage(skill: str, response, started: float) -> None:
    usage = getattr(response, "usage_details", None) or {}
    telemetry.record(skill, settings().chat_deployment, started, usage.get("input_token_count"), usage.get("output_token_count"))


async def structured[T: BaseModel](skill: str, instructions: str, prompt: str, schema: type[T]) -> T:
    """Single structured-output model call. No agent loop: these skills need no tools."""
    with telemetry.scope(skill=skill), telemetry.span(f"skill.{skill}", **{"skill.name": skill}):
        started = time.perf_counter()
        response = await client().get_response(
            [Message("system", [instructions]), Message("user", [prompt])],
            options={"response_format": schema},
        )
        record_usage(skill, response, started)
        if response.value is None:
            return schema.model_validate_json(response.text)
        return response.value


def agent(name: str, instructions: str, tools: list, max_function_calls: int) -> Agent:
    """A fresh agent per task: no shared conversation history between tasks."""
    return Agent(client=client(max_function_calls), name=name, instructions=instructions, tools=tools)
