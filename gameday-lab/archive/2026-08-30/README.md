# Snapshot de evidencias — 2026-08-30

Copiado de `gameday-lab/experiments/E1` y `E2` ANTES de re-ejecutar los
experimentos con las mejoras de observabilidad aplicadas (2026-08-30).

## Origen de los valores

- Ejecucion original de los experimentos: **2026-08-27**.
- Contenido: `results_*.json` (k6), `timestamps.txt` y `resultados_e1.txt`.
- Estos numeros reflejan el estado anterior a las correcciones:
  - span `call.service-b.inventory` sin estado `ERROR`;
  - logs de error sin `trace_id`;
  - histograma de latencia con buckets en unidades incorrectas (p95 plano en 4.75 s);
  - sin metrica de respuestas degradadas.

## Para restaurar

```bash
# Desde la raiz del proyecto:
cp gameday-lab/archive/2026-08-30/E1/* gameday-lab/experiments/E1/
cp gameday-lab/archive/2026-08-30/E2/* gameday-lab/experiments/E2/
```