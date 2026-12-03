# Guion de la sustentación

**Duración objetivo:** 8 a 10 minutos.
**Objetivo:** demostrar arquitectura, balanceo, concurrencia, idempotencia y
tolerancia a fallos con evidencia en vivo.

## 1. Antes de empezar (10 minutos antes)

### 1.1 Si la demo es local

```powershell
cd "C:\Users\Yojan\Documents\Proyecto final SO"
powershell -ExecutionPolicy Bypass -File .\scripts\stop-all.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start-all.ps1
```

Abra una terminal para el panel:

```powershell
Start-Process "http://127.0.0.1:8080/"
```

### 1.2 Si la demo es en AWS

1. Encienda las cuatro instancias y espere los chequeos `2/2`.
2. Verifique el servicio en **cada** instancia:

```bash
# En bank-orchestrator
sudo systemctl is-active bank-orchestrator
# En bank-app-java
sudo systemctl is-active bank-app-java
# En bank-app-python
sudo systemctl is-active bank-app-python
# En bank-db
sudo systemctl is-active mysql
```

3. Restaure saldos en `bank-db`:

```bash
sudo mysql < /opt/banco/database/reset_demo.sql
```

4. Abra el túnel del panel desde su laptop:

```powershell
ssh -i "C:\keys\banco.pem" -N -L 8080:127.0.0.1:8080 ubuntu@<IP_PUBLICA_ORQUESTADOR>
```

5. Abra `http://127.0.0.1:8080/`.

### 1.3 Verificación rápida

```powershell
py tools\smoke_test.py --password 5678
```

Debe dar 20/20. Si falla, no empiece la demo: revise servicios y logs.

### 1.4 Ventanas sugeridas

| Ventana | Contenido |
|---|---|
| 1 | Diagrama de arquitectura o README |
| 2 | Cliente Java |
| 3 | Panel de métricas |
| 4 | Terminal para pruebas de carga/failover |
| 5 | Consola de base de datos (opcional) |

## 2. Apertura (1 minuto)

Frase de entrada:

> “Este es un sistema bancario distribuido de tres capas. El cliente Java solo
> conoce al orquestador. El orquestador balancea entre un servidor Java y uno
> Python. Ambos comparten una base de datos MySQL con transacciones ACID. La
> demo va a mostrar balanceo, concurrencia y failover.”

Señale el diagrama:

- Cliente -> orquestador `9000`.
- Orquestador -> app Java `9100` y app Python `9101`.
- Apps -> base de datos `3306`.
- Cliente **no** tiene ruta a los backends ni a la base.

## 3. Demostración funcional (2 minutos)

Abra el cliente:

```powershell
.\client-java\run.ps1
```

Si es AWS:

```powershell
.\client-java\run.ps1 -Host_ <IP_PUBLICA_ORQUESTADOR> -Port 9000
```

Secuencia:

1. Login: cuenta `1002`, contraseña `1234`.
   - Mencione: “La contraseña se valida con SHA-256 y sal; el token queda en la
     tabla `sessions`, compartida por ambos servidores”.
2. Consultar saldo: debe mostrar `500.00` y `Atendido por: ...`.
3. Consignar `50`: saldo `550.00`.
4. Retirar `25`: saldo `525.00`.
5. Consultar saldo: `525.00`.
6. Cerrar sesión y consultar de nuevo: debe exigir login.

Punto clave:

> “Cada respuesta dice qué servidor la atendió. El cliente no elige el nodo; eso
> lo hace el orquestador.”

## 4. Balanceo de carga (2 minutos)

En otra terminal:

```powershell
py tools\load_test.py --count 60 --account 1001 --password 1234 --op BALANCE
```

Mientras corre, cambie al panel y señale:

- Peticiones totales y conexiones activas.
- Columna “Atendidas” de ambos backends.
- Decisiones recientes: `app-java-1` y `app-python-1`.

Resultado esperado:

```text
Peticiones: 60 | OK: 60 | Errores: 0
app-java-1     30 (50%)
app-python-1   30 (50%)
```

Explique el algoritmo:

> “Es `least_connections` con `tie_slack=1`. Se elige el nodo con menos
> peticiones en vuelo. Si la diferencia es de una conexión o menos, se considera
> empate y se alterna con round-robin. Eso evita que un nodo ligeramente más
> rápido monopolice el tráfico.”

Si quiere una demostración visual del efecto de la carga, mencione que
`ARTIFICIAL_DELAY_MS` permite simular un nodo lento; no es necesario cambiarlo
en vivo.

## 5. Concurrencia e idempotencia (2 minutos)

Primero restaure saldos:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1
```

Lance 120 retiros de 10 sobre saldo 1000:

```powershell
py tools\concurrency_test.py --count 120 --amount 10 --op WITHDRAW --account 1001 --password 1234
```

Resultado esperado:

```text
Exitosas: 100
Rechazadas: 20
Saldo final: 0.0
Distribución: app-java-1 60, app-python-1 60
[PASS] Saldo final exacto
[PASS] Nunca hay saldo negativo
[PASS] Número de éxitos correcto
```

Explique:

> “Los 120 retiros llegaron al mismo tiempo. Sin control de concurrencia,
> varios podrían leer el mismo saldo y perder dinero. Cada operación hace
> `SELECT ... FOR UPDATE` sobre la fila de la cuenta, así que se serializan.
> Solo 100 caben; las otras 20 reciben `INSUFFICIENT_FUNDS`. El saldo final es
> exacto: 0.00.”

Idempotencia (puede ser verbal o con el smoke test):

> “Cada operación lleva un `request_id` único. Si la respuesta se pierde y el
> orquestador reintenta en el otro nodo, el segundo encuentra el movimiento en
> `movements` y devuelve el mismo resultado con `duplicate: true`; no mueve el
> dinero dos veces.”

## 6. Failover (2 minutos)

Detenga Java:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stop-backend.ps1 app-java
```

