# tempo — Backend Alternativo de Trazas

Grafana Tempo como backend alternativo de almacenamiento de traces (además de Jaeger).

## Archivos

| Archivo | Descripción |
|---------|-------------|
| `tempo.yaml` | Configuración de Tempo: storage local + metrics generator |

## Configuración

- **Storage**: Local (SSD)
- **Metrics generator**: Genera service graphs y span metrics a partir de traces
- **Puerto**: 3200 (API HTTP)

## Integración con Grafana

Tempo está registrado como datasource en Grafana con:
- `tracesToLogsV2` → correlación traces↔logs via Prometheus
- `serviceMap` → mapa de servicio basado en traces
- `nodeGraph` → visualización de dependencias
