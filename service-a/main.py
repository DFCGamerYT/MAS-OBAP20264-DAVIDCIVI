import os
import time
import random
import logging
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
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
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.psycopg2 import Psycopg2Instrumentor

from prometheus_client import start_http_server

#Definimos las variables de entorno que trabajaremos en el service-a
OTEL_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
PROMETHEUS_PORT = int(os.getenv("PROMETHEUS_PORT", "9090"))
SERVICE_B_URL = os.getenv("SERVICE_B_URL", "http://localhost:8001")
DATA_SERVICE_URL = os.getenv("DATA_SERVICE_URL", "http://localhost:8002")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "appdb")
DB_USER = os.getenv("DB_USER", "app")
DB_PASSWORD = os.getenv("DB_PASSWORD", "secret")
ENV = os.getenv("ENV", "development")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")

# Logging estructurado
logger = logging.getLogger("service-a")
http_requests_total = None
http_request_duration = None
active_requests = None
http_degraded_responses = None

# Cliente httpx reutilizable hacia service-b: timeout por etapa y 1 reintento.
# Los timeouts son configurables por env (defaults compatibles con E1/E2).
SERVICE_B_CONNECT_TIMEOUT = float(os.getenv("SERVICE_B_CONNECT_TIMEOUT", "5.0"))
SERVICE_B_READ_TIMEOUT = float(os.getenv("SERVICE_B_READ_TIMEOUT", "5.0"))
SERVICE_B_WRITE_TIMEOUT = float(os.getenv("SERVICE_B_WRITE_TIMEOUT", "5.0"))
SERVICE_B_POOL_TIMEOUT = float(os.getenv("SERVICE_B_POOL_TIMEOUT", "5.0"))
_inventory_client = httpx.Client(
    timeout=httpx.Timeout(
        connect=SERVICE_B_CONNECT_TIMEOUT,
        read=SERVICE_B_READ_TIMEOUT,
        write=SERVICE_B_WRITE_TIMEOUT,
        pool=SERVICE_B_POOL_TIMEOUT,
    ),
    transport=httpx.HTTPTransport(retries=1),
)

# Cliente hacia data-service con la misma politica de timeout.
_analytics_client = httpx.Client(
    timeout=httpx.Timeout(connect=5.0, read=5.0, write=5.0, pool=5.0),
    transport=httpx.HTTPTransport(retries=1),
)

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

# Configuración OTel (similar a service-b)
def setup_otel():
    if os.getenv("OTEL_ENABLED", "true").lower() != "true":
        return None
    
    resource = Resource.create({
        SERVICE_NAME: "service-a",
        SERVICE_VERSION: APP_VERSION,
        "deployment.environment": ENV,
    })

    tracer_provider = TracerProvider(resource=resource)
    otlp_span_exporter = OTLPSpanExporter(endpoint=OTEL_ENDPOINT, insecure=True)
    tracer_provider.add_span_processor(BatchSpanProcessor(otlp_span_exporter))
    trace.set_tracer_provider(tracer_provider)

    start_http_server(PROMETHEUS_PORT)
    prometheus_reader = PrometheusMetricReader()
    otlp_metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=OTEL_ENDPOINT, insecure=True),
        export_interval_millis=15000
    )
    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[prometheus_reader, otlp_metric_reader],
        # Histograma con buckets explícitos en segundos reales (evita el p95
        # plano que se producía al interpretar los valores como milisegundos).
        views=[
            View(
                instrument_name="http_request_duration_seconds",
                aggregation=ExplicitBucketHistogramAggregation(
                    boundaries=[0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5,
                                0.75, 1, 2.5, 5, 7.5, 10]
                ),
            )
        ]
    )
    metrics.set_meter_provider(meter_provider)
    global http_requests_total, http_request_duration, active_requests, http_degraded_responses
    meter = metrics.get_meter("service-a")
    http_requests_total = meter.create_counter(
        "http_requests_total",
        description="Total HTTP requests recibidos",
        unit="1"
    )
    http_request_duration = meter.create_histogram(
        "http_request_duration_seconds",
        description="Distribución de latencia HTTP",
        unit="s"
    )
    active_requests = meter.create_up_down_counter(
        "http_active_requests",
        description="Requests activos en vuelo",
        unit="1"
    )
    http_degraded_responses = meter.create_counter(
        "http_degraded_responses_total",
        description="Respuestas HTTP 200 con dependencia degradada (inventory con error)",
        unit="1"
    )

    # Auto-instrumentación, a diferencia del service-b aqui incluimos el HTTPXClientInstrumentor
    Psycopg2Instrumentor().instrument()
    HTTPXClientInstrumentor().instrument()

    return tracer_provider

# Lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    tracer_provider = setup_otel()
    yield

app = FastAPI(title="service-a", version=APP_VERSION, lifespan=lifespan)
FastAPIInstrumentor().instrument_app(app)

# DB connection
def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD
    )

# Creamos nuestros endpoints del service-a
@app.get("/health")
def health():
    return {"status": "healthy", "service": "service-a"}

@app.get("/order/{order_id}")
def get_order(order_id: str):
    tracer = trace.get_tracer("service-a")
    start_time = time.time()
    if active_requests is not None:
        active_requests.add(1)

    with tracer.start_as_current_span("get.order", attributes={"order.id": order_id}):

        # Buscamos contra base de datos, tambien le colocamos time.sleep para simular latencia
        with tracer.start_as_current_span("fetch.order.db"):
            time.sleep(random.uniform(0.01, 0.1))
            conn = get_db_connection()
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("SELECT * FROM orders WHERE id = %s", (order_id,))
            order = cur.fetchone()
            cur.close()
            conn.close()

        if not order:
            if active_requests is not None:
                active_requests.add(-1)
            if http_requests_total is not None:
                http_requests_total.add(1, {"http.status_code": "404", "http.method": "GET"})
            raise HTTPException(status_code=404, detail="Order not found")

        order_data = dict(order)
        product = order_data.get("product", "unknown")

        # 2. Llamar a service-b para obtener inventario (custom span)
        with tracer.start_as_current_span("call.service-b.inventory") as call_span:
            call_span.set_attribute("service_b.url", f"{SERVICE_B_URL}/inventory/{product}")
            try:
                response = _inventory_client.get(f"{SERVICE_B_URL}/inventory/{product}")
                response.raise_for_status()
                inventory_data = response.json()
            except httpx.HTTPError as e:
                call_span.record_exception(e)
                call_span.set_status(trace.StatusCode.ERROR, f"inventory dependency failed: {e}")
                logger.error("Error calling service-b: %s", e)
                inventory_data = {"error": str(e)}

        # 2b. Métrica de degradación silenciosa: 200 con inventario caído.
        if isinstance(inventory_data, dict) and inventory_data.get("error"):
            if http_degraded_responses is not None:
                http_degraded_responses.add(1, {"dependency": "service-b"})

        # 2c. Llamada a data-service para analítica (arma la traza de 3 servicios).
        analytics_data = {}
        with tracer.start_as_current_span("call.data-service.analytics") as as_span:
            as_span.set_attribute("data_service.url",
                                  f"{DATA_SERVICE_URL}/analytics/{product}")
            try:
                response = _analytics_client.get(f"{DATA_SERVICE_URL}/analytics/{product}")
                response.raise_for_status()
                analytics_data = response.json()
            except httpx.HTTPError as e:
                as_span.record_exception(e)
                as_span.set_status(trace.StatusCode.ERROR,
                                   f"analytics dependency failed: {e}")
                logger.error("Error calling data-service: %s", e)
                analytics_data = {"error": str(e)}

        # 3. Retornar datos combinados
        trace_ctx = trace.get_current_span().get_span_context()
        trace_id = format(trace_ctx.trace_id, "032x") if trace_ctx.is_valid else None

        result = {
            "order": order_data,
            "inventory": inventory_data,
            "analytics": analytics_data,
            "trace_id": trace_id
        }

        logger.info("Order fetched successfully",
                    extra={"order_id": order_id, "product": product})

        # Registrar métricas
        duration = time.time() - start_time
        if http_requests_total is not None:
            http_requests_total.add(1, {"http.status_code": "200", "http.method": "GET"})
        if http_request_duration is not None:
            http_request_duration.record(duration, {"http.method": "GET"})
        if active_requests is not None:
            active_requests.add(-1)

        return result