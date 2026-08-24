# prometheus — Configuración de Scraping

Prometheus recolecta métricas de los servicios y del OTel Collector.

## Archivos

| Archivo | Descripción |
|---------|-------------|
| `prometheus.yaml` | Configuración de scrape targets |

## Targets de scraping

| Job | Target | Intervalo |
|-----|--------|-----------|
| `otel-collector` | `otel-collector:8889` | 15s |
| `otel-collector-internal` | `otel-collector:8888` | 15s |
| `service-a` | `service-a:9090` | 15s |
| `service-b` | `service-b:9091` | 15s |

## UI

- URL: http://localhost:9090
- Retención de datos: 7 días
- Feature habilitada: `remote-write-receiver`
