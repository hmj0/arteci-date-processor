import logging

from opentelemetry import trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from app.config import settings


def _build_resource() -> Resource:
    """Identité du service dans SigNoz."""
    return Resource.create(
        {
            "service.name": settings.OTEL_SERVICE_NAME,
            "service.version": "0.1.0",
        }
    )


def setup_telemetry(app) -> None:
    """
    Configure OpenTelemetry pour l'application :
    - Traces : exportées vers SigNoz (OTLP) ou la console en mode debug
    - Instrumentation automatique de FastAPI (un span par requête HTTP)
    """
    resource = _build_resource()
    provider = TracerProvider(resource=resource)

    if settings.OTEL_EXPORTER_OTLP_ENDPOINT:
        exporter = OTLPSpanExporter(endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT, insecure=True)
    else:
        exporter = ConsoleSpanExporter()

    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app)


def get_tracer(name: str):
    """Retourne un tracer pour créer des spans manuels."""
    return trace.get_tracer(name)


def setup_logging() -> None:
    """
    Configure les logs structurés : niveau de sévérité, timestamp,
    et contexte de la requête. Si un endpoint OTLP est défini, les logs
    sont aussi exportés vers SigNoz (corrélés aux traces via trace_id).
    """
    logging.basicConfig(
        level=logging.INFO,
        format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", '
               '"logger": "%(name)s", "message": "%(message)s"}',
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    if settings.OTEL_EXPORTER_OTLP_ENDPOINT:
        logger_provider = LoggerProvider(resource=_build_resource())
        log_exporter = OTLPLogExporter(endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT, insecure=True)
        logger_provider.add_log_record_processor(BatchLogRecordProcessor(log_exporter))
        set_logger_provider(logger_provider)

        # Branche le logging Python standard sur l'export OTLP
        otel_handler = LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
        logging.getLogger().addHandler(otel_handler)