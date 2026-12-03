# Pruebas y evidencias

Este documento describe cómo reproducir las pruebas del sistema y registra los
resultados obtenidos en la validación local del **1 de diciembre de 2026**.

> Los valores de latencia y throughput corresponden a una ejecución sobre
> `127.0.0.1` en un equipo de desarrollo. Sirven como evidencia funcional, no
> como benchmark de producción.

## 1. Entorno

| Elemento | Valor |
|---|---|
| Sistema operativo | Windows 10 Enterprise LTSC |
| CPU | AMD Ryzen 5 5600GT, 4 procesadores lógicos |
| Memoria | 16 GB |
| Java | OpenJDK 23.0.2 |
| Python | 3.12.7 |
| Base de datos | MySQL 8.4.3 (Laragon) en el puerto 3307 |
| Orquestador | `127.0.0.1:9000` |
| App Java | `127.0.0.1:9100` |
| App Python | `127.0.0.1:9101` |
| Panel | `http://127.0.0.1:8080/` |

Los componentes corren en la misma máquina y se comunican por loopback. En AWS
la latencia será mayor porque el cliente, el orquestador, los servidores y la
base de datos están en instancias distintas.

## 2. Preparación

Desde la raíz del proyecto:

```powershell
.\scripts\setup-local.ps1
.\scripts\start-all.ps1
```

Si PowerShell bloquea la ejecución de scripts:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-local.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start-all.ps1
```

Comprobar que los puertos están abiertos:

```powershell
foreach ($p in 3307, 9000, 9100, 9101, 8080) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $p); "$p abierto" }
    catch { "$p cerrado" }
    finally { $c.Close() }
}
```

Antes de cualquier prueba que modifique saldos:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1
```

El reset deja:

| Cuenta | Titular | Saldo |
|---|---|---|
| 1001 | Ana Torres | 1000.00 |
| 1002 | Luis Gómez | 500.00 |
| 1003 | María Rodríguez | 2500.00 |
| 1004 | Carlos Pérez | 0.00 |

## 3. Prueba funcional

### Comando

```powershell
py tools\smoke_test.py --password 5678
```

### Objetivo

Validar el flujo completo y los errores de negocio con la cuenta 1004, que
inicia en 0.00. El script restaura la cuenta a 0.00 al finalizar.

### Resultado

```text
==================================================================
   PRUEBA FUNCIONAL - SISTEMA BANCARIO DISTRIBUIDO
==================================================================
 Orquestador: 127.0.0.1:9000 | Cuenta: 1004
==================================================================
 [PASS] Rechaza contraseña incorrecta  (AUTH_FAILED)
 [PASS] Login correcto  (LOGIN_OK)
 [PASS] Consulta de saldo  (0.0)
 [PASS] La cuenta 1004 inicia en 0.00  (0.0)
 [PASS] Rechaza retiro sin fondos  (INSUFFICIENT_FUNDS)
 [PASS] El saldo no cambia tras el rechazo  (0.0)
 [PASS] Consignación exitosa  (DEPOSIT_OK)
 [PASS] Saldo después de consignar  (100.0)
 [PASS] Reintento idempotente no duplica el dinero  (duplicate=True saldo=100.0)
 [PASS] Rechaza request_id reutilizado con otro monto  (REQUEST_ID_CONFLICT)
 [PASS] Retiro con fondos suficientes  (WITHDRAW_OK)
 [PASS] Saldo después del retiro  (59.75)
 [PASS] Rechaza monto cero  (INVALID_AMOUNT)
 [PASS] Rechaza monto negativo  (INVALID_AMOUNT)
 [PASS] Rechaza monto tres decimales  (INVALID_AMOUNT)
 [PASS] Rechaza consultar otra cuenta con el token  (AUTH_MISMATCH)
 [PASS] Cierre de sesión  (LOGOUT_OK)
 [PASS] El token deja de ser válido tras logout  (AUTH_REQUIRED)
 [PASS] Cuenta restaurada a 0.00  (0.0)
 [PASS] Se usaron ambos servidores de aplicación  (app-java-1, app-python-1)

==================================================================
 RESULTADO: 20 verificaciones correctas
==================================================================
```

