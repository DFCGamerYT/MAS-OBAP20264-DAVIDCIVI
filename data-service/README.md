# data-service

Tercer microservicio del LAB integrador. Expone analitica de pedidos e
inventario a partir de las tablas `orders` y `inventory`. En GCP lo vamos a
conectar a Cloud SQL; localmente usa el Postgres del docker-compose.

## Que hace

- Endpoint `GET /analytics/{product}`: cuenta pedidos y suma cantidades de un
  producto, y trae su estado de inventario.
- Endpoint `POST /admin/failures?pct=10`: activa fallos simulados en vivo
  (se usa en el experimento E4-2, sin reiniciar el contenedor).
- Instrumentado con OpenTelemetry: trazas, metricas y logs con `trace_id`.
  La auto-instrumentacion de psycopg2 genera los spans de base de datos con
  la semantica OTel (`db.system`, `db.operation`, `db.statement`).

## Como correrlo

Desde la raiz del proyecto (levanta todo el stack):

```bash
docker compose up -d --build
```

Probar el endpoint:

```bash
curl http://localhost:8002/health
curl http://localhost:8002/analytics/LAPTOP-X1
```

Metricas propias en `http://localhost:9092/metrics`:

- `data_service_requests_total` (counter)
- `data_service_query_duration_seconds` (histograma)

## Configuracion (variables de entorno)

| Variable | Default | Para que sirve |
|---|---|---|
| `DB_HOST` | `postgres` | Host de la base de datos (en GCP sera la IP de Cloud SQL) |
| `DB_PORT` | `5432` | Puerto de la base de datos |
| `DB_NAME` | `appdb` | Nombre de la base de datos |
| `DB_USER` | `app` | Usuario |
| `DB_PASSWORD` | `secret` | Password |
| `DATA_SERVICE_ERROR_RATE` | `0` | % de errores simulados al arrancar (0-100) |
| `PROMETHEUS_PORT` | `9092` | Puerto de metricas Prometheus |

## Notas

- `service-a` llama a este servicio dentro de `/order` para armar la cadena
  de traza de 3 servicios (service-a -> service-b -> data-service context).