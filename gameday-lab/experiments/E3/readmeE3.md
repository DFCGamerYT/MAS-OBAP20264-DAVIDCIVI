# Experimento E3 — Diseño conceptual: Gremlin "Network Blackhole" (Chaos Monkey / Gremlin / Litmus)

> **Estado: DOCUMENTO DE DISEÑO — NO EJECUTADO.** Este experimento se plantea de forma **conceptual** sobre plataformas de caos comerciales (Chaos Monkey / Gremlin / Litmus). Contiene hipótesis **a validar**, no resultados. No se ejecutó en el laboratorio porque requiere infraestructura o licencias que no existen aquí (ver §1); su ejecución queda definida y pendiente como diseño accionable.

**Resumen en 3 números (predicción, no medición)**: throughput esperado **~8 RPS** · inventario degradado esperado **100%** · error rate esperado **0%**.

---

## 1. Las plataformas y por qué se eligió Gremlin

| Plataforma | Qué es | Tipo de caos | Requisito | Equivalente en el lab |
|---|---|---|---|---|
| **Chaos Monkey** (Netflix, OSS) | Terminación aleatoria de instancias en producción | Crash / disponibilidad | Infra con provisioning automático | **E1 ejecutado** (`docker stop` a mano, sin aleatoriedad) |
| **Gremlin** (comercial) | Agente instalado en hosts + orquestación con UI/CLI | Network, resource, state, shutdown, DNS | Agente + licencia (no requiere k8s) | **E2 ejecutado** (`tc netem` a mano) |
| **LitmusChaos** (OSS) | Operador + CRDs en Kubernetes | pod-delete, container-kill, network-chaos, stress, node-drain, disk-fill | Cluster Kubernetes | — |

Las dos plataformas Open Source más habituales son Chaos Monkey y Litmus; **Gremlin es la única de las tres que podría ejecutar fallos de red sobre Docker sin Kubernetes** — por eso su *blackhole* es el diseño elegido aquí. Ninguna de las tres está ejecutable en este laboratorio (sin cluster k8s ni licencia de agente); su técnica subyacente ya fue replicada de forma manual en **E1** (`docker stop`) y **E2** (`tc netem`).

---

## 2. La semántica del fallo (por qué este diseño es el más interesante)

El valor de *blackhole* frente a lo ya ejecutado no es la magnitud sino la **forma de fallar**. Los tres modos atacan la misma ruta `service-a → service-b`, pero se comportan distinto en el socket:

| Propiedad | E1 (ejecutado) — outage | E2 (ejecutado) — netem | **E3 (conceptual) — blackhole** |
|---|---|---|---|
| DNS de `service-b` | **retirado** por Docker | intacto | **intacto** |
| Paquetes hacia `service-b` | no existe host | retardados (500 ms±100 ms) | **descartados silenciosamente** |
| Conexión en `service-a` | error **inmediato** (refused) | respuesta **lenta** (~1.07 s) | **colgada** hasta timeout |
| Tipo de fallo | rápido | lento-aditivo | **lento-multiplicativo (hang)** |
| Inventario resultante | degradado 100% | degradado 0% | degradado **100%** (por timeout) |
| Effecto sobre el threadpool | nulo (falla en ms) | **satura (~84% caída)** | **saturación extrema (~96% caída)** |

**Insight lógico**: E1 falló *rápido* (conexión rechazada en milisegundos), E2 falló *lento* (todo responde, pero la red retrasa). El *blackhole* falla **colgado**: los paquetes no llegan y tampoco se devuelve ningún error de la pila TCP hasta que el timeout del cliente lo corta. Ese tipo de fallo es el que más daña la capacidad, porque cada petición ocupa su thread **sin producir trabajo útil durante todo el timeout**.

---

## 3. Diseño E3-B — Gremlin "Network Blackhole" sobre `service-a → service-b`

### 3.1 Ficha del experimento