**Veredicto:** 20/20 correctas. Se observó el uso de ambos servidores dentro de
una misma sesión, lo que confirma que la sesión es compartida.

## 4. Prueba de carga y balanceo

### Comando

```powershell
py tools\load_test.py --count 60 --account 1001 --password 1234 --op BALANCE
```

### Objetivo

Lanzar 60 consultas simultáneas y comprobar que no hay errores y que el
orquestador reparte la carga.

### Resultado

```text
==============================================================
   PRUEBA DE CARGA - SISTEMA BANCARIO DISTRIBUIDO
==============================================================
 Orquestador: 127.0.0.1:9000
 Peticiones simultáneas: 60 | Operación: BALANCE
==============================================================
Sesión iniciada: 1001 - Ana Torres
Saldo inicial: 0.0
Lanzando 60 peticiones concurrentes...

================= RESULTADOS =================
 Peticiones: 60 | OK: 60 | Errores: 0
 Tiempo total: 84.1 ms | Throughput: 713.3 req/s
 Latencia: min 7.31 | avg 37.50 | p50 34.13 | p95 70.94 | max 72.22 ms

 Distribución por servidor de aplicación:
   app-java-1         30  (50.0%)
   app-python-1       30  (50.0%)

 Saldo final: 0.0
==============================================
```

> En esta ejecución la cuenta 1001 tenía saldo 0.00 por una prueba de
> concurrencia anterior. La operación es de solo lectura, así que el saldo no
> afecta el resultado del balanceo. Ejecute `reset-demo.ps1` si desea ver 1000.00.

**Veredicto:** 60/60 correctas, 0 errores, reparto exacto 30/30, 713.3 req/s.

### Prueba equivalente desde Java

```powershell
$env:BANK_PASSWORD = "1234"
"1002" | powershell -ExecutionPolicy Bypass -File .\client-java\run-loadtest.ps1 -Count 40 -Operation BALANCE
```

Resultado:

```text
 Peticiones: 40 | OK: 40 | Errores: 0
 Tiempo total: 63,2 ms | Throughput: 632,7 req/s
 Latencia: min 13,54 | avg 35,43 | p50 35,81 | p95 52,06 | max 53,47 ms
 Distribución:
   app-java-1         20  (50,0%)
   app-python-1       20  (50,0%)
 Saldo final de la cuenta 1002: 500.00
```

La salida usa coma decimal porque el cliente Java formatea con locale español.
El protocolo siempre usa punto decimal.

## 5. Prueba de concurrencia y consistencia

### Comando

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1
py tools\concurrency_test.py --count 120 --amount 10 --op WITHDRAW --account 1001 --password 1234
```

### Objetivo

Lanzar 120 retiros simultáneos de 10.00 contra un saldo de 1000.00. Solo deben
aplicarse 100; los otros 20 deben rechazarse. El saldo final debe ser 0.00 y
nunca negativo. Además, ambos servidores deben participar.

### Resultado

```text
================================================================
   PRUEBA DE CONCURRENCIA - CONSISTENCIA DE SALDOS
================================================================
 Orquestador: 127.0.0.1:9000
 Operación: WITHDRAW x 120 de 10 | Cuenta: 1001
================================================================
Saldo inicial: 1000.0
Lanzando 120 operaciones simultáneas...

================= RESULTADOS =================
 Tiempo total: 233.6 ms
 Latencia: avg 124.65 ms | max 210.96 ms
 Exitosas: 100 (esperadas: 100)
 Rechazadas: 20
 Saldo final: 0.0 (esperado: 0.0)

 Distribución por servidor (todas las peticiones):
   app-java-1         60
   app-python-1       60

 Códigos de error:
   INSUFFICIENT_FUNDS     20

