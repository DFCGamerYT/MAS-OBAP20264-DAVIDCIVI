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

Estos datos corresponden a la ejecucion del 2026-08-27, previa a las mejoras de observabilidad que hoy tiene el codigo. El detalle completo esta en `resultados_e1.txt` y los archivos JSON generados por k6.

| Metrica | Baseline | Caos | Recuperacion |
|---|---:|---:|---:|
| Peticiones | 13,930 | 17,260 | 13,694 |
| Throughput | 231.6 RPS | 191.4 RPS | 227.7 RPS |
| Latencia promedio | 121.87 ms | 158.10 ms | 124.77 ms |
| Latencia p95 | 183.82 ms | 219.19 ms | 188.57 ms |
| Latencia maxima | 288.28 ms | 4,155.52 ms | 271.80 ms |
| Error HTTP | 0% | 0% | 0% |
| Respuestas con inventario degradado | 0% | 100% | 0% |

Lo mas llamativo es que durante el caos el cliente no vio errores HTTP, pero el inventario fallo en todas las respuestas. El endpoint siguio devolviendo `200 OK`, asi que un indicador basado solo en disponibilidad o errores 5xx mostraria que todo esta bien.

Tambien bajo el throughput y hubo algunas peticiones lentas. El valor maximo de latencia de unos 4 segundos muestra que algunas llamadas quedaron esperando antes de que el fallo se resolviera como error de conexion.

## Que se observo en la observabilidad

### Prometheus

Los indicadores de entrada de `service-a` se mantuvieron en verde durante la caida:

- Disponibilidad: 100%.
- Error rate HTTP: 0%.
- Latencia p95 del histograma: 4.75 s en las tres fases.

Ese ultimo valor no coincide con k6. El histograma de OpenTelemetry tiene los buckets mal escalados: se usan valores que terminan interpretandose como segundos cuando corresponden a milisegundos. Por eso el p95 del dashboard no sirve para comparar este experimento.

### Logs

Durante la fase de caos aparecieron 17,260 errores similares a este:

```text
Error calling service-b: [Errno -2] Name or service not known
```

Esto confirma que el problema se da al resolver el nombre de `service-b`. Los logs de error no incluyen `trace_id`, asi que cuesta relacionar un error puntual con su traza.

### Trazas

Las trazas de `service-a` se siguieron generando, pero el span `call.service-b.inventory` no quedo marcado como error. La excepcion se captura dentro del `try/except` y el span termina como si la llamada hubiera sido correcta.

## Conclusiones

1. Detener `service-b` no hizo que `service-a` dejara de responder, pero si hizo que todas las respuestas perdieran la informacion de inventario.
2. Un 200 no siempre significa que la respuesta este completa. En este caso, el error HTTP fue 0% mientras el inventario estuvo caido al 100%.
3. Los SLIs de disponibilidad y error rate no detectaron el fallo porque miden principalmente la respuesta final de `service-a`.
4. La traza y el log ayudan, pero estan incompletos: al span le falta el estado `ERROR` y al log de error le falta `trace_id`.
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