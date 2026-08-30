# Experimento E1: caida de service-b

En este experimento se simula que `service-b` deja de funcionar mientras `service-a` sigue recibiendo peticiones. La idea es comprobar que pasa con la API, las metricas, los logs y las trazas cuando falla el servicio de inventario.

El fallo se provoca deteniendo el contenedor `otel-service-b` con Docker. Despues se vuelve a iniciar para comprobar si el sistema se recupera.

## Que se quiere probar

`service-a` atiende las peticiones en el puerto 8000 y consulta el inventario en `service-b`, que usa el puerto 8001. Cuando `service-b` no responde, `service-a` captura el error y devuelve el pedido igual, pero el campo `inventory` contiene un error.

La prueba sirve para responder estas preguntas:

- El cliente recibe errores HTTP cuando se cae el inventario?
- Las respuestas siguen llegando con los datos del pedido?
- Se puede detectar el problema en Prometheus, los logs o las trazas?
- El servicio vuelve a la normalidad despues del rollback?

## Antes de ejecutar

Hay que levantar el stack completo desde la raiz del proyecto:

```bash
docker compose up -d --build
```

Tambien conviene revisar que los contenedores principales esten arriba:

```bash
docker ps
```

Deberian aparecer al menos `otel-service-a` y `otel-service-b`.

## Como se ejecuta

Desde la raiz del proyecto se corre este comando:

```bash
./gameday-lab/experiments/E1/run_experiment_e1.sh
```

El script usa k6 con 40 usuarios virtuales y realiza estas fases:

| Fase | Duracion | Que ocurre |
|---|---:|---|
| Baseline | 60 s | Se mide el comportamiento normal del sistema. |
| Caos | 90 s | Se detiene `otel-service-b`. |
| Rollback | Variable | Se inicia otra vez `otel-service-b` y se espera su `/health`. |
| Recuperacion | 60 s | Se vuelve a medir el sistema con el servicio restaurado. |

El script tiene un `trap`, por lo que intenta levantar `service-b` incluso si la ejecucion se corta antes de terminar. Aun asi, al finalizar vale la pena revisar el estado con `docker ps`.

## Que hace el fallo

Durante la fase de caos se ejecuta:

```bash
docker stop otel-service-b
```

Al detener el contenedor, Docker deja de resolver el nombre `service-b` dentro de la red. Entonces, cuando `service-a` intenta pedir el inventario, la llamada falla. El codigo de `service-a` no responde con un 500; responde con un 200 y agrega algo parecido a esto:

```json
{
  "order": { "...": "..." },
  "inventory": { "error": "..." }
}
```

Por eso no basta con mirar solo los codigos HTTP: una respuesta puede ser 200 y aun asi venir incompleta.

## Resultados obtenidos

Re-ejecucion del 2026-08-30 con las mejoras de observabilidad aplicadas. Los valores de la ejecucion original (2026-08-27, sin mejoras) quedaron archivados en `gameday-lab/archive/2026-08-30/`. El detalle completo esta en `resultados_e1.txt` y los archivos JSON generados por k6.

| Metrica | Baseline | Caos | Recuperacion |
|---|---:|---:|---:|
| Peticiones | 17,171 | 13,229 | 16,898 |
| Throughput | 285.5 RPS | 146.8 RPS | 281.0 RPS |
| Latencia promedio | 89.26 ms | 221.61 ms | 91.56 ms |
| Latencia p95 | 139.37 ms | 218.94 ms | 142.42 ms |
| Latencia maxima | 318.78 ms | 7,281.90 ms | 223.00 ms |
| Error HTTP | 0% | 0% | 0% |
| Respuestas con inventario degradado | 0% | 100% | 0% |

Lo mas llamativo es que durante el caos el cliente no vio errores HTTP, pero el inventario fallo en todas las respuestas. El endpoint siguio devolviendo `200 OK`, asi que un indicador basado solo en disponibilidad o errores 5xx mostraria que todo esta bien.

Tambien bajo el throughput de 285.5 a 146.8 RPS y aparecieron peticiones lentas. El maximo de latencia subio de 318.78 ms a 7,281.90 ms: el reintento limitado de httpx (1 intento extra) agrega una segunda resolucion DNS que falla, y cuando el threadpool se satura las peticiones esperan en cola antes de resolverse como error de conexion.

