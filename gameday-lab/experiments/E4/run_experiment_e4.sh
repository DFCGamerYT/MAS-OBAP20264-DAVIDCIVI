#!/usr/bin/env bash
# E4 — LAB integrador: dos experimentos de caos
#   E4-1: latencia de 200ms en la red service-a -> service-b (tc netem)
#   E4-2: 10% de errores en data-service (via endpoint /admin/failures)
# Cada parte corre baseline -> caos -> recuperacion con k6 y guarda
# timestamps para medir el MTTD contra las alertas de Cloud Monitoring.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$PROJECT_ROOT"

SERVICE_A_CONTAINER="otel-service-a"
SERVICE_B_CONTAINER="otel-service-b"
SERVICE_B_IP=""

GAMEDAY_DIR="$PROJECT_ROOT/gameday-lab"
SHARED_DIR="$GAMEDAY_DIR/shared"
EXPERIMENTO_DIR="$SCRIPT_DIR"
K6_CHAOS_ABS="$SHARED_DIR/k6_chaos.js"
K6_ANALYTICS_ABS="$SHARED_DIR/k6_analytics.js"
NETEM_HELPER_IMAGE="gameday-netem-helper"
NETEM_HELPER_CONTAINER="netem-helper"
K6_IMAGE="grafana/k6"
ORDER_BASE_URL="http://localhost:8000"
ANALYTICS_BASE_URL="http://localhost:8002"
DOCKERFILE_NETEM="$SHARED_DIR/Dockerfile.netem"
BUILD_CONTEXT_NETEM="$SHARED_DIR"

# Parametros del E4-1 (red) y del E4-2 (errores).
TIEMPO_DELAY_MS="${TIEMPO_DELAY_MS:-200}"
TIEMPO_JITTER_MS="${TIEMPO_JITTER_MS:-50}"
PORCENTAJE_ERRORES="${PORCENTAJE_ERRORES:-10}"

DURACION_BASELINE="60s"
DURACION_CAOS="90s"
DURACION_RECUPERACION="60s"
CANTIDAD_VUS="40"

mkdir -p "$EXPERIMENTO_DIR"
: > "$EXPERIMENTO_DIR/timestamps.txt"

ts() { date +%s%3N; }

ejecutar_fase_k6() {
  local fase="$1"
  local duracion="$2"
  local k6_script="$3"
  local base_url="$4"
  local prefix="$5"

  echo ""
  echo "FASE: $fase Cargando k6 durante $duracion con $CANTIDAD_VUS VUs"
  docker run --rm --network=host --user "$(id -u):$(id -g)" \
    -v "$EXPERIMENTO_DIR":/scripts \
    -v "$k6_script":/app/harness.js:ro \
    "$K6_IMAGE" run \
    --env BASE_URL="$base_url" \
    --env PHASE="$fase" \
    --env PREFIX="$prefix" \
    --env DURATION="$duracion" \
    --env VUS="$CANTIDAD_VUS" \
    /app/harness.js \
    || echo "FASE: $fase k6 termino con exit != 0 (se capturan metricas igual)"

  echo "$(ts) $fase" >> "$EXPERIMENTO_DIR/timestamps.txt"
}

construir_inyector() {
  echo ""
  echo "PREPARACION Construyendo imagen del inyector ($NETEM_HELPER_IMAGE)"
  docker build -q -t "$NETEM_HELPER_IMAGE" \
    -f "$DOCKERFILE_NETEM" \
    "$BUILD_CONTEXT_NETEM" || {
    echo "!!!! ERROR: no se pudo construir el inyector netem"
    exit 1
  }
}

levantar_inyector() {
  docker rm -f "$NETEM_HELPER_CONTAINER" >/dev/null 2>&1 || true
  docker run -d --name "$NETEM_HELPER_CONTAINER" \
    --network "container:$SERVICE_A_CONTAINER" \
    --cap-add NET_ADMIN \
    "$NETEM_HELPER_IMAGE" >/dev/null
  docker exec "$NETEM_HELPER_CONTAINER" true 2>/dev/null || {
    echo "!!!! ERROR: el inyector no responde"
    docker rm -f "$NETEM_HELPER_CONTAINER" >/dev/null 2>&1 || true
    exit 1
  }
}

