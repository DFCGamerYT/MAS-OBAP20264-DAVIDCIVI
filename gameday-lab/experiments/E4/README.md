# Experimento E4 — Resiliencia con data-service (LAB integrador)

Dos experimentos de caos para validar que el sistema detecta y alerta los
fallos en menos de 2 minutos (MTTD). Reutiliza el harness de E1/E2 y agrega
el tercer microservicio `data-service`.

## Que probamos

| Experimento | Fallo inyectado | Como se inyecta |
|---|---|---|
| E4-1 | Latencia de 200ms entre `service-a` y `service-b` | `tc netem` (mismo sidecar de E2) |
| E4-2 | 10% de errores (HTTP 503) en `data-service` | `POST /admin/failures?pct=10` en vivo |

Cada experimento mide baseline (60s) -> caos (90s) -> recuperacion (60s) con
k6 y 40 VUs.

## Como se ejecuta

El stack debe estar arriba:

```bash
docker compose up -d --build
```

Luego:

```bash
./gameday-lab/experiments/E4/run_experiment_e4.sh
```

Parametros opcionales:

```bash
TIEMPO_DELAY_MS=800 PORCENTAJE_ERRORES=20 ./gameday-lab/experiments/E4/run_experiment_e4.sh
```

## Archivos que genera

| Archivo | Contenido |
|---|---|
| `results_e4a_{fase}.json` | k6 de /order (latencia) |
| `results_e4b_{fase}.json` | k6 de /analytics (errores) |
| `timestamps.txt` | Fin de cada fase, para cruzar con las alertas |

## Que se analiza

1. **k6**: error HTTP, latencia p95, throughput y respuestas degradadas por fase.
2. **MTTD**: diferencia entre el inicio del caos (`timestamps.txt`) y el
   disparo de la alerta en Cloud Monitoring (se consulta via API en la fase
   GCP). El objetivo es <= 2 minutos.
3. **SLO / error budget**: cuanto presupuesto de error consumen los 503 de
   `data-service` durante el E4-2.

## Configuraciones (alertas, dashboard, métrica)

Las definiciones de Cloud Monitoring / Logging usadas por el Módulo C y las
alertas de este experimento no viven aquí; están en
`LAB INTEGRADOR/configuracion/`:

- `alert-policy-e4-log.json`, `alert-policy-e4-b-aio.json` (y variante MQL)
- `alert-policy-e4-c-traffic.json`, `logmetric-vpc-flow-ingress.json`
- `dashboard-golden-security.json`

## Nota

- El E4-1 usa `service-b` en `200ms` por defecto (el enunciado pide ese valor);
  en E2 ya se probo con 500ms.
- Al terminar, el script apaga los fallos y limpia las reglas de red aunque se
  interrumpa (trap en EXIT).