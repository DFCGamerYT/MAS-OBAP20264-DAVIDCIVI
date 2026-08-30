# Experimento E3: blackhole de red entre service-a y service-b

Este experimento queda planteado como diseno conceptual. No se ejecuto en el laboratorio porque se necesita una plataforma de chaos engineering, como Gremlin, o una infraestructura de Kubernetes para usar herramientas como LitmusChaos.

La idea es simular un tipo de fallo distinto a los experimentos anteriores: `service-b` sigue encendido y su nombre DNS sigue existiendo, pero los paquetes que salen de `service-a` nunca llegan al servicio de inventario. Para `service-a`, la llamada queda esperando hasta que se cumple el timeout.

Los valores de este documento son expectativas basadas en el codigo y en lo que se vio en E1 y E2. No son resultados medidos.

## Que se quiere probar

En E1 se detuvo `service-b`, por lo que el fallo aparecia casi de inmediato. En E2 se agrego latencia a la red y se vio que los threads de `service-a` se saturaban. E3 busca probar un caso mas severo: una conexion que queda colgada y no responde hasta llegar al timeout de 5 segundos.

Las preguntas principales serian:

- Que pasa con la capacidad de `service-a` cuando cada llamada de inventario espera el timeout completo?
- El cliente recibe un 500 o sigue recibiendo respuestas 200 con inventario degradado?
- El threadpool llega a ocuparse por completo?
- Las metricas, logs y trazas permiten detectar claramente el incidente?

## Herramienta propuesta

La plataforma propuesta es Gremlin, usando un ataque de tipo `network blackhole`. Gremlin instala un agente y permite crear ataques de red desde una interfaz o desde comandos. En este caso, el ataque se configuraria para descartar el trafico TCP hacia `service-b` en el puerto 8001.

Tambien existen otras herramientas de chaos engineering:

| Herramienta | Para que serviria en este caso | Requisito principal |
|---|---|---|
| Chaos Monkey | Simular caidas de instancias o servicios. | Infraestructura con aprovisionamiento automatico. |
| Gremlin | Crear fallos de red, CPU, memoria, DNS o procesos. | Agente y licencia o cuenta configurada. |
| LitmusChaos | Crear fallos en pods, red, CPU y disco. | Cluster Kubernetes. |

Gremlin se eligio como referencia porque su ataque blackhole se parece exactamente al escenario que se quiere probar. En este laboratorio no se configura ni se ejecuta el agente.

## Diferencia con E1 y E2

Los tres experimentos afectan la comunicacion entre `service-a` y `service-b`, pero el tipo de error es diferente.

| Experimento | Que ocurre | Resultado de la llamada |
|---|---|---|
| E1: outage | Se detiene `service-b`. | Error rapido al resolver o conectar. |
| E2: latencia | Los paquetes llegan, pero con retraso. | Respuesta lenta, pero valida. |
| E3: blackhole | Los paquetes se descartan sin responder. | La llamada queda esperando hasta el timeout. |

El blackhole es el caso mas costoso para la capacidad. No falla rapido como E1, ni responde lento como E2: mantiene los recursos ocupados durante todo el tiempo de espera.

## Como se ejecutaria

Antes de iniciar se levantaria el stack igual que en los otros experimentos:

```bash
docker compose up -d --build
```

Tambien se necesitara tener Gremlin instalado, autenticado y configurado para atacar solamente el host o contenedor de `service-a`. El ataque se debe limitar al destino de `service-b` y al puerto TCP 8001.

La secuencia propuesta seria esta:

| Fase | Duracion | Que ocurre |
|---|---:|---|
| Baseline | 60 s | Se mide el sistema sin fallos. |
| Caos | 90 s | Gremlin descarta el trafico de `service-a` hacia `service-b:8001`. |
| Recuperacion | 60 s | Se detiene el ataque y se vuelve a medir. |

Se puede reutilizar el generador de carga que ya existe en el proyecto:

```bash
./gameday-lab/shared/k6_chaos.js
```

El escenario mantendria 40 usuarios virtuales, igual que E1 y E2, para que los resultados se puedan comparar.

## Ejemplo de ataque

Este comando es solo una referencia. No debe ejecutarse en este laboratorio porque no hay un agente de Gremlin configurado.

```bash
gremlin attack network blackhole \
  -l <IP_de_service-b> \
  -p 8001 \
  -d 90 \
  --protocol tcp
```

