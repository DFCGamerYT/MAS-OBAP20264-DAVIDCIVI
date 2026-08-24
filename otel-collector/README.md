# otel-collector — Configuración del OpenTelemetry Collector

Pipeline central de telemetría: recibe datos de los servicios via OTLP y los enruta a los backends (Jaeger, Tempo, Prometheus).

## Archivos

| Archivo | Descripción |
|---------|-------------|
| `collector-config.yaml` | Configuración completa: receivers, processors, exporters |

## Pipeline de traces

```
receivers: [otlp]
processors: [memory_limiter → resource → resourcedetection → filter/health → batch]
exporters:  [otlp/jaeger, otlp/tempo, logging]
```

## Pipeline de metrics

```
receivers: [otlp, prometheus, hostmetrics]
processors: [memory_limiter → resource → resourcedetection → batch]
exporters:  [prometheus (:8889), logging]
```

## Puertos

| Puerto | Uso |
|--------|-----|
| 4317 | OTLP gRPC (recepción de telemetría) |
| 4318 | OTLP HTTP |
| 8888 | Métricas internas del collector |
| 8889 | Exporter Prometheus (scrape por Prometheus) |
| 13133 | Health check |
| 55679 | zPages (debugging UI) |
