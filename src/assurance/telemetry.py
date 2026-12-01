"""OpenTelemetry setup (Azure Monitor exporter + native Agent Framework instrumentation)
and a small per-skill usage ledger for reports. Token counts are only recorded when the
service returns them; nothing is estimated."""

import time
from collections import defaultdict
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.propagate import extract, inject

from .config import settings

tracer = trace.get_tracer("disclosure-assurance")
USAGE: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
_configured = False


def setup(service_name: str = "disclosure-assurance") -> None:
    global _configured
    if _configured:
        return
    _configured = True
    connection_string = settings().appinsights_connection_string
    if connection_string:
        from azure.monitor.opentelemetry import configure_azure_monitor
        from opentelemetry.sdk.resources import Resource

        configure_azure_monitor(
            connection_string=connection_string,
            resource=Resource.create({"service.name": service_name}),
            enable_live_metrics=False,
            sampling_ratio=1.0,  # an assurance trail is not sampled (the distro default is rate-limited)
        )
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
    usage = USAGE[skill]
    usage["invocations"] += 1
    usage["seconds"] += time.perf_counter() - started
    usage["model:" + model] = 1
    if input_tokens is not None:
        usage["input_tokens"] += input_tokens
    if output_tokens is not None:
        usage["output_tokens"] += output_tokens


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
