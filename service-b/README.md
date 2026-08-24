# service-b — Microservicio de Inventario

Microservicio FastAPI que gestiona inventario. Consulta PostgreSQL con cache en memoria para reducir latencia en requests repetidos.

## Archivos

| Archivo | Descripción |
|---------|-------------|
| `main.py` | FastAPI app con OTel SDK + cache en memoria |
| `requirements.txt` | Dependencias Python (FastAPI, OTel SDK 1.44.0, psycopg2) |
| `Dockerfile` | Imagen python:3.12-slim con uvicorn (1 worker) |

## Endpoints

| Método | Ruta | Descripción |
|--------|------|-------------|
| GET | `/health` | Health check |
| GET | `/inventory/{product_id}` | Consulta inventario (cache → PostgreSQL) |
| POST | `/inventory/{product_id}/reserve` | Reserva stock con validación |

## Variables de entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| `OTEL_ENABLED` | `true` | `true` = instrumentación completa, `false` = no-op (para benchmarks) |
| `PROMETHEUS_PORT` | `9091` | Puerto del endpoint `/metrics` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4317` | Endpoint del OTel Collector |

## Métricas OTel (endpoint `:9091`)

- `inventory_requests_total` — Counter de requests (label: `cache_hit`)
- `inventory_query_duration_seconds` — Histograma de latencia de queries

## Instrumentación OTel

- **Auto-instrumentación**: FastAPI, Psycopg2
- **Custom spans**: `inventory.check`, `inventory.db.fetch`, `inventory.reserve`, `inventory.validate.stock`
- **Cache en memoria**: Reduce queries a PostgreSQL en requests repetidos
- **Null guards**: Todas las llamadas a métricas verifican `if metric is not None` antes de `.add()` / `.record()`
- **Logs estructurados**: JSON con `trace_id` y `span_id` inyectados automáticamente
