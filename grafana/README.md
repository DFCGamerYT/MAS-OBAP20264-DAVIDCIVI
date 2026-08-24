# grafana — Dashboards y Datasources

Grafana con datasource auto-provisioned y dashboard SLI de 6 paneles.

## Estructura

```
grafana/
├── provisioning/
│   ├── datasources/
│   │   └── datasources.yaml    # Prometheus (default) + Jaeger + Tempo
│   └── dashboards/
│       └── dashboards.yaml     # File provider: carpeta "OTel Lab"
└── dashboards/
    └── otel-lab-dashboard.json # Dashboard SLI principal (6 paneles)
```

## Datasources provisionadas

| Nombre | Tipo | URL |
|--------|------|-----|
| Prometheus | prometheus | `http://prometheus:9090` |
| Jaeger | jaeger | `http://jaeger:16686` |
| Tempo | tempo | `http://tempo:3200` |

## Dashboard: OTel Lab SLI

| Panel | Tipo | Métrica |
|-------|------|---------|
| SLI-1: Disponibilidad | Gauge | `http_requests_total{http_status_code=~"2.."}` / total |
| SLI-2: Latencia p95/p99 | Timeseries | `histogram_quantile(0.95/0.99, http_request_duration_seconds_bucket)` |
| SLI-3: Error Rate | Timeseries | `http_requests_total{http_status_code=~"5.."}` / total |
| SLI-4: Throughput (RPS) | Bars | `rate(http_requests_total[5m]) by (job)` |
| CPU Overhead | Timeseries | `rate(process_cpu_seconds_total[5m]) * 100` |
| OTel Collector | Timeseries | `rate(traces_spanmetrics_calls_total[5m])` |

## Acceso

- URL: http://localhost:3000
- Usuario: `admin`
- Contraseña: `admin`
