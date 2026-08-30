import os
import time
import random
import logging

from contextlib import asynccontextmanager

import psycopg2
import psycopg2.extras
from fastapi import FastAPI, HTTPException
from pythonjsonlogger import jsonlogger

#Importamos el SDK de OTel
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

from prometheus_client import start_http_server

#Definimos las variables de entorno que trabajaremos en el service-b
OTEL_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
PROMETHEUS_PORT = int(os.getenv("PROMETHEUS_PORT", "9091"))
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "appdb")
DB_USER = os.getenv("DB_USER", "app")
DB_PASSWORD = os.getenv("DB_PASSWORD", "secret")
ENV = os.getenv("ENV", "development")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")

#Creamos un cache en Memoria
inventory_cache = {}
inventory_requests_total = None
inventory_query_duration = None

#Creamos nuestro Logging estructurado con trace_id
logger = logging.getLogger("service-b")

# Formatter JSON que inyecta trace_id/span_id desde el contexto OTel actual.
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

#Vamos a configurar nuestro OTel
def setup_otel():
    if os.getenv("OTEL_ENABLED", "true").lower() != "true":
        return None
    resource = Resource.create({
        SERVICE_NAME: "service-b",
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
        # Histograma con buckets explícitos en segundos reales.
        views=[
            View(
                instrument_name="inventory_query_duration_seconds",
                aggregation=ExplicitBucketHistogramAggregation(
                    boundaries=[0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5,
                                0.75, 1, 2.5, 5]
                ),
            )
        ]
    )
    metrics.set_meter_provider(meter_provider)

    start_http_server(PROMETHEUS_PORT)

    # Crear instrumentos de métricas
    meter = metrics.get_meter("service-b")
    global inventory_requests_total, inventory_query_duration
    inventory_requests_total = meter.create_counter(
        "inventory_requests_total",
        description="Total inventory requests",
        unit="1"
    )
    inventory_query_duration = meter.create_histogram(
        "inventory_query_duration_seconds",
        description="Inventory query duration",
        unit="s"
    )

    # Auto-instrumentación
    Psycopg2Instrumentor().instrument()

    return tracer_provider

#Lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    tracer_provider = setup_otel()
    yield

app = FastAPI(title="service-b", version=APP_VERSION, lifespan=lifespan)
FastAPIInstrumentor().instrument_app(app)

# Conexion a Bas de datos
def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD
    )

# Creamos nuestros endpoints del service-b
@app.get("/health")
def health():
    return {"status": "healthy", "service": "service-b"}

@app.get("/inventory/{product_id}")
def get_inventory(product_id: str):
    tracer = trace.get_tracer("service-b")
    start_time = time.time()

    with tracer.start_as_current_span("inventory.check", attributes={"product_id": product_id}):
        # Buscamos en cache si tenemos el producto a consultar
        if product_id in inventory_cache:
            logger.info(f"Cache hit for {product_id}", extra={"product_id": product_id, "cache_hit": True})
            if inventory_requests_total is not None:
                inventory_requests_total.add(1, {"cache_hit": "true"})
            if inventory_query_duration is not None:
                inventory_query_duration.record(time.time() - start_time)
            return inventory_cache[product_id]

        # Buscamos contra base de datos, tambien le colocamos time.sleep para simular latencia
        with tracer.start_as_current_span("inventory.db.fetch"):
            time.sleep(random.uniform(0.01, 0.15))
            conn = get_db_connection()
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("SELECT * FROM inventory WHERE product_id = %s", (product_id,))
            result = cur.fetchone()
            cur.close()
            conn.close()

        if not result:
            raise HTTPException(status_code=404, detail="Product not found")

        inventory_data = dict(result)
        inventory_cache[product_id] = inventory_data
        logger.info(f"Inventory fetched for {product_id}", extra={"product_id": product_id, "cache_hit": False})
        if inventory_requests_total is not None:
            inventory_requests_total.add(1, {"cache_hit": "false"})
        if inventory_query_duration is not None:
            inventory_query_duration.record(time.time() - start_time)
        return inventory_data

@app.post("/inventory/{product_id}/reserve")
def reserve_inventory(product_id: str, quantity: int = 1):
    # Lógica de negocio con custom spans
    tracer = trace.get_tracer("service-b")
    with tracer.start_as_current_span("inventory.reserve",
        attributes={
            "product.id":        product_id,
            "reservation.units": quantity,
        }
     ) as span:
        logger.info("Reservando de inventario", extra={"product_id": product_id, "quantity": quantity})

        with tracer.start_as_current_span("inventory.validate.stock") as val_span:
            time.sleep(random.uniform(0.005, 0.02))
            available = random.randint(0, 100)
            val_span.set_attribute("stock.available", available)

            if available < quantity:
                val_span.set_status(trace.StatusCode.ERROR, "Insufficient stock")
                span.set_status(trace.StatusCode.ERROR, "Reservation failed")
                raise HTTPException(status_code=409, detail="Insufficient stock")

        span.set_attribute("reservation.approved", True)
        span.set_status(trace.StatusCode.OK)

        # Invalidar cache
        inventory_cache.pop(product_id, None)

        return {"reserved": quantity, "product_id": product_id, "status": "confirmed"}
