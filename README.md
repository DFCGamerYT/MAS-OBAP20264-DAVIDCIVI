# Pipeline de Observabilidad con OpenTelemetry

Pipeline end-to-end de observabilidad para dos microservicios Python (FastAPI) utilizando OpenTelemetry SDK, capturando trazas, métricas y logs estructurados con correlación cross-signal a través del `trace_id`.

## Arquitectura

```
┌─────────────────────────────────────────────────────────────┐
│                    k6 / Generador de Carga                   │
└──────────────────────────┬──────────────────────────────────┘
                           │ HTTP GET /order/{id}
                           ▼
┌──────────────────────────────────────────────────────────────┐
│  service-a (FastAPI :8000)                                   │
│  OTel SDK: TracerProvider + MeterProvider                    │
│  Auto-instr: FastAPI + httpx + psycopg2                      │
│  Custom spans: fetch.order.db, call.service-b.inventory      │
│  /metrics :9090 (Prometheus reader)                          │
└───────────────────┬──────────────────┬───────────────────────┘
                    │ traceparent       │ HTTP GET /inventory/{product}
                    │ (W3C)             ▼
                    │   ┌──────────────────────────────────────┐
                    │   │  service-b (FastAPI :8001)           │
                    │   │  OTel SDK: mismo trace_id            │
                    │   │  Cache en memoria + PostgreSQL       │
                    │   │  /metrics :9091                       │
                    │   └──────────────────┬───────────────────┘
                    │                      │ OTLP gRPC
                    ▼                      ▼
┌─────────────────────────────────────────────────────────────┐
│               OTel Collector (:4317/:4318)                   │
│  Receivers:  otlp · prometheus · hostmetrics                │
│  Processors: memory_limiter → resource → filter → batch      │
│  Exporters:  Jaeger · Tempo · Prometheus · logging           │
└───────────────┬─────────────────┬───────────────────────────┘
                ▼                 ▼
    ┌───────────────┐   ┌──────────────────┐
    │ Jaeger :16686 │   │ Grafana :3000    │
    │ Tempo  :3200  │   │ 6 paneles SLI    │
    └───────────────┘   └──────────────────┘
```

## Inicio Rápido

```bash
# Clonar e iniciar
git clone <url-repositorio>
cd otel-pipeline-lab
docker compose up -d

# Verificar servicios
curl http://localhost:8000/health        # service-a
curl http://localhost:8001/health        # service-b
curl http://localhost:16686              # Jaeger UI
curl http://localhost:3000               # Grafana (admin/admin)

# Generar tráfico de prueba
curl http://localhost:8000/order/a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11
```

## Estructura del Proyecto

```
├── service-a/                  # Microservicio orquestador
│   ├── main.py                 # FastAPI + OTel SDK + custom spans
│   ├── requirements.txt
│   └── Dockerfile
│
├── service-b/                  # Microservicio de inventario
│   ├── main.py                 # FastAPI + OTel SDK + cache en memoria
│   ├── requirements.txt
│   └── Dockerfile
│
├── otel-collector/
│   └── collector-config.yaml   # Receivers, processors, exporters
│
├── prometheus/
│   └── prometheus.yaml         # Configuración de scraping para ambos servicios
│
├── grafana/
│   ├── provisioning/           # Datasources auto-configurados
│   └── dashboards/             # 6 paneles SLI
│
├── tempo/
│   └── tempo.yaml              # Backend de trazas
│
├── benchmark/
│   ├── k6_benchmark.js         # 3 escenarios: warmup, sostenido, spike
│   ├── analyze_overhead.py     # Comparación OTel vs baseline
│   └── collect_docker_stats.sh # Recolección de CPU/memoria
│
├── scripts/
│   └── init-db.sql             # Esquema PostgreSQL + datos de prueba
│
├── docker-compose.yaml         # Stack completo
└── docker-compose.baseline.yaml # Override con OTel deshabilitado
```

## Instrumentación OTel

### Los 3 pilares

| Pilar | Backend | Qué captura |
|-------|---------|-------------|
| **Trazas** | Jaeger / Tempo | Trazas distribuidas: service-a → service-b → PostgreSQL |
| **Métricas** | Prometheus | Latencia HTTP, conteo de requests, requests activos, cache hit rate |
| **Logs** | Docker stdout (JSON) | Logs estructurados con `trace_id` y `span_id` embebidos |

### Auto-instrumentación

Tres librerías instrumentan el código sin modificaciones:

- `FastAPIInstrumentor` — spans automáticos por cada endpoint HTTP
- `HTTPXClientInstrumentor` — inyecta header `traceparent` (W3C TraceContext)
- `Psycopg2Instrumentor` — spans para queries SQL

### Custom spans

