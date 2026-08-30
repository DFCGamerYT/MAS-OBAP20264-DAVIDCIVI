# Experimento E2: latencia entre service-a y service-b

En este experimento se agrega retraso a la comunicacion de `service-a` hacia `service-b`. La meta es ver como responde el sistema cuando el inventario sigue disponible, pero tarda mucho mas de lo normal.

Se usa `tc netem`, una herramienta de Linux para simular problemas de red. El retraso se aplica desde un contenedor auxiliar que comparte la red de `service-a`, asi no es necesario modificar el codigo de los servicios.

## Que se quiere probar

`service-a` recibe las peticiones de pedidos en el puerto 8000 y consulta el inventario en `service-b`, que usa el puerto 8001. Si esa llamada se vuelve lenta, se espera que la respuesta tarde mas, aunque el inventario siga llegando correctamente.

Con esta prueba se busca responder lo siguiente:

- Cuanto aumenta la latencia de las peticiones a `/order`?
- El cliente recibe errores HTTP o datos de inventario incompletos?
- Que pasa con el throughput cuando varias peticiones esperan a `service-b`?
- El sistema vuelve a valores normales despues de quitar la latencia?

## Antes de ejecutar

Desde la raiz del proyecto hay que levantar los contenedores:

```bash
docker compose up -d --build
```

Despues se puede comprobar que los servicios principales esten en ejecucion:

```bash
docker ps
```

Deberian aparecer `otel-service-a` y `otel-service-b`.

## Como se ejecuta

El experimento se inicia desde la raiz del proyecto con este comando:

```bash
./gameday-lab/experiments/E2/run_experiment_e2.sh
```

El script ejecuta k6 con 40 usuarios virtuales y sigue tres fases:

| Fase | Duracion | Que ocurre |
|---|---:|---|
| Baseline | 60 s | Se mide el sistema sin cambios en la red. |
| Caos | 90 s | Se agrega retraso a las conexiones de `service-a` hacia `service-b`. |
| Recuperacion | 60 s | Se eliminan las reglas de red y se vuelve a medir. |

Por defecto, el retraso configurado es de 500 ms con un jitter de 100 ms. Se puede cambiar antes de ejecutar el script:

```bash
TIEMPO_DELAY_MS=800 TIEMPO_JITTER_MS=150 ./gameday-lab/experiments/E2/run_experiment_e2.sh
```

## Como se inyecta la latencia

El script construye una imagen auxiliar llamada `gameday-netem-helper` y la ejecuta compartiendo el network namespace de `otel-service-a`. Dentro de ese contenedor se aplican reglas `tc` sobre la interfaz de red.

La regla importante filtra solo los paquetes cuyo destino es la IP de `service-b`. Eso significa que no se intenta retrasar toda la red del laboratorio: PostgreSQL, Prometheus, OpenTelemetry y los health checks quedan fuera de la prueba.

De forma simplificada, el comando hace esto:

```bash
tc qdisc add dev eth0 parent 1:1 netem delay 500ms 100ms distribution normal
```

Cuando termina la fase de caos, el script borra la cola de trafico y elimina el contenedor auxiliar. Tambien hay un `trap` para intentar hacer este rollback si el experimento se interrumpe.

## Resultados obtenidos

Los siguientes valores son los resultados guardados por k6 en los archivos JSON del experimento, de la re-ejecucion del 2026-08-30 con las mejoras de observabilidad aplicadas. La ejecucion original (2026-08-27, sin mejoras) quedo archivada en `gameday-lab/archive/2026-08-30/`.

| Metrica | Baseline | Caos | Recuperacion |
|---|---:|---:|---:|
| Peticiones procesadas | 17,106 | 3,242 | 17,142 |
| Throughput | 284.4 RPS | 35.5 RPS | 285.0 RPS |
| Latencia promedio | 89.8 ms | 1,066.9 ms | 89.5 ms |
| Latencia p90 | 130.3 ms | 1,255.1 ms | 129.8 ms |
| Latencia p95 | 140.7 ms | 1,305.0 ms | 140.6 ms |
| Latencia maxima | 223.5 ms | 1,545.2 ms | 219.1 ms |
| Error HTTP | 0% | 0% | 0% |
| Respuestas con inventario degradado | 0% | 0% | 0% |

