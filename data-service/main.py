import os
import time
import random
import logging

from contextlib import asynccontextmanager

import psycopg2
import psycopg2.extras
from fastapi import FastAPI, HTTPException
from pythonjsonlogger import jsonlogger

from opentelemetry import trace, metrics
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import View, ExplicitBucketHistogramAggregation
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.resources import Resource, SERVICE_NAME, SERVICE_VERSION
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.psycopg2 import Psycopg2Instrumentor

# Logs por OTLP (se reenvian a Cloud Logging en el despliegue GCP)
from opentelemetry._logs import set_logger_provider
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter

from prometheus_client import start_http_server

OTEL_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
PROMETHEUS_PORT = int(os.getenv("PROMETHEUS_PORT", "9092"))
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "appdb")
DB_USER = os.getenv("DB_USER", "app")
DB_PASSWORD = os.getenv("DB_PASSWORD", "secret")
ENV = os.getenv("ENV", "development")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")

# Porcentaje de errores simulados (0-100). Se usa en el experimento E4-2.
FAILURE_RATE = int(os.getenv("DATA_SERVICE_ERROR_RATE", "0"))

data_service_requests_total = None
data_service_query_duration = None

logger = logging.getLogger("data-service")


class OtelJsonFormatter(jsonlogger.JsonFormatter):
    def add_fields(self, log_record, record, message_dict):
        super().add_fields(log_record, record, message_dict)
        span = trace.get_current_span()
        ctx = span.get_span_context()
        if ctx.is_valid:
            log_record["trace_id"] = format(ctx.trace_id, "032x")
            log_record["span_id"] = format(ctx.span_id, "016x")


def setup_logging():
    handler = logging.StreamHandler()
    formatter = OtelJsonFormatter(
        fmt="%(asctime)s %(levelname)s %(message)s",
        rename_fields={"asctime": "timestamp", "levelname": "level", "message": "message"}
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def setup_otel():
    if os.getenv("OTEL_ENABLED", "true").lower() != "true":
        return None
    resource = Resource.create({
        SERVICE_NAME: "data-service",
        SERVICE_VERSION: APP_VERSION,
        "deployment.environment": ENV,
    })

    tracer_provider = TracerProvider(resource=resource)
    otlp_span_exporter = OTLPSpanExporter(endpoint=OTEL_ENDPOINT, insecure=True)
    tracer_provider.add_span_processor(BatchSpanProcessor(otlp_span_exporter))
    trace.set_tracer_provider(tracer_provider)

    prometheus_reader = PrometheusMetricReader()
    otlp_metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=OTEL_ENDPOINT, insecure=True),
        export_interval_millis=15000
    )
    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[prometheus_reader, otlp_metric_reader],
        views=[
            View(
                instrument_name="data_service_query_duration_seconds",
                aggregation=ExplicitBucketHistogramAggregation(
                    boundaries=[0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5,
                                0.75, 1, 2.5, 5]
                ),
            )
        ]
    )
    metrics.set_meter_provider(meter_provider)

    start_http_server(PROMETHEUS_PORT)

    meter = metrics.get_meter("data-service")
    global data_service_requests_total, data_service_query_duration
    data_service_requests_total = meter.create_counter(
        "data_service_requests_total",
        description="Total analytics requests",
        unit="1"
    )
    data_service_query_duration = meter.create_histogram(
        "data_service_query_duration_seconds",
        description="Analytics query duration",
        unit="s"
    )

    # Crea spans de base de datos con db.system, db.operation, db.statement, etc.
    Psycopg2Instrumentor().instrument()

    # Logs: ademas del JSON en consola, se reenvian por OTLP (Cloud Logging en GCP).
    log_provider = LoggerProvider(resource=resource)
    log_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=OTEL_ENDPOINT, insecure=True))
    )
    set_logger_provider(log_provider)
    logging.getLogger("data-service").addHandler(LoggingHandler(level=logging.INFO))

    return tracer_provider


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    setup_otel()
    yield


app = FastAPI(title="data-service", version=APP_VERSION, lifespan=lifespan)
FastAPIInstrumentor().instrument_app(app)


def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD
    )


@app.get("/health")
def health():
    return {"status": "healthy", "service": "data-service"}


# Endpoint de inyeccion de fallos: permite activar el 10% de errores en vivo
# sin reiniciar el contenedor (se usa en el experimento E4-2).
@app.post("/admin/failures")
def set_failure_rate(pct: int = 0):
    global FAILURE_RATE
    FAILURE_RATE = max(0, min(100, pct))
    logger.info("Failure rate actualizado", extra={"failure_rate": FAILURE_RATE})
    return {"error_rate": FAILURE_RATE}


@app.get("/analytics/{product}")
def get_analytics(product: str):
    tracer = trace.get_tracer("data-service")
    start_time = time.time()

    # Simula el porcentaje de errores configurado (E4-2).
    if FAILURE_RATE > 0 and random.randint(1, 100) <= FAILURE_RATE:
        span = trace.get_current_span()
        span.set_status(trace.StatusCode.ERROR, "simulated service failure")
        logger.error("Falla simulada en data-service", extra={"product": product})
        if data_service_requests_total is not None:
            data_service_requests_total.add(1, {"result": "error"})
        raise HTTPException(status_code=503, detail="Simulated analytics failure")

    with tracer.start_as_current_span("analytics.query",
                                      attributes={"product": product}):
        time.sleep(random.uniform(0.01, 0.1))
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(
            "SELECT COUNT(*) AS orders, COALESCE(SUM(quantity), 0) AS total_quantity "
            "FROM orders WHERE product = %s",
            (product,)
        )
        agg = cur.fetchone()
        cur.execute("SELECT * FROM inventory WHERE product_id = %s", (product,))
        inventory_row = cur.fetchone()
        cur.close()
        conn.close()

    result = {
        "product": product,
        "orders": int(agg["orders"]),
        "total_quantity": int(agg["total_quantity"]),
        "inventory": dict(inventory_row) if inventory_row else None,
    }

    if data_service_requests_total is not None:
        data_service_requests_total.add(1, {"result": "ok"})
    if data_service_query_duration is not None:
        data_service_query_duration.record(time.time() - start_time)

    logger.info("Analytics generado", extra={"product": product, "orders": result["orders"]})
    return result