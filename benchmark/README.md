# benchmark — Carga y Análisis de Overhead

Herramientas para benchmarking y comparación de overhead entre baseline (sin OTel) y con instrumentación completa.

## Archivos

| Archivo | Descripción |
|---------|-------------|
| `k6_benchmark.js` | Script k6 con 3 escenarios + thresholds p(95) y p(99) |
| `analyze_overhead.py` | Análisis comparativo: latencia (k6) + CPU/memoria (docker stats) |
| `collect_docker_stats.sh` | Recolecta CPU% y memoria de contenedores cada 5s |
| `results_otel.json` | Resultados k6 con OTel habilitado (generado al ejecutar) |
| `results_baseline.json` | Resultados k6 sin OTel (generado al ejecutar) |
| `stats_otel.csv` | Docker stats durante benchmark OTel (generado al ejecutar) |
| `stats_baseline.csv` | Docker stats durante benchmark baseline (generado al ejecutar) |

## Escenarios de k6

| Escenario | Tipo | VUs | Duración |
|-----------|------|-----|----------|
| Warmup | Ramping | 0 → 10 | 1 min |
| Sustained | Constant | 50 | 3 min |
| Spike | Ramping | 50 → 200 → 0 | 1 min |

**Total**: ~5 minutos por ejecución

## Ejecución completa

```bash
# Requisitos: docker, k6 (via Docker), python3

# Bloque 1: Benchmark CON OTel (con docker stats)
docker compose down
docker compose up -d
sleep 30
./benchmark/collect_docker_stats.sh benchmark/stats_otel.csv &
STATS_PID=$!
sleep 10
docker run --rm --network=host --user "$(id -u):$(id -g)" \
  -v "$(pwd)/benchmark":/scripts \
  grafana/k6 run \
  --env BASE_URL=http://localhost:8000 \
  --summary-export=/scripts/results_otel.json \
  /scripts/k6_benchmark.js
kill $STATS_PID; wait $STATS_PID 2>/dev/null

# Bloque 2: Benchmark BASELINE — sin OTel (con docker stats)
docker compose down
docker compose -f docker-compose.yaml -f docker-compose.baseline.yaml \
  up -d --build service-a service-b postgres
sleep 30
./benchmark/collect_docker_stats.sh benchmark/stats_baseline.csv &
STATS_PID=$!
sleep 10
docker run --rm --network=host --user "$(id -u):$(id -g)" \
  -v "$(pwd)/benchmark":/scripts \
  grafana/k6 run \
  --env BASE_URL=http://localhost:8000 \
  --summary-export=/scripts/results_baseline.json \
  /scripts/k6_benchmark.js
kill $STATS_PID; wait $STATS_PID 2>/dev/null

# Bloque 3: Restaurar stack y analizar
docker compose down
docker compose up -d
cd benchmark && python3 analyze_overhead.py
```

## Métricas del benchmark

- `http_req_duration` — Latencia por request (avg, p95, p99)
- `http_reqs` — Throughput total (requests/segundo)
- `errors` — Tasa de error custom
- `p99_latency_ms` — Latencia p99 custom (Trend)

## Resultados esperados

| Métrica | Baseline | Con OTel | Overhead |
|---------|----------|----------|----------|
| Latencia avg (ms) | ~171 | ~212 | +23% |
| Latencia p95 (ms) | ~596 | ~733 | +23% |
| CPU service-b (%) | ~26 | ~29 | +14% |
| Memoria service-b (MB) | ~53 | ~59 | +12% |
| Error rate | 0% | 0% | 0% |
