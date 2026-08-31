#!/usr/bin/env bash
# ============================================================
# E4-2 en GCP — inyección de errores en data-service y MTTD
# Contra la VM lab-vm y la alerta de Cloud Monitoring.
# Toda la salida queda en run_e4_gcp.log (tee) y los timestamps
# en timestamps_gcp.txt para análisis posterior.
#
# Uso:
#   ./run_e4_gcp.sh                    # defaults
#   VM_IP=x.x.x.x PCT=20 ./run_e4_gcp.sh
#   PCT=20 CHAOS_DUR=120s ./run_e4_gcp.sh   # caos mas agresivo y largo
# ============================================================
set -uo pipefail

VM_IP="${VM_IP:-34.28.237.11}"
PROJECT="${PROJECT:-starlit-zoo-480805-p0}"
ALERT_POLICY="${ALERT_POLICY:-projects/starlit-zoo-480805-p0/alertPolicies/12376820632252683090}"
BASE_URL="http://${VM_IP}:8002"
PCT="${PCT:-10}"
VUS="${VUS:-40}"
CHAOS_DUR="${CHAOS_DUR:-90s}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$PROJECT_ROOT"

K6_SCRIPT="$PROJECT_ROOT/gameday-lab/shared/k6_analytics.js"
E4_DIR="$SCRIPT_DIR"
LOG="$E4_DIR/run_e4_gcp.log"
TS_FILE="$E4_DIR/timestamps_gcp.txt"

mkdir -p "$E4_DIR"
: > "$LOG"
: > "$TS_FILE"
exec > >(tee -a "$LOG") 2>&1

ts() { date +%s%3N; }

echo "============================================================"
echo " E4-2 GCP — ${PCT}% errores en data-service"
echo " target      : ${BASE_URL}"
echo " proyecto    : ${PROJECT}"
echo " alert policy: ${ALERT_POLICY}"
echo " log         : ${LOG}"
echo "============================================================"

k6_run() {
  local phase="$1" dur="$2"
  echo ""
  echo "FASE: ${phase} (${dur})"
  docker run --rm --user "$(id -u):$(id -g)" \
    -v "$E4_DIR":/scripts \
    -v "$K6_SCRIPT":/app/harness.js:ro \
    grafana/k6 run \
    --env BASE_URL="$BASE_URL" \
    --env PHASE="$phase" \
    --env PREFIX="e4bgcp_" \
    --env DURATION="$dur" \
    --env VUS="$VUS" \
    /app/harness.js \
    || echo "[k6 ${phase} exit!=0 (umbral cruzado en caos es esperado)]"
  echo "$(ts) ${phase}" >> "$TS_FILE"
}

# 0) limpieza inicial
echo ""
echo "[0] Reset de fallos (pct=0)"
curl -s -X POST "${BASE_URL}/admin/failures?pct=0"; echo

# 1) baseline
k6_run baseline 60s

# 2) inyeccion
T0=$(date -u +%Y-%m-%dT%H:%M:%SZ)
echo "T0=${T0}" | tee -a "$TS_FILE"
echo "INYECCION activada: ${PCT}% de fallos en ${T0}"
curl -s -X POST "${BASE_URL}/admin/failures?pct=${PCT}"; echo

# 3) caos
k6_run chaos "${CHAOS_DUR}"

# 4) polling por self-metrico de la condicion (valor 1 = en violacion)
echo ""
echo "[4] Polling de la condicion de alerta (self-metrico, cada 15s, max 5 min)..."
echo "    monitoreando: monitoring.googleapis.com/alert_policy/condition_status"
echo "    policy       : ${ALERT_POLICY}"
TOKEN="$(gcloud auth print-access-token 2>/dev/null)"
INC=""
INC_START=""
for i in $(seq 1 20); do
  NOW_M=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  START_M=$(date -u -d '10 min ago' +%Y-%m-%dT%H:%M:%SZ)
  FOUND_AT=$(curl -s -H "Authorization: Bearer ${TOKEN}" \
    "https://monitoring.googleapis.com/v3/projects/${PROJECT}/timeSeries?filter=metric.type%3D%22monitoring.googleapis.com%2Falert_policy%2Fcondition_status%22&interval.startTime=${START_M}&interval.endTime=${NOW_M}" \
    | python3 -c "
import sys,json
from datetime import datetime
d=json.load(sys.stdin)
t0=datetime.fromisoformat('${T0}'.replace('Z','+00:00'))
found=''
for t in d.get('timeSeries',[]):
    blob=' '.join(str(v) for v in t['metric']['labels'].values())
    if '12376820632252683090' not in blob:
        continue
    for p in t.get('points',[]):
        v=p['value'].get('int64Value') or p['value'].get('doubleValue') or 0
        if float(v) >= 1:
            sd=datetime.fromisoformat(p['interval']['startTime'].replace('Z','+00:00'))
            if sd >= t0:
                found=p['interval']['startTime']
                break
    if found: break
print(found, end='')
")
  if [ -n "$FOUND_AT" ]; then
    INC="condition_status"
    INC_START="$FOUND_AT"
    echo "INCIDENTE DETECTADO (condicion en violacion desde): ${INC_START}"
    echo "INCIDENTE_START=${INC_START}" | tee -a "$TS_FILE"
    break
  fi
  sleep 15
done
[ -z "$INC" ] && echo "[sin violacion detectada en 5 min — corroborar en console > Monitoring > Alertas > Incidentes]"

# 5) recuperacion
echo ""
echo "[5] Recuperacion (pct=0)"
curl -s -X POST "${BASE_URL}/admin/failures?pct=0"; echo
k6_run recovery 60s

# 6) resumen MTTD
echo ""
echo ">>>> RESULTADOS >>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"
if [ -n "$INC_START" ]; then
  MTTD=$(python3 -c "
from datetime import datetime
t0 = datetime.fromisoformat('${T0}'.replace('Z','+00:00'))
t1 = datetime.fromisoformat('${INC_START}'.replace('Z','+00:00'))
s = (t1 - t0).total_seconds()
print(f'{s:.1f}s = {s/60:.2f} min')
")
  echo "  T0 (inyeccion)         : ${T0}"
  echo "  Incidente (Cloud Mon.) : ${INC_START}"
  echo "  MTTD                   : ${MTTD}"
else
  echo "  No hubo incidente para medir MTTD."
fi
echo "  Log completo : ${LOG}"
echo "  Timestamps   : ${TS_FILE}"
echo "  Evidencias k6:"
ls -la "$E4_DIR"/results_e4bgcp_*.json 2>/dev/null || echo "    (sin JSON de k6)"
echo ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>"