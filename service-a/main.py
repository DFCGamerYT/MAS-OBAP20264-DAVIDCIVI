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

def setup_logging():
    handler = logging.StreamHandler()
    formatter = jsonlogger.JsonFormatter(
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
        metric_readers=[prometheus_reader, otlp_metric_reader]
    )
    metrics.set_meter_provider(meter_provider)
    global http_requests_total, http_request_duration, active_requests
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
                response = httpx.get(f"{SERVICE_B_URL}/inventory/{product}", timeout=5.0)
                response.raise_for_status()
                inventory_data = response.json()
            except httpx.HTTPError as e:
                logger.error(f"Error calling service-b: {e}")
                inventory_data = {"error": str(e)}

        # 3. Retornar datos combinados
        trace_ctx = trace.get_current_span().get_span_context()
        trace_id = format(trace_ctx.trace_id, "032x") if trace_ctx.is_valid else None

        result = {
            "order": order_data,
            "inventory": inventory_data,
            "trace_id": trace_id
        }

        logger.info("Order fetched successfully",
                    extra={"order_id": order_id, "product": product, "trace_id": trace_id})

        # Registrar métricas
        duration = time.time() - start_time
        if http_requests_total is not None:
            http_requests_total.add(1, {"http.status_code": "200", "http.method": "GET"})
        if http_request_duration is not None:
            http_request_duration.record(duration, {"http.method": "GET"})
        if active_requests is not None:
            active_requests.add(-1)

        return result