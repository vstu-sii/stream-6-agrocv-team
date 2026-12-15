"""Process-independent OpenTelemetry spans. The parent records worker timeouts too."""

import json
from contextlib import contextmanager
from pathlib import Path

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.trace import Status, StatusCode

from ml.contract import Fault


def attributes(span, data):
    for key, value in data.items():
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        if value is not None:
            span.set_attribute(key, value)


class Tracing:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a", encoding="utf-8")
        self.provider = TracerProvider(
            shutdown_on_exit=False, resource=Resource.create({"service.name": "agrocv.local"})
        )
        exporter = ConsoleSpanExporter(
            out=self.file, formatter=lambda s: s.to_json(indent=None) + "\n"
        )
        self.provider.add_span_processor(SimpleSpanProcessor(exporter))
        self.tracer = self.provider.get_tracer("agrocv.local")

    @contextmanager
    def attempt(self, info):
        with self.tracer.start_as_current_span(
            "agrocv.analysis", record_exception=False, set_status_on_exception=False
        ) as root:
            attributes(root, info)
            generation = None
            prompt_data = {}

            def record(data):
                nonlocal generation
                attributes(root, data)
                if "prompt" in data:
                    prompt_data.update(data)
                if data.get("generation_started"):
                    generation = self.tracer.start_span("qwen.generate")
                    attributes(generation, {**info, **prompt_data})
                if generation is not None:
                    attributes(generation, data)

            try:
                yield record
            except BaseException as exc:
                code = exc.code if isinstance(exc, Fault) else type(exc).__name__
                if isinstance(exc, Fault):
                    attributes(root, {"error_stage": exc.stage, "validation_reason": exc.reason})
                root.set_status(Status(StatusCode.ERROR, code))
                if generation is not None:
                    generation.set_status(Status(StatusCode.ERROR, code))
                raise
            else:
                root.set_status(Status(StatusCode.OK))
                if generation is not None:
                    generation.set_status(Status(StatusCode.OK))
            finally:
                if generation is not None:
                    generation.end()

    def rejected(self, fault, session_id, request_id=None):
        with self.tracer.start_as_current_span("agrocv.request_rejected") as span:
            attributes(
                span,
                {
                    "session_id": session_id,
                    "request_id": request_id,
                    "error_stage": fault.stage,
                    "http_status": fault.status,
                },
            )
            span.set_status(Status(StatusCode.ERROR, fault.code))

    def close(self):
        self.provider.shutdown()
        self.file.close()
