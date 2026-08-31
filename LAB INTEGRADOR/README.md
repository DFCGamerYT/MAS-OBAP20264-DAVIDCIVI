# LAB INTEGRADOR

Esta carpeta reúne la configuración del laboratorio y la referencia de comandos
usada en Google Cloud durante la Fase 2. El recorrido detallado de lo ejecutado
está en `Lista de comandos GCloud.txt` (ordenado por módulos A a C) y la
evidencia de los experimentos en `gameday-lab/experiments/E4/`.

## Lista de comandos GCloud

`Lista de comandos GCloud.txt` es el recorrido paso a paso de lo que se ejecutó
en Google Cloud durante la Fase 2, en el mismo orden en que se hizo: subida del
stack a la VM, verificación en Cloud Logging/Monitoring, alertas del Módulo B y
observabilidad de red del Módulo C. Cada bloque está marcado con su módulo.

Nota sobre credenciales: la contraseña de Cloud SQL no aparece en texto plano.
Los comandos la leen de la variable de entorno `GCP_DB_PASSWORD` y en el
archivo figura solo como un marcador redactado.

## configuracion

Aquí viven las definiciones de Cloud Monitoring y Logging usadas en los
módulos B y C, en formato JSON listo para `--from-file`:

| Archivo | Para qué es |
|---|---|
| `alert-policy-e4-b-aio.json` | Alerta AIOps del Módulo B (PromQL), para `data-service` |
| `alert-policy-e4-b-aio-mql.json` | Variante MQL de la alerta anterior, descartada |
| `alert-policy-e4-log.json` | Alerta de error rate por log-match (Módulo A, policy vigente) |
| `alert-policy-e4-c-traffic.json` | Alerta de tráfico entrante anómalo (Módulo C, N-S) |
| `logmetric-vpc-flow-ingress.json` | Métrica log-based sobre VPC Flow Logs de ingreso |
| `dashboard-golden-security.json` | Dashboard "Golden Signals de Seguridad" |

Las evidencias de los experimentos (resultados de k6, tiempos y scripts) están
en `gameday-lab/experiments/E4/`.