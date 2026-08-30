#!/usr/bin/env bash
# Modo estricto para detectar variables sin definir durante la ejecucion.
set -uo pipefail

# Calculamos la raiz para que el script se pueda lanzar desde cualquier carpeta.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$PROJECT_ROOT"

# Nombre del contenedor que vamos a detener y direccion publica de service-a.
SERVICE_B="otel-service-b"
BASE_URL="http://localhost:8000"
PHASE_DIR="$SCRIPT_DIR"

mkdir -p "$PHASE_DIR"

# Marca de tiempo del FIN de cada fase, para acotar el intervalo en Prometheus.
ts() { date +%s%3N; }

# Corre k6 con la misma carga en cada etapa; lo unico que cambia es fase y duracion.
run_phase() {
  local phase="$1" duration="$2"
  echo "[$phase] iniciando carga k6 ($duration, 40 VUs)"
  docker run --rm --network=host --user "$(id -u):$(id -g)" \
    -v "$PHASE_DIR":/scripts \
    -v "$PROJECT_ROOT/gameday-lab/shared/k6_chaos.js":/app/k6_chaos.js:ro \
    grafana/k6 run \
    --env BASE_URL="$BASE_URL" \
    --env PHASE="$phase" \
    --env DURATION="$duration" \
    --env VUS=40 \
    /app/k6_chaos.js || \
    echo "[$phase] k6 termino con exit != 0"
  echo "$(ts) $phase" >> "$PHASE_DIR/timestamps.txt"
}

# Vuelve a levantar service-b y espera a que el endpoint de salud responda.
rollback() {
  echo "rollback restaurando $SERVICE_B"
  docker start "$SERVICE_B" >/dev/null 2>&1 || echo ">>> [rollback] WARN: docker start fallo"
  echo "rollback esperando readiness en /health"
  for i in $(seq 1 40); do
    if curl -sf http://localhost:8001/health >/dev/null 2>&1; then
      echo "rollback service-b healthy tras ${i}s"
      return 0
    fi
    sleep 1
  done
  echo "rollback WARN: no respondio /health en 40s"
}

# Si se interrumpe el experimento, intentamos no dejar el servicio apagado.
trap rollback EXIT

echo "=== E1: OUTAGE DE service-b ==="
echo "Verificando service-b iniciado"
docker ps --format '{{.Names}} {{.Status}}' | grep "$SERVICE_B"

# Referencia: medimos el sistema antes de provocar el fallo.
echo "FASE 1/4: BASELINE (60s)"
run_phase baseline 60s

# El fallo de este experimento es apagar por completo la dependencia de inventario.
echo "INYECTANDO FALLO: docker stop $SERVICE_B"
if ! docker stop "$SERVICE_B"; then
  echo "!!!! ERROR: docker stop $SERVICE_B fallo"
  exit 1
fi
echo "service-b estado: $(docker inspect -f '{{.State.Status}}' "$SERVICE_B")"

# Registramos como se comporta service-a mientras service-b no esta disponible.
echo "FASE 2/4: CAOS (90s)"
run_phase chaos 90s

# Hacemos el rollback manualmente antes de medir la recuperacion.
echo "FASE 3/4: ROLLBACK (docker start $SERVICE_B)"
rollback

# Ultima medicion para comprobar que el sistema volvio al estado normal.
echo "FASE 4/4: RECUPERACION (60s)"
run_phase recovery 60s

echo "=== E1 COMPLETADO ==="
docker ps --format '{{.Names}} {{.Status}}' | grep -E "$SERVICE_B" || true