```python
with tracer.start_as_current_span("fetch.order.db") as db_span:
    db_span.set_attribute("db.system", "postgresql")
    db_span.set_attribute("order.id", order_id)
    result = query_database(order_id)
```

### Variable de entorno: OTEL_ENABLED

Permite activar/desactivar la instrumentación sin modificar código:

| Valor | Comportamiento |
|-------|----------------|
| `OTEL_ENABLED=true` | Configuración OTel completa (default) |
| `OTEL_ENABLED=false` | `setup_otel()` retorna `None`, null guards previenen `AttributeError` |

Utilizado por `docker-compose.baseline.yaml` para ejecutar benchmarks con el mismo binario.

## Pipeline del OTel Collector

```yaml
processors:
  memory_limiter:     # Protege contra OOM (límite 400MB)
  resource:           # Enriquece con deployment.environment
  filter/health:      # Descarta spans de /health (~600 spans/min)
  batch:              # Agrupa antes de exportar (lote 1024)

exporters:
  otlp/jaeger:        # Trazas a Jaeger
  otlp/tempo:         # Trazas a Tempo
  prometheus:         # Métricas en :8889
```

## Benchmark

### Ejecución

```bash
# 1. Con OTel habilitado
docker compose up -d
sleep 30
./benchmark/collect_docker_stats.sh benchmark/stats_otel.csv &
docker run --rm --network=host \
  -v "$(pwd)/benchmark":/scripts \
  grafana/k6 run \
  --env BASE_URL=http://localhost:8000 \
  --summary-export=/scripts/results_otel.json \
  /scripts/k6_benchmark.js

# 2. Con OTel deshabilitado (baseline)
docker compose down
docker compose -f docker-compose.yaml -f docker-compose.baseline.yaml \
  up -d --build service-a service-b postgres
sleep 30
# ... repetir ejecución de k6 con results_baseline.json

# 3. Analizar resultados
python3 benchmark/analyze_overhead.py
```

### Resultados

| Métrica | Baseline | Con OTel | Overhead |
|---------|----------|----------|----------|
| Latencia promedio (ms) | 171.30 | 211.62 | +23.5% |
| Latencia p95 (ms) | 596.52 | 732.56 | +22.8% |
| CPU service-b (%) | 25.71 | 29.38 | +14.3% |
| Memoria service-b (MB) | 52.50 | 58.73 | +11.9% |
| Error rate | 0% | 0% | 0% |

> **Nota**: service-b es el indicador más limpio del overhead real de OTel porque recibe la misma carga en ambos escenarios.

## Puertos

| Servicio | Puerto | Propósito |
|----------|--------|-----------|
| service-a | 8000 | API (orquestador) |
| service-a | 9093 | Métricas Prometheus |
| service-b | 8001 | API (inventario) |
| service-b | 9091 | Métricas Prometheus |
| PostgreSQL | 5432 | Base de datos |
| OTel Collector | 4317 | OTLP gRPC |
| OTel Collector | 4318 | OTLP HTTP |
| OTel Collector | 8889 | Exporter Prometheus |
| Jaeger | 16686 | UI de trazas |
| Prometheus | 9090 | UI de métricas |
| Grafana | 3000 | Dashboard (admin/admin) |
| Tempo | 3200 | Backend de trazas |

## IDs de Prueba

```bash
curl http://localhost:8000/order/a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11
curl http://localhost:8000/order/b0eebc99-9c0b-4ef8-bb6d-6bb9bd380a22
curl http://localhost:8000/order/c0eebc99-9c0b-4ef8-bb6d-6bb9bd380a33
```

## Solución de Problemas

| Problema | Solución |
|----------|----------|
| `PrometheusMetricReader(port=9090)` TypeError | Usar `PrometheusMetricReader()` (sin args) + `start_http_server(port)` |
| `Address already in use` | Usar `--workers 1` en Dockerfile (no 2) |
| `relation "orders" does not exist` | Agregar `depends_on: postgres: condition: service_healthy` |
| Order 404 con `ord-001` | Usar UUIDs: `a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11` |
| Dashboard SLI-3 sin datos | Usar label `http_status_code` (no `status`) |
| k6 no genera `results.json` | Ejecutar desde raíz del proyecto, usar `--user "$(id -u):$(id -g)"` |
| `AttributeError` con `OTEL_ENABLED=false` | Null guards: `if metric is not None:` |

## Stack Tecnológico

- **Lenguaje**: Python 3.11
- **Framework**: FastAPI
- **Instrumentación**: OpenTelemetry SDK 1.44.0
- **Collector**: OpenTelemetry Collector 0.103.0
- **Backends**: Jaeger 1.58, Prometheus 2.52, Grafana 10.4, Tempo 2.5
- **Load Testing**: k6 (Grafana Labs)
- **Base de datos**: PostgreSQL 16 Alpine

## Licencia

MIT