inyectar_latencia() {
  SERVICE_B_IP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$SERVICE_B_CONTAINER")"
  if [ -z "$SERVICE_B_IP" ]; then
    echo "!!!! ERROR: no se pudo resolver la IP de $SERVICE_B_CONTAINER"
    exit 1
  fi
  echo ""
  echo "CAOS(E4-1) INYECTANDO LATENCIA ${TIEMPO_DELAY_MS}ms -> $SERVICE_B_IP"
  docker exec "$NETEM_HELPER_CONTAINER" tc qdisc add dev eth0 root handle 1: prio || exit 1
  docker exec "$NETEM_HELPER_CONTAINER" \
    tc qdisc add dev eth0 parent 1:1 netem \
      delay "${TIEMPO_DELAY_MS}ms" "${TIEMPO_JITTER_MS}ms" distribution normal || exit 1
  docker exec "$NETEM_HELPER_CONTAINER" \
    tc filter add dev eth0 parent 1: protocol ip prio 1 u32 \
      match ip dst "$SERVICE_B_IP"/32 flowid 1:1 || exit 1
}

deshacer_latencia() {
  echo ""
  echo "[ROLLBACK] Quitando la latencia y el sidecar"
  docker exec "$NETEM_HELPER_CONTAINER" tc qdisc del dev eth0 root >/dev/null 2>&1 || true
  docker rm -f "$NETEM_HELPER_CONTAINER" >/dev/null 2>&1 || true
  echo "ROLLBACK Red restaurada"
}

# Apagamos los fallos de data-service si el experimento se interrumpe.
limpiar_fallos() {
  curl -s -X POST "http://localhost:8002/admin/failures?pct=0" >/dev/null 2>&1 || true
}

trap 'deshacer_latencia; limpiar_fallos' EXIT

echo ""
echo "=============================================================================="
echo "  E4-1 — LATENCIA 200ms entre service-a y service-b (tc netem)"
echo "=============================================================================="

construir_inyector
levantar_inyector

ejecutar_fase_k6 baseline  "$DURACION_BASELINE"  "$K6_CHAOS_ABS" "$ORDER_BASE_URL" "e4a_"
inyectar_latencia
ejecutar_fase_k6 chaos     "$DURACION_CAOS"     "$K6_CHAOS_ABS" "$ORDER_BASE_URL" "e4a_"
deshacer_latencia
ejecutar_fase_k6 recovery  "$DURACION_RECUPERACION" "$K6_CHAOS_ABS" "$ORDER_BASE_URL" "e4a_"

echo ""
echo "=============================================================================="
echo "  E4-2 — ${PORCENTAJE_ERRORES}% de errores en data-service"
echo "=============================================================================="

ejecutar_fase_k6 baseline  "$DURACION_BASELINE"  "$K6_ANALYTICS_ABS" "$ANALYTICS_BASE_URL" "e4b_"
echo ""
echo "CAOS(E4-2) ACTIVANDO ${PORCENTAJE_ERRORES}% de fallos en data-service"
curl -s -X POST "http://localhost:8002/admin/failures?pct=$PORCENTAJE_ERRORES"
echo ""
ejecutar_fase_k6 chaos     "$DURACION_CAOS"     "$K6_ANALYTICS_ABS" "$ANALYTICS_BASE_URL" "e4b_"
echo ""
echo "RECUPERACION(E4-2) Limpiando fallos (0%)"
curl -s -X POST "http://localhost:8002/admin/failures?pct=0"
echo ""
ejecutar_fase_k6 recovery  "$DURACION_RECUPERACION" "$K6_ANALYTICS_ABS" "$ANALYTICS_BASE_URL" "e4b_"

echo ""
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
echo "  E4 COMPLETADO — evidencias en $EXPERIMENTO_DIR"
echo "  (results_e4a_*.json, results_e4b_*.json, timestamps.txt)"
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"