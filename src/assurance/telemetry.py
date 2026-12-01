"""OpenTelemetry setup (Azure Monitor exporter + native Agent Framework instrumentation)
and a small per-skill usage ledger for reports. Token counts are only recorded when the
service returns them; nothing is estimated.

Correlation: `scope(...)` sets review.run_id / review.stage / skill.name / claim.id for the current
(async) context; every span started inside it - ours, Agent Framework's `chat` spans and Azure SDK
spans - and every log record carries those attributes. Every model call also emits one
`model_usage` log record with its token counts, on the trace of the call."""

import contextvars
import logging
import time
from collections import defaultdict
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.propagate import extract, inject
from opentelemetry.sdk.trace import SpanProcessor

from .config import settings

tracer = trace.get_tracer("disclosure-assurance")
log = logging.getLogger("assurance")
USAGE: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
_SCOPE: contextvars.ContextVar[dict] = contextvars.ContextVar("assurance_scope", default={})
_configured = False


@contextmanager
def scope(run_id: str | None = None, stage: str | None = None, skill: str | None = None, claim_id: str | None = None):
    """Correlation attributes for everything started in this context (nested scopes extend it)."""
    new = {"review.run_id": run_id, "review.stage": stage, "skill.name": skill, "claim.id": claim_id}
    token = _SCOPE.set({**_SCOPE.get(), **{k: v for k, v in new.items() if v is not None}})
    try:
        yield
    finally:
        _SCOPE.reset(token)


class _ScopeProcessor(SpanProcessor):
    def on_start(self, span, parent_context=None) -> None:
        for key, value in _SCOPE.get().items():
            if key not in (span.attributes or {}):
                span.set_attribute(key, value)


class _ScopeFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in _SCOPE.get().items():
            if not hasattr(record, key):
                setattr(record, key, value)
        return True


def setup(service_name: str = "disclosure-assurance") -> None:
    global _configured
    if _configured:
        return
    _configured = True
    connection_string = settings().appinsights_connection_string
    if connection_string:
        from azure.monitor.opentelemetry import configure_azure_monitor
        from opentelemetry.sdk.resources import Resource

        # The distro also tries the azure-ai-projects instrumentor, which warns that its experimental
        # flag is off. We do not use it: model spans come from Agent Framework instrumentation below.
        logging.getLogger("azure.ai.projects.telemetry._ai_project_instrumentor").setLevel(logging.ERROR)
        configure_azure_monitor(
            connection_string=connection_string,
            resource=Resource.create({"service.name": service_name}),
            enable_live_metrics=False,
            sampling_ratio=1.0,  # an assurance trail is not sampled (the distro default is rate-limited)
            logger_name="assurance",  # only this application's log records, not every library's
        )
    provider = trace.get_tracer_provider()
    if hasattr(provider, "add_span_processor"):
        provider.add_span_processor(_ScopeProcessor())
    log.setLevel(logging.INFO)
    log.addFilter(_ScopeFilter())
    from agent_framework.observability import enable_instrumentation

    enable_instrumentation(enable_sensitive_data=settings().enable_sensitive_telemetry)


def shutdown() -> None:
    provider = trace.get_tracer_provider()
    if hasattr(provider, "force_flush"):
        provider.force_flush()


@contextmanager
def span(name: str, context=None, **attributes):
    with tracer.start_as_current_span(name, context=context) as current:
        for key, value in attributes.items():
            if value is not None:
                current.set_attribute(key, value)
        yield current


def record(skill: str, model: str, started: float, input_tokens=None, output_tokens=None) -> None:
    seconds = time.perf_counter() - started
    usage = USAGE[skill]
    usage["invocations"] += 1
    usage["seconds"] += seconds
    usage["model:" + model] = 1
    if input_tokens is not None:
        usage["input_tokens"] += input_tokens
    if output_tokens is not None:
        usage["output_tokens"] += output_tokens
    if input_tokens is None and output_tokens is None:  # retrieval calls, or a response without usage
        return
    # One record per model call, on the caller's trace and scope: the source for token KQL.
    log.info("model_usage", extra={
        "skill.name": _SCOPE.get().get("skill.name", skill), "usage.skill": skill, "gen_ai.request.model": model,
        "gen_ai.usage.input_tokens": input_tokens or 0, "gen_ai.usage.output_tokens": output_tokens or 0,
        "usage.duration_ms": round(seconds * 1000)})


def echo(inner=print):
    """Wrap a progress printer so every progress line is also a correlated log record."""
    def emit(message: str) -> None:
        inner(message)
        log.info(message)
    return emit


def current_trace_id() -> str:
    return format(trace.get_current_span().get_span_context().trace_id, "032x")


def carrier() -> dict:
    """W3C trace context for queue messages."""
    headers: dict = {}
    inject(headers)
    return headers


def context_from(headers: dict):
    """Continue the producer's trace on the consumer side of the queue."""
    return extract(headers)