Espere 4 segundos y lance 30 consultas:

```powershell
py tools\load_test.py --count 30 --account 1002 --password 1234 --op BALANCE
```

Resultado esperado:

```text
Peticiones: 30 | OK: 30 | Errores: 0
app-python-1  30 (100%)
```

Muestre el panel: `app-java-1` debe estar `CAÍDO`.

> “El orquestador hace health checks cada 3 segundos. Al fallar Java, lo marca
> caído y manda todo a Python. El cliente no cambia nada.”

Reactive Java:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start-backend.ps1 app-java
```

Espere 5 segundos y repita:

```powershell
py tools\load_test.py --count 30 --account 1002 --password 1234 --op BALANCE
```

Debe volver a repartir 15/15.

> “La recuperación es automática: el health check lo vuelve a marcar disponible
> y el tráfico regresa sin reiniciar el orquestador.”

### 6.1 Si la demo es en AWS

En lugar de los scripts de PowerShell:

```bash
# En bank-app-java
sudo systemctl stop bank-app-java
# ... prueba ...
sudo systemctl start bank-app-java
```

El resto se ejecuta desde el equipo local apuntando a la IP pública del
orquestador.

## 7. Cierre (1 minuto)

Recapitule con cuatro frases:

1. **Arquitectura:** cliente -> orquestador -> dos servidores heterogéneos ->
   base de datos compartida.
2. **Balanceo:** menor número de conexiones con histéresis; 30/30 en la prueba.
3. **Concurrencia:** transacciones, bloqueo de fila e idempotencia; 100 retiros
   aplicados y 20 rechazados sin saldo negativo.
4. **Tolerancia a fallos:** un nodo caído no detuvo el servicio; el otro atendió
   el 100% y el sistema se recuperó solo.

Mencione las limitaciones con honestidad:

> “El orquestador y la base de datos son puntos únicos de fallo en esta versión
> académica. Un entorno real necesitaría TLS, replicación y al menos dos
> orquestadores. El protocolo y los security groups ya dejan la separación de
> capas lista para esa evolución.”

## 8. Preguntas previsibles

| Pregunta | Respuesta corta |
|---|---|
| ¿Por qué dos lenguajes? | Para demostrar que el protocolo y la base de datos son el contrato; la lógica es la misma en Java y Python. |
| ¿Cómo evitan perder dinero? | Transacción + `SELECT ... FOR UPDATE` + `CHECK balance >= 0` + `request_id UNIQUE`. |
| ¿Qué pasa si se cae el nodo después del `COMMIT`? | El reintento con el mismo `request_id` detecta el movimiento y devuelve el resultado sin duplicarlo. |
| ¿Por qué no round-robin simple? | Porque no considera la duración de las peticiones; `least_connections` se adapta a la carga real. |
| ¿Qué pasa si se cae el orquestador? | El servicio se interrumpe; es el punto único de fallo reconocido. Se resolvería con dos orquestadores y un balanceador externo. |
| ¿La base de datos es un cuello de botella? | Sí, es el recurso centralizado. El pool de conexiones y los índices lo acotan; para escalar se necesitaría replicación o particionado. |
| ¿Usan TLS? | No en esta versión académica; en AWS se mitiga con red privada y security groups. Es una mejora documentada. |
| ¿Cómo se comparte la sesión? | La tabla `sessions` está en la base compartida; ambos servidores validan el mismo token. |
| ¿Cómo se prueba el balanceo? | 60 peticiones concurrentes y el panel muestran el reparto 30/30. |
| ¿Cuál es el rol del sistema operativo? | Procesos, hilos, sockets, planificación, sincronización, bloqueos y tolerancia a fallos. |

## 9. Plan de respaldo

Si falla la red o AWS:

1. Cambie a la demo local con `start-all.ps1`.
2. Si el cliente no abre, use `tools/load_test.py` y `tools/smoke_test.py` como
   evidencia funcional.
3. Si el panel no carga, muestre los JSON de `/metrics` o los resultados de las
   pruebas guardados en `docs/pruebas.md`.
4. No improvise cambios de código durante la sustentación; explique la
   limitación y continúe.

## 10. Comandos de emergencia

```powershell
# Ver procesos y puertos
powershell -ExecutionPolicy Bypass -File .\scripts\status.ps1

# Reiniciar todo
powershell -ExecutionPolicy Bypass -File .\scripts\stop-all.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start-all.ps1

# Restaurar saldos
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1

# Logs
Get-Content .runtime\logs\orchestrator.err.log -Tail 50
Get-Content .runtime\logs\app-java.err.log -Tail 50
Get-Content .runtime\logs\app-python.err.log -Tail 50
```