La configuracion real puede variar segun la version de Gremlin y la forma en que se desplieguen los servicios. Lo importante es que el filtro sea especifico: solo trafico TCP desde `service-a` hacia `service-b` en el puerto 8001.

## Que se espera observar

`service-a` usa una llamada sincronica a `service-b` con un timeout de 5 segundos. Si la red queda en blackhole, esa llamada no recibe respuesta y termina fallando por timeout.

El codigo captura ese error y devuelve un objeto `inventory` con error, por lo que se espera que el cliente siga recibiendo HTTP 200, pero con inventario degradado.

La prediccion aproximada seria:

| Metrica | Resultado esperado | Motivo |
|---|---|---|
| Error HTTP | Cerca de 0% | `service-a` captura el timeout y responde el pedido. |
| Inventario degradado | Cerca de 100% | Las llamadas a `service-b` terminan por timeout. |
| Latencia p95 | Cerca de 5 s o mas | Cada llamada espera el timeout de `httpx`. |
| Throughput | Cerca de 8 RPS | Los 40 threads quedan ocupados casi 5 segundos. |
| Solicitudes activas | Cerca de 40 | El threadpool quedaria al limite. |

La estimacion de capacidad sale de dividir los 40 threads entre unos 5 segundos de espera:

$$
\text{capacidad aproximada} = \frac{40\ \text{threads}}{5\ \text{s}} \approx 8\ \text{RPS}
$$

Frente al baseline de alrededor de 285 RPS, seria una caida aproximada de 97%. Esta es una prediccion que debe comprobarse con una ejecucion real, no una conclusion definitiva.

## Que se deberia revisar

Durante la ejecucion se tendrian que consultar estas fuentes:

| Senal | Que ayudaria a confirmar |
|---|---|
| Resultados de k6 | Latencia, throughput, respuestas HTTP y respuestas degradadas. |
| `http_active_requests` en Prometheus | Si las solicitudes activas llegan al limite del threadpool. |
| Trazas de Jaeger | Si el span de llamada a inventario dura cerca de 5 segundos y se marca como error. |
| Logs de service-a | Mensajes de timeout al llamar a `service-b`. |
| Dashboard de latencia | Si detecta el aumento real de latencia. |

El histograma de OpenTelemetry ya usa buckets en segundos reales (se corrigio el problema de unidades que mostraba un p95 fijo de 4.75 s), pero oscila con el churn de conexiones en ventanas cortas. Por eso conviene seguir contrastando el dashboard con las mediciones externas de k6.

## Riesgos y rollback

Este tipo de prueba debe hacerse solo en un entorno de laboratorio. No se debe bloquear toda la red ni apuntar a servicios de produccion.

Para mantener el impacto controlado, el ataque debe cumplir estas reglas:

- Aplicarse solo a la ruta `service-a` hacia `service-b`.
- Filtrar por IP de destino y puerto TCP 8001.
- Tener una duracion corta y definida, por ejemplo 90 segundos.
- Contar con una persona responsable de detener el ataque.
- Comprobar que los servicios vuelvan a responder despues del rollback.

El rollback consistiria en detener el ataque desde Gremlin. Al quitar las reglas de descarte, las conexiones nuevas deberian volver a comunicarse con `service-b`. Las solicitudes que ya estaban esperando pueden tardar unos segundos en liberarse, porque todavia tienen que terminar o vencer su timeout.

## Conclusiones esperadas

1. Un blackhole puede ser mas dañino que una caida rapida porque ocupa los threads durante todo el timeout.
2. Responder HTTP 200 con un campo de error puede ocultar que la dependencia de inventario esta completamente inutilizable.
3. El error rate por si solo no alcanza para detectar incidentes de dependencias. Tambien se necesitan metricas de respuestas degradadas, latencia y solicitudes activas.
4. La ejecucion permitiria comprobar si las trazas y los logs muestran el timeout de una forma util para investigar un incidente.
5. Las correcciones de observabilidad planteadas en E1/E2 ya estan aplicadas al codigo (buckets de latencia en segundos, `trace_id` en logs de error y spans fallidos marcados como `ERROR`, metrica de respuestas degradadas y alerta de threadpool). E3 sirve para validarlas bajo una conexion colgada.

## Estado del experimento

E3 esta pendiente de ejecucion. E1 y E2 sirven como evidencia previa de que `service-a` puede ocultar fallos de una dependencia y de que una espera de red puede saturar su capacidad. Cuando exista acceso a Gremlin o a una plataforma equivalente, este documento puede usarse como guia para realizar la prueba de forma controlada.