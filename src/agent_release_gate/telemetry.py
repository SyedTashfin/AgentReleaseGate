"""Local, opt-in OpenTelemetry tracing. Never exports prompts, arguments or customer data."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

_provider = ContextVar("release_gate_trace_provider", default=None)


class _ScopedTracer:
    def start_as_current_span(self, name, **kwargs):
        provider = _provider.get()
        active = provider.get_tracer("agent-release-gate") if provider else trace.get_tracer("agent-release-gate")
        return active.start_as_current_span(name, **kwargs)


tracer = _ScopedTracer()


@contextmanager
def local_trace(path: Path):
    # A CLI process owns one provider. No global installation for library import,
    # no external collector, and no ambient OTEL exporter configuration.
    with path.open("w", encoding="utf-8") as stream:
        provider = TracerProvider(resource=Resource({"service.name": "agent-release-gate"}))
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(
            out=stream, formatter=lambda span: span.to_json(indent=None) + "\n")))
        token = _provider.set(provider)
        try:
            yield
        finally:
            _provider.reset(token)
            provider.shutdown()


def traced_tool(func):
    @wraps(func)
    def wrapped(self, *args, **kwargs):
        with tracer.start_as_current_span("retail." + func.__name__, record_exception=False, set_status_on_exception=False) as span:
            span.set_attribute("agent.tool.name", func.__name__)
            try:
                result = func(self, *args, **kwargs)
            except Exception:
                span.set_status(trace.StatusCode.ERROR)
                raise
            span.set_attribute("agent.tool.outcome", result["status"])
            return result
    return wrapped