| Campo | Valor |
|---|---|
| Herramienta | **Gremlin** — ataque `network blackhole` (agente en los hosts del cluster Docker) |
| Fallo exacto | Descartar **el 100%** del tráfico TCP desde `service-a` hacia el IP/puerto de `service-b` (8001). Sin tocar DNS, sin matar procesos |
| Blast radius | Solo la ruta del inventario `service-a → service-b`. PostgreSQL, exporters, OTel y el resto del tráfico no se ven afectados |
| Duración (propuesta) | Baseline 60 s → blackhole **90 s** → recovery 60 s (reusa el harness `shared/k6_chaos.js`, 40 VUs) |
| Rollback | **Gremlin `halt`** del ataque (corta la regla de drops en el agente; polémica de hasta ~1-2 s). Idempotente y eliminable en la UI |
| SLI/SLO a vigilar | error rate ≤5% · degraded-inventory · p95 < 500 ms · throughput · `http_active_requests` · MTTD |

### 3.2 Comando ilustrativo (conceptual — NO ejecutar en este entorno)

```bash
# Requiere: agente Gremlin instalado y autenticado en los hosts de service-a/service-b
# Ejemplo de API/CLI (sintaxis orientativa de la plataforma; no se ejecutara aqui):
gremlin attack network blackhole \
  -l <IP_de_service-b> \
  -p 8001 \
  -d 90 \
  --protocol tcp \
  --length 90s
# Orquestado ademas en la UI de Gremlin (start/stop del ataque) con el runbook del equipo.
# Anatema en el lab: romperia el laboratorio igualmente, pero su diseno es este documento.
```

### 3.3 Premisa de estado estable (deducible del código — control)

> **Cuando el tráfico `service-a → service-b` queda en blackhole, esperamos que el error rate HTTP que ve el cliente siga en ~0% y que el inventario se degrade al 100% (campo `inventory: {"error": ...}`).**

Justificación: el `httpx.get(..., timeout=5.0)` de `service-a/main.py:166` lanzará `TimeoutException` (subclase de `HTTPError`), que el `try/except` de las líneas 163-171 convierte en `inventory: {"error": ...}`. Idéntica firma que E1, pero llegada por *timeout* y no por *rechazo inmediato*. Es un control: seguro por lectura de código.

### 3.4 Hipótesis falsable (la que habría que validar con la ejecución)

> **En estado estable, cuando el tráfico hacia `service-b` queda en blackhole, esperamos que el efecto quede acotado a la petición aislada: inventario degradado, throughput solo ~−25%, y el threadpool de `service-a` (40 threads) **no** se sature porque el timeout de 5 s actúa como cortafuegos por petición.**

Esta afirmación **no es deducible del código**: depende del comportamiento *dinámico* (ocupación de threads, colas, candidatura de conexiones). Es la parte arriesgada y falsable del diseño.

### 3.5 Qué esperaríamos observar (razonamiento, no resultado)

Si la hipótesis fuera cierta, cada petición tardaría ~5 s (timeout) + ~55 ms (DB) ≈ **5.06 s por thread**. El threadpool de 40 threads (`def`, endpoints síncronos, `service-a/main.py:133`) sostendría:

```
capacidad ≈ 40 threads / 5.06 s ≈ 7.9 RPS
```

- **Capacidad ~8 RPS** vs los ~228 RPS de baseline → caída de throughput de **~−96%** (peor que el −84% de E2, porque ahora el tiempo de espera es el timeout completo, no 500 ms).
- Http en vuelo **fijo en ~40** (`http_active_requests`, `service-a/main.py:99-103`): pool 100% ocupado durante todo el blackhole.
- Inventario degradado **100%** y error rate **0%** (misma "mentira" de E1, ahora inducida por timeout en vez de DNS).
- Jaeger: el span `call.service-b.inventory` duraría **~5 s** y **tampoco** marcaría `ERROR` (falta `span.set_status(ERROR)` en el `except`, hallazgo de E1) → la traza no refleja el incidente más allá de una duración enorme.
- Recurrencia esperada: histograma OTel a **4.75 s constante** (defecto de buckets de E1/E2 persistente) → el dashboard no alertaría latencia.
- **Recuperación lenta en la fase final**: las colas formadas drenan en LIFO; el pool tardaría unos segundos en vaciarse tras `halt`, pero con `tc`/Gremlin limpios la latencia volvería al baseline en la primera ventana.

