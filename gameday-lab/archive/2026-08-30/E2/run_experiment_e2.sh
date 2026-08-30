#!/usr/bin/env bash
# Dejamos activas las validaciones basicas para detectar variables sin definir.
set -uo pipefail

# Primero ubicamos la raiz del proyecto, asi el script funciona aunque se ejecute desde otra carpeta.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$PROJECT_ROOT"

# Estos nombres deben coincidir con los que levanta docker compose.
SERVICE_A_CONTAINER="otel-service-a"
SERVICE_B_CONTAINER="otel-service-b"
SERVICE_B_IP="" # Se obtiene justo antes de aplicar el filtro de red.

# Rutas e imagenes que se usan durante el experimento.
GAMEDAY_DIR="$PROJECT_ROOT/gameday-lab"
SHARED_DIR="$GAMEDAY_DIR/shared"
EXPERIMENTO_DIR="$SCRIPT_DIR"
K6_HARNESS_ABS="$SHARED_DIR/k6_chaos.js"
NETEM_HELPER_IMAGE="gameday-netem-helper"
NETEM_HELPER_CONTAINER="netem-helper"
K6_IMAGE="grafana/k6"
API_BASE_URL="http://localhost:8000"
DOCKERFILE_NETEM="$SHARED_DIR/Dockerfile.netem"
BUILD_CONTEXT_NETEM="$SHARED_DIR"

# Se pueden cambiar al ejecutar el script, por ejemplo: TIEMPO_DELAY_MS=800 ./run_experiment_e2.sh
TIEMPO_DELAY_MS="${TIEMPO_DELAY_MS:-500}"
TIEMPO_JITTER_MS="${TIEMPO_JITTER_MS:-100}"
DISTRIBUCION_JITTER="${DISTRIBUCION_JITTER:-normal}"

# Duracion de cada etapa y carga fija para poder comparar los resultados.
DURACION_BASELINE="60s"
DURACION_CAOS="90s"
DURACION_RECUPERACION="60s"
CANTIDAD_VUS="40"

mkdir -p "$EXPERIMENTO_DIR"

# Marca el final de cada fase en milisegundos para cruzarlo luego con las metricas.
ts() { date +%s%3N; }

# Ejecuta el mismo escenario de k6, cambiando solo la fase y el tiempo de carga.
ejecutar_fase_k6() {
  local fase="$1"
  local duracion="$2"

  echo ""
  echo "FASE: $fase Cargando k6 durante $duracion con $CANTIDAD_VUS VUs "
  docker run --rm --network=host --user "$(id -u):$(id -g)" \
    -v "$EXPERIMENTO_DIR":/scripts \
    -v "$K6_HARNESS_ABS":/app/k6_chaos.js:ro \
    "$K6_IMAGE" run \
    --env BASE_URL="$API_BASE_URL" \
    --env PHASE="$fase" \
    --env DURATION="$duracion" \
    --env VUS="$CANTIDAD_VUS" \
    /app/k6_chaos.js \
    || echo "FASE: $fase k6 termino con exit != 0 (se capturan metricas igual)"

  echo "$(ts) $fase" >> "$EXPERIMENTO_DIR/timestamps.txt"
}

# La imagen auxiliar trae tc/iproute2; asi no hace falta instalar nada en service-a.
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

  # El contenedor auxiliar comparte la red de service-a para modificar su trafico de salida.
levantar_inyector() {
  docker rm -f "$NETEM_HELPER_CONTAINER" >/dev/null 2>&1 || true

  echo "PREPARACION Lanzando sidecar dentro del netns de $SERVICE_A_CONTAINER"
  docker run -d --name "$NETEM_HELPER_CONTAINER" \
    --network "container:$SERVICE_A_CONTAINER" \
    --cap-add NET_ADMIN \
    "$NETEM_HELPER_IMAGE" >/dev/null

  if ! docker exec "$NETEM_HELPER_CONTAINER" true 2>/dev/null; then
    echo "!!!! ERROR: el inyector no responde"
    docker rm -f "$NETEM_HELPER_CONTAINER" >/dev/null 2>&1 || true
    exit 1
  fi

  echo "PREPARACION Inyector activo. Interfaces visibles desde su netns:"
  docker exec "$NETEM_HELPER_CONTAINER" ip -o link show
}