================= VERIFICACIÓN ================
 [PASS] Saldo final exacto
 [PASS] Nunca hay saldo negativo
 [PASS] Número de éxitos correcto
 [PASS] Solo rechazos por INSUFFICIENT_FUNDS
 [PASS] Ambos servidores participaron
===============================================
 RESULTADO: CONSISTENCIA CORRECTA
```

**Veredicto:** consistencia correcta. El `SELECT ... FOR UPDATE` serializó las
actualizaciones y la restricción `balance >= 0` respaldó la validación de la
aplicación. No se perdió ni se duplicó dinero.

Después de esta prueba hay que volver a ejecutar `reset-demo.ps1`, porque la
cuenta 1001 queda en 0.00.

## 6. Prueba de failover

### 6.1 Detener un nodo

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stop-backend.ps1 app-java
Start-Sleep -Seconds 4
py tools\load_test.py --count 30 --account 1002 --password 1234 --op BALANCE
```

Resultado:

```text
 Peticiones: 30 | OK: 30 | Errores: 0
 Tiempo total: 2051.3 ms | Throughput: 14.6 req/s
 Latencia: min 4.76 | avg 553.09 | p50 16.68 | p95 2045.09 | max 2045.14 ms
 Distribución:
   app-python-1       30  (100.0%)
 Saldo final: 500.0
```

**Veredicto:** 30/30 correctas, sin errores, todas atendidas por el nodo Python.
La latencia alta de algunos intentos corresponde a la transición: el
orquestador todavía tenía que marcar el nodo Java como caído y algunas
peticiones esperaron el timeout de conexión antes de reintentar. Una vez
estabilizado el estado, el nodo restante respondió con normalidad.

### 6.2 Reiniciar el nodo

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start-backend.ps1 app-java
Start-Sleep -Seconds 5
py tools\load_test.py --count 30 --account 1002 --password 1234 --op BALANCE
```

Resultado:

```text
 Peticiones: 30 | OK: 30 | Errores: 0
 Tiempo total: 45.5 ms | Throughput: 659.4 req/s
 Latencia: min 5.18 | avg 23.64 | p50 22.78 | p95 39.81 | max 39.92 ms
 Distribución:
   app-java-1         15  (50.0%)
   app-python-1       15  (50.0%)
 Saldo final: 500.0
```

**Veredicto:** el nodo volvió a recibir tráfico automáticamente y el reparto
regresó a 50/50 sin reiniciar el orquestador ni el cliente.

### 6.3 Qué demuestra

- El health check detecta la caída y el retorno.
- El orquestador reintenta en el nodo sano.
- El cliente no necesita cambiar su configuración.
- La sesión sigue siendo válida porque vive en la base de datos.
- Las operaciones de solo lectura son seguras de reintentar; las monetarias
  están protegidas por `request_id`.

## 7. Prueba manual del cliente

```powershell
.\client-java\run.ps1
```

Flujo sugerido:

1. Opción `1`, cuenta `1002`, contraseña `1234`.
2. Opción `2`: debe mostrar saldo 500.00 y el servidor que atendió.
3. Opción `3`, monto `10`: consignación exitosa; saldo 510.00.
4. Opción `4`, monto `5`: retiro exitoso; saldo 505.00.
5. Opción `2`: confirma 505.00.
6. Opción `5`: cierra la sesión.
7. Opción `2`: debe responder que no hay sesión activa.

También se puede apuntar el cliente a otro host:

```powershell
.\client-java\run.ps1 -Host_ 54.123.45.67 -Port 9000
```

En AWS, el cliente solo necesita la IP pública del orquestador. No debe tener
acceso directo a `9100`, `9101` ni a la base de datos.

## 8. Prueba del panel de métricas

Abrir `http://127.0.0.1:8080/` durante una prueba de carga. Debe mostrar:

- Peticiones totales, exitosas y con error.
- Conexiones activas.
- Estado `DISPONIBLE`/`CAÍDO` de cada backend.
- Peticiones atendidas y errores por backend.
- Última latencia y último chequeo.
- Las últimas 30 decisiones con la columna "enviado a".

El endpoint JSON es útil para guardar evidencia:

```powershell
Invoke-RestMethod http://127.0.0.1:8080/metrics | ConvertTo-Json -Depth 5
```

Durante el failover, el panel debe mostrar `app-java-1` como `CAÍDO` y todo el
tráfico en `app-python-1`. Al reiniciar Java, vuelve a `DISPONIBLE`.

## 9. Prueba de idempotencia manual

La prueba funcional ya cubre este caso. Para observarlo con un cliente propio:

1. Enviar un `DEPOSIT` con `request_id = "prueba-001"` y monto `100`.
2. Repetir exactamente la misma petición.
3. La segunda respuesta debe ser `OK`, con `"duplicate": true`, y el saldo no
   debe subir otra vez.
4. Reutilizar `"prueba-001"` con monto `50`.
5. La respuesta debe ser `REQUEST_ID_CONFLICT` y el saldo no debe cambiar.

## 10. Prueba de reinicio de la base de datos

No forma parte de la demostración habitual, pero es útil para comprobar el
manejo de errores:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stop-db.ps1
py tools\load_test.py --count 5 --account 1001 --password 1234 --op BALANCE
powershell -ExecutionPolicy Bypass -File .\scripts\start-db.ps1
```

Con la base detenida, los health checks fallan y el orquestador responde
`NO_BACKENDS` (o los backends devuelven `DB_UNAVAILABLE` si la caída ocurre entre
dos health checks). No debe haber corrupción de saldos. Al levantar la base, el
sistema se recupera solo tras el siguiente health check.

## 11. Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `No se puede cargar el archivo ... porque la ejecución de scripts está deshabilitada` | Política de PowerShell | Ejecutar con `powershell -ExecutionPolicy Bypass -File ...` |
| `El puerto 9000/9100/9101 ya está ocupado` | Procesos huérfanos de una prueba anterior | `.\scripts\stop-all.ps1` y volver a arrancar |
| `No se encontró un servidor MySQL ni MariaDB` | No hay motor detectado | Instalar MySQL/MariaDB o revisar Laragon/XAMPP; luego `setup-local.ps1` |
| Login falla siempre | Saldos/datos modificados o contraseña incorrecta | Ejecutar `reset-demo.ps1`; usar `1234` (o `5678` para 1004) |
| Solo responde un servidor | El otro está caído o el puerto no abrió | Revisar `.runtime/logs/app-java.err.log` y `.runtime/logs/app-python.err.log` |
| El panel muestra `CAÍDO` en ambos | Base de datos caída | Revisar `.runtime/logs/db-error.log`, levantar la base |
| El cliente dice `ERROR DE RED` | Orquestador caído o IP/puerto incorrectos | Verificar `9000` y el security group en AWS |

## 12. Resumen de resultados

| Prueba | Resultado |
|---|---|
| Funcional (`smoke_test.py`) | 20/20 PASS |
| Carga 60 BALANCE (Python) | 60/60 OK, 30/30, 713.3 req/s |
| Carga 40 BALANCE (Java) | 40/40 OK, 20/20, 632.7 req/s |
| Concurrencia 120 retiros | 100 OK, 20 `INSUFFICIENT_FUNDS`, saldo 0.00, 60/60 |
| Failover con Java caído | 30/30 OK, 100% Python, 0 errores |
| Recuperación de Java | 30/30 OK, 15/15 |
| Sesión compartida | Confirmada en smoke test (ambos nodos) |
| Idempotencia | Confirmada en smoke test |
| Panel de métricas | Disponible en `:8080`, JSON en `/metrics` |