## Que se observo en la observabilidad

### Prometheus

Los indicadores de entrada de `service-a` se mantuvieron en verde durante la caida:

- Disponibilidad: 100%.
- Error rate HTTP: 0%.
- Latencia p95 del histograma (ventana de caos): ~0.24 s (baseline y recovery ~0.23 s).

El histograma ya usa buckets en segundos reales y ya no muestra la linea plana en 4.75 s. Para este experimento el p95 de latencia no es un buen detector del fallo porque la caida de `service-b` falla rapido (resolucion DNS inmediata): la latencia casi no cambia. La señal util en Prometheus es la nueva metrica `http_degraded_responses_total` (respuestas 200 con inventario degradado), que durante el caos se mantuvo a ~220 cuentas por segundo y disparo la alerta `Servicio_Degradado_Dependencia`.

### Logs

Durante la fase de caos aparecieron 13,231 errores (100% con `trace_id`) similares a este:

```text
{"level": "ERROR", "message": "Error calling service-b: [Errno -2] Name or service not known", "trace_id": "...", "span_id": "..."}
```

El conteo coincide con las 13,229 peticiones de la fase de caos. Ahora cada log de error lleva `trace_id` y `span_id`, por lo que un error puntual se puede correlacionar con su traza en Jaeger.

### Trazas

El span `call.service-b.inventory` ahora queda marcado como `ERROR` con `otel.status_code=ERROR` y una excepcion registrada via `record_exception()`. En Jaeger el span aparece rojo durante la caida, en vez de verde como una llamada correcta.

## Conclusiones

1. Detener `service-b` no hizo que `service-a` dejara de responder, pero si hizo que todas las respuestas perdieran la informacion de inventario.
2. Un 200 no siempre significa que la respuesta este completa. En este caso, el error HTTP fue 0% mientras el inventario estuvo caido al 100%.
3. Los SLIs de disponibilidad y error rate no detectaron el fallo porque miden principalmente la respuesta final de `service-a`. La nueva metrica `http_degraded_responses_total` + la alerta `Servicio_Degradado_Dependencia` lo detectan al instante.
4. La traza y el log ya estan completos tras las mejoras: el span `call.service-b.inventory` lleva `ERROR` en Jaeger y el log de error porta `trace_id`, asi que se puede correlacionar el error puntual con su traza.
5. Despues de iniciar otra vez `service-b`, los valores de recuperacion volvieron cerca del baseline.

## Mejoras aplicadas

Cambios introducidos en el codigo despues de esta ejecucion para cubrir los defectos observados:

- [x] Metrica `http_degraded_responses_total` que cuenta respuestas `200` con inventario degradado (panel SLI-5 en Grafana + alerta `Servicio_Degradado_Dependencia`).
- [x] Span `call.service-b.inventory` marcado como `ERROR` con `record_exception()` cuando la llamada a `service-b` falla (Jaeger ya no lo muestra en verde).
- [x] Logs estructurados con `trace_id` y `span_id` inyectados automaticamente desde el contexto OTel, incluido el log de error.
- [x] Buckets del histograma `http_request_duration_seconds` en segundos reales mediante un `View` con boundaries explicitos (el p95 del dashboard deja de ser una linea plana en 4.75 s).
- [x] Timeout granular por etapa y 1 reintento limitado en la llamada httpx hacia `service-b` (configurables via `SERVICE_B_*_TIMEOUT`, defaults de 5 s).
- [ ] Pendiente: circuit breaker para la comunicacion entre servicios.

## Archivos que deja el experimento

| Archivo | Para que sirve |
|---|---|
| `run_experiment_e1.sh` | Ejecuta las cuatro fases y hace el rollback. |
| `results_baseline.json` | Resultado de k6 antes del fallo. |
| `results_chaos.json` | Resultado de k6 con `service-b` detenido. |
| `results_recovery.json` | Resultado de k6 despues del rollback. |
| `timestamps.txt` | Marcas de tiempo del fin de cada fase para consultar Prometheus. |
| `resultados_e1.txt` | Resumen detallado de la ejecucion realizada. |

Para detener el laboratorio cuando ya no se necesite:

```bash
docker compose down
```