# Aplicamos netem solo a los paquetes cuyo destino sea service-b, no a toda la red.
inyectar_latencia() {
  SERVICE_B_IP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$SERVICE_B_CONTAINER")"

  echo ""
  echo "CAOS INYECTANDO LATENCIA DE RED service-a -> service-b ..."
  echo "IP destino (service-b) : $SERVICE_B_IP"
  echo "Retraso                : ${TIEMPO_DELAY_MS}ms +/- ${TIEMPO_JITTER_MS}ms ($DISTRIBUCION_JITTER)"
  echo "Radio de impacto       : solo el trafico hacia $SERVICE_B_IP (u32 match ip dst)"

  if [ -z "$SERVICE_B_IP" ]; then
    echo "!!!! ERROR: no se pudo resolver la IP de $SERVICE_B_CONTAINER"
    exit 1
  fi

  docker exec "$NETEM_HELPER_CONTAINER" tc qdisc add dev eth0 root handle 1: prio || {
    echo "!!!! ERROR: no se pudo crear el qdisc prio root en eth0"
    exit 1
  }

  docker exec "$NETEM_HELPER_CONTAINER" \
    tc qdisc add dev eth0 parent 1:1 netem \
      delay "${TIEMPO_DELAY_MS}ms" "${TIEMPO_JITTER_MS}ms" distribution "$DISTRIBUCION_JITTER" || {
    echo "!!!! ERROR: no se pudo agregar la regla netem (delay/jitter)"
    exit 1
  }

  docker exec "$NETEM_HELPER_CONTAINER" \
    tc filter add dev eth0 parent 1: protocol ip prio 1 u32 \
      match ip dst "$SERVICE_B_IP"/32 flowid 1:1 || {
    echo "!!!! ERROR: no se pudo agregar el filtro u32 hacia $SERVICE_B_IP"
    exit 1
  }

  echo "      Estado de las colas de trafico:"
  docker exec "$NETEM_HELPER_CONTAINER" tc -s qdisc show dev eth0
}

# Borra las reglas de tc y el auxiliar. Tambien se llama al salir por el trap.
deshacer_latencia() {
  echo ""
  echo "[ROLLBACK] Quitando la latencia y el sidecar"
  docker exec "$NETEM_HELPER_CONTAINER" tc qdisc del dev eth0 root >/dev/null 2>&1 || true
  docker rm -f "$NETEM_HELPER_CONTAINER" >/dev/null 2>&1 || true
  echo "ROLLBACK Red restaurada: service-a -> service-b vuelve a ~0ms de retraso"
}

# Si algo falla a mitad del experimento, intentamos dejar la red como estaba.
trap deshacer_latencia EXIT

echo ""
echo "======================================================================================"
echo "  E2 — LATENCIA DE RED service-a -> service-b (tc netem {delay,jitter})"
echo "======================================================================================"

echo "PREFLIGHT Verificando que los servicios del stack estan levantados"
docker ps --format '{{.Names}} {{.Status}}' | grep -E "$SERVICE_A_CONTAINER|$SERVICE_B_CONTAINER" || {
  echo "!!!! ERROR: el stack no esta arriba. Ejecuta antes: docker compose up -d --build"
  exit 1
}

construir_inyector
levantar_inyector

# Medicion de referencia antes de tocar la red.
echo ""
echo "======================================================================================"
echo "  FASE 1/3 — BASELINE (estado estable, $DURACION_BASELINE)"
echo "======================================================================================"
ejecutar_fase_k6 baseline "$DURACION_BASELINE"

# Aqui empieza el fallo controlado: el filtro afecta solo la comunicacion A -> B.
inyectar_latencia

# Medimos el comportamiento mientras el retraso sigue activo.
echo ""
echo "======================================================================================"
echo "  FASE 2/3 — CAOS (latencia inyectada, $DURACION_CAOS)"
echo "======================================================================================"
ejecutar_fase_k6 chaos "$DURACION_CAOS"

# Quitamos la regla antes de la ultima medicion para verificar que el servicio se recupere.
deshacer_latencia

# Ultima fase: deberia volver a valores parecidos a los del baseline.
echo ""
echo "======================================================================================"
echo "  FASE 3/3 — RECUPERACION (red restaurada, $DURACION_RECUPERACION)"
echo "======================================================================================"
ejecutar_fase_k6 recovery "$DURACION_RECUPERACION"

echo ""
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
echo "  E2 COMPLETADO — evidencias en $EXPERIMENTO_DIR"
echo "  (results_baseline.json, results_chaos.json, results_recovery.json, timestamps.txt)"
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
docker ps --format '{{.Names}} {{.Status}}' | grep -E "$SERVICE_A_CONTAINER|$SERVICE_B_CONTAINER" || true