### 3.6 Divergencia a buscar (el "descubrimiento" del diseño)

La hipótesis dice *"timeout acota el daño"* (efecto aislado, −25%). El razonamiento dinámico sugiere que **no**: el modo *colgado* transforma la degradación en **saturación extrema** (−96%), acumulando colas y enlenteciendo incluso las peticiones que solo tocan la BD. El aprendizaje esperado: *el timeout es un cortafuegos **por petición**, no **por sistema***; bajo hang, trae más daño que beneficio sin un límite global de concurrencia.

### 3.7 Evidencia a recolectar (si se ejecutara)

| Señal | Fuente |
|---|---|
| k6 por fase: error rate, degraded %, p95/p99, throughput | `shared/k6_chaos.js` (reusable) |
| `http_active_requests` fijo en ~40 | Prometheus (`service-a/main.py:99-103`) |
| Span `call.service-b.inventory` de ~5 s sin ERROR | Jaeger |
| Logs `Error calling service-b: ...` (17 200+ líneas, sin `trace_id`) | logs de service-a |
| p95 del histograma en 4.75 s constante | Prometheus (recurrencia del defecto) |

### 3.8 Riesgos y guarda-rallas (práctica segura)

- Ejecutar solo en **ventana aprobada** y contra entorno de laboratorio, jamás contra un SLO de producción.
- Compatir el hecho con el incident command del lab (comunicación previa antes del `start` y del `halt`).
- El ataque se mantiene **acotado a la ruta del inventario** (IP+puerto 8001); no bloquear salud, collectors ni BBDD.
- Rollback garantizado por diseño: `halt` de Gremlin + `trap` del orquestador replicando el patrón de E1/E2.
- No ejecutar si el pool está cerca del límite en estado estable (baseline < 10 threads libres).

---

## 4. Cierre: qué aprendería esta ejecución

Los tres modos atacan la misma dependencia y los tres dejan **el dashboard de errores en verde**:

| Modo | Sock seguridad | Inventario | Throughput | p95 | ¿Visible en SLI de error? |
|---|---|---|---|---|---|
| E1 fail-fast (DNS) | rechazo inmediato | 100% degradado | −17% | ~219 ms | no |
| E2 slow (netem) | respuesta lenta | 0% degradado | **−84%** | **×6.8** | no |
| **E3 hang (blackhole)** | **colgado 5 s** | 100% degradado | **~−96%** | **~5 s** | no |

El diseño confirma la lección transversal del laboratorio: **el patrón "SIEMPRE responde 200" enmascara cualquier modo de fallo de una dependencia** — sea que la dependencia muera, vaya lenta o se cuelgue. La mejora prioritaria que este diseño perseguiría validar es la visibilidad (SLI de latencia real, `active_requests`, `span.set_status(ERROR)`, `trace_id` en logs), no otra capa de resiliencia.

---

## Anexo — Catalogo de fallos disponibles (referencia)

| Plataforma | Fallos disponibles |
|---|---|
| Chaos Monkey | Terminación aleatoria de instancias, sin aviso |
| Gremlin | Network: latency, packet loss, **blackhole**; Resource: CPU, memory; State: kill process; Shutdown; DNS failure |
| Litmus | pod-delete, container-kill, network-chaos (loss/latency), stress-chaos, node-drain, disk-fill, DNS-chaos |

Diseño conceptual sin ejecución — para reproducir la *técnica* de blackhole sin Gremlin en futuras iteraciones, el lab ya dispone del mecanismo equivalente: `tc qdisc` con `drop` (o `u32` + `police`) sobre la misma ruta filtrada de E2.