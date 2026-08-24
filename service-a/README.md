# service-a — Microservicio Orquestador

Microservicio FastAPI que actúa como orquestador: recibe requests HTTP, consulta PostgreSQL y llama a service-b para obtener inventario.

## Archivos

| Archivo | Descripción |
|---------|-------------|
| `main.py` | FastAPI app con OTel SDK completo (trazas, métricas, logs estructurados) |
| `requirements.txt` | Dependencias Python (FastAPI, OTel SDK 1.44.0, psycopg2, httpx) |
| `Dockerfile` | Imagen python:3.12-slim con uvicorn (1 worker) |

## Endpoints

| Método | Ruta | Descripción |
|--------|------|-------------|
| GET | `/health` | Health check |
| GET | `/order/{order_id}` | Obtiene orden de PostgreSQL + inventario de service-b |

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `OTEL_ENABLED` | `true` | `true` = instrumentación completa, `false` = no-op (para benchmarks) |
| `PROMETHEUS_PORT` | `9090` | Puerto del endpoint `/metrics` |
| `SERVICE_B_URL` | `http://localhost:8001` | URL del service-b |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4317` | Endpoint del OTel Collector |

## Métricas OTel (endpoint `:9090`)

- `http_requests_total` — Counter de requests HTTP (label: `http.status_code`, `http.method`)
- `http_request_duration_seconds` — Histograma de latencia (label: `http.method`)
- `http_active_requests` — UpDownCounter de requests activos en vuelo

## Instrumentación OTel

- **Auto-instrumentación**: FastAPI, HTTPX, Psycopg2
- **Custom spans**: `fetch.order.db`, `call.service-b.inventory`
- **Propagación W3C TraceContext** hacia service-b via header `traceparent`
- **Null guards**: Todas las llamadas a métricas verifican `if metric is not None` antes de `.add()` / `.record()`
- **Logs estructurados**: JSON con `trace_id` y `span_id` inyectados automáticamente

## Order IDs de prueba

Los IDs son UUIDs (no strings):
- `a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11`
- `b0eebc99-9c0b-4ef8-bb6d-6bb9bd380a22`
- `c0eebc99-9c0b-4ef8-bb6d-6bb9bd380a33`