Lo primero que se ve es que no hubo errores HTTP. `service-b` nunca se detuvo, asi que siguio devolviendo inventario valido. Sin embargo, las respuestas tardaron mucho mas y el throughput bajo de aproximadamente 284 RPS a 35.5 RPS.

La latencia no aumento solo 500 ms como se podria pensar al principio. El retraso se aplica a paquetes de red, y cada solicitud puede necesitar varios intercambios. Ademas, las peticiones de `service-a` esperan de forma sincronica la respuesta de `service-b`.

## Por que bajo tanto el throughput

`service-a` tiene endpoints sincronicos que se ejecutan en un threadpool de unas 40 posiciones. Mientras una peticion espera la respuesta de inventario, mantiene ocupado uno de esos threads.

En el baseline, una solicitud dura cerca de 90 ms. Con la latencia inyectada, la espera pasa a ser de alrededor de 1 segundo. Si los 40 threads quedan ocupados esperando la red, las nuevas peticiones se acumulan hasta que alguno se libera.

Por eso el efecto no fue una subida leve de latencia. El threadpool llego cerca de su limite y el servicio solo pudo procesar unas 35 peticiones por segundo durante el caos.

## Que se vio en la observabilidad

### Prometheus

La metrica `http_active_requests` de `service-a` llego a 40 durante la fase de caos. Ese dato es consistente con un threadpool de 40 threads ocupado casi por completo.

El histograma de latencia `http_request_duration_seconds` ahora usa buckets en segundos reales y ya no aparece fijo en 4.75 s. En ventanas de la fase de caos el p95 del servidor se midio en ~2.4 s, y bajo a ~0.23 s en baseline y recuperacion. k6 sigue siendo la referencia principal para medir la latencia end-to-end, porque el histograma del servidor mide el handler aislado y en ventanas cortas los valores oscilan con el churn de conexiones TCP bajo netem.

### Logs y trazas

No se esperaban logs de error importantes porque la dependencia no dejo de responder. Las trazas sirven para ver que la llamada a `service-b` tarda mas, pero el indicador mas claro del problema fue la combinacion de latencia alta y solicitudes activas cerca del limite.

## Conclusiones

1. Una dependencia lenta puede afectar gravemente al sistema aunque no genere respuestas 5xx ni datos degradados.
2. Durante el caos, el p95 paso de 140.7 ms a 1,305.0 ms y el throughput bajo cerca de 88%.
3. El cuello de botella fue el threadpool de `service-a`: los threads quedaron esperando la llamada sincronica hacia `service-b`.
4. Despues del rollback, la latencia y el throughput volvieron a valores similares al baseline.
5. Solo vigilar el error rate no es suficiente. Tambien hay que observar latencia, solicitudes en curso y capacidad disponible.

## Mejoras aplicadas

- [x] Alerta `ServiceA_ThreadpoolSaturado` para `http_active_requests` cuando se acerca al limite del threadpool (>35 durante 1m).
- [x] Timeout por etapa, configurables via `SERVICE_B_*_TIMEOUT` (default 5 s), y 1 reintento limitado hacia `service-b`.
- [x] Buckets del histograma `http_request_duration_seconds` en segundos reales (View con boundaries explicitos).
- [x] Metrica `http_degraded_responses_total` + alerta `Servicio_Degradado_Dependencia` (panel SLI-5).
- [x] Logs con `trace_id`/`span_id` y span `call.service-b.inventory` marcado como `ERROR` cuando falla la dependencia.
- [ ] Pendiente: llamadas asincronicas con `httpx.AsyncClient` para no mantener un thread bloqueado mientras se espera la red.
- [ ] Pendiente: circuit breaker para evitar que una dependencia lenta acumule peticiones.
- [ ] Pendiente: definir un SLO de latencia formal.

## Archivos generados

| Archivo | Para que sirve |
|---|---|
| `run_experiment_e2.sh` | Orquesta baseline, caos, rollback y recuperacion. |
| `results_baseline.json` | Resultado de k6 sin latencia inyectada. |
| `results_chaos.json` | Resultado de k6 durante la latencia de red. |
| `results_recovery.json` | Resultado de k6 despues de quitar las reglas de red. |
| `timestamps.txt` | Marcas de tiempo del fin de cada fase para consultar las metricas. |

Para apagar el laboratorio cuando ya no sea necesario:

```bash
docker compose down
```