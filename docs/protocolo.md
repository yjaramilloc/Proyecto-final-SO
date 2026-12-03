# Protocolo de mensajes

Este documento define el protocolo que usan el cliente Java, el orquestador
Python y los dos servidores de aplicación (Java y Python). El objetivo es que
los tres componentes hablen exactamente el mismo idioma y que el cliente nunca
necesite conocer la topología interna.

## 1. Transporte

| Aspecto | Decisión |
|---|---|
| Transporte | TCP |
| Puerto del cliente | Orquestador en `9000` (configurable con `ORCH_PORT`) |
| Puertos internos | App Java `9100`, App Python `9101` |
| Serialización | JSON UTF-8 |
| Delimitación | Un objeto JSON por línea, terminado en `\n` |
| Tamaño máximo | 65 536 bytes por mensaje |
| Conexión | El cliente abre una conexión por petición; los servidores también aceptan conexiones persistentes |
| Orden | Una petición y una respuesta por mensaje; no se multiplexan peticiones en la misma línea |

El cliente **solo** abre conexiones al orquestador. El orquestador abre una
conexión TCP corta al servidor de aplicación elegido para cada petición, envía
la línea JSON, lee **una** línea de respuesta y cierra la conexión. Los
servidores de aplicación pueden atender varias peticiones secuenciales sobre la
misma conexión, pero el orquestador no reutiliza conexiones entre peticiones.

Convenciones:

- El JSON debe ser un objeto, no un arreglo ni un valor escalar.
- La codificación es UTF-8; se aceptan caracteres como `ó`, `ñ` y `$` sin
  escapes adicionales.
- Los mensajes no llevan prefijo de longitud. El final de línea (`\n`) es el
  delimitador.
- Una línea vacía se ignora.
- Si una línea supera el máximo permitido, el receptor responde con
  `INVALID_REQUEST` y cierra la conexión.
- Los tiempos (`*_ms`) son milisegundos con decimales.

## 2. Envoltura de petición

Toda petición enviada al orquestador tiene esta forma mínima:

```json
{
  "version": "1.0",
  "request_id": "2a2f5c9e-5f6f-4b6e-9d0b-8b0b0d4f2f11",
  "op": "BALANCE"
}
```

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `version` | string | Recomendado | Versión del protocolo. El valor actual es `"1.0"`. |
| `request_id` | string | Recomendado | Identificador de la petición. El cliente usa un UUID. Es obligatorio para `DEPOSIT` y `WITHDRAW`. |
| `op` | string | Sí | Operación: `LOGIN`, `LOGOUT`, `BALANCE`, `DEPOSIT`, `WITHDRAW` o `HEALTH`. No distingue mayúsculas. |
| `token` | string | Según operación | Token devuelto por `LOGIN`. Obligatorio en `BALANCE`, `DEPOSIT`, `WITHDRAW` y recomendado en `LOGOUT`. |
| `account` | string | Según operación | Número de cuenta. En `LOGIN` es obligatorio. En operaciones autenticadas es opcional, pero si se envía debe coincidir con la cuenta de la sesión. |
| `password` | string | Solo `LOGIN` | Contraseña en texto claro dentro del mensaje. Se recomienda no registrar este campo en logs. |
| `amount` | número | `DEPOSIT`/`WITHDRAW` | Monto positivo, máximo dos decimales. Se envía como número JSON, no como texto con separadores de miles. |

El orquestador normaliza la petición antes de reenviarla:

- Genera un `request_id` si el cliente no envió uno.
- Convierte `op` a mayúsculas y la coloca en el mensaje reenviado.
- Agrega `"forwarded_by": "orchestrator"`.
- Conserva todos los demás campos, incluido el token.

Los servidores de aplicación **no confían** en `account` para decidir qué
cuenta modificar: siempre usan la cuenta asociada al token en la tabla
`sessions`. Si el cliente envía una cuenta distinta, responden
`AUTH_MISMATCH`.

## 3. Envoltura de respuesta

Toda respuesta es un objeto JSON con estos campos comunes:

```json
{
  "version": "1.0",
  "request_id": "2a2f5c9e-5f6f-4b6e-9d0b-8b0b0d4f2f11",
  "op": "BALANCE",
  "status": "OK",
  "code": "BALANCE_OK",
  "message": "Saldo consultado",
  "server_id": "app-java-1",
  "processing_ms": 8.42,
  "routed_to": "app-java-1",
  "route_attempts": 1,
  "orchestrator_ms": 9.31,
  "total_ms": 9.31,
  "account": "1001",
  "holder_name": "Ana Torres",
  "balance": 1000.00
}
```

| Campo | Tipo | Descripción |
|---|---|---|
| `version` | string | Versión de protocolo del emisor. |
| `request_id` | string | Eco del identificador recibido; vacío si no se pudo leer. |
| `op` | string | Eco de la operación en mayúsculas. |
| `status` | string | `OK` o `ERROR`. |
| `code` | string | Código estable para programas; ver la tabla de la sección 7. |
| `message` | string | Mensaje legible en español para el usuario. |
| `server_id` | string | Identificador del servidor que ejecutó la operación (`app-java-1` o `app-python-1`). |
| `processing_ms` | número | Tiempo medido dentro del servidor de aplicación. |
| `routed_to` | string | Servidor elegido por el orquestador. Lo agrega el orquestador. |
| `route_attempts` | entero | Número de intentos de enrutamiento. `1` salvo que haya failover. |
| `orchestrator_ms` | número | Tiempo total medido por el orquestador. |
| `total_ms` | número | Alias de `orchestrator_ms`, útil para el cliente. |

Los campos específicos de cada operación se agregan en el mismo nivel del
objeto. El cliente debe ignorar campos que no conozca para mantener
compatibilidad hacia adelante.

### Errores de transporte

Si no hay orquestador escuchando, si la conexión se corta o si vence el
timeout, el cliente recibe una excepción de red, no un JSON. El cliente Java lo
muestra como `ERROR DE RED` y sugiere verificar el orquestador. Si el
orquestador no logra contactar ningún servidor de aplicación, sí devuelve un
JSON con `status: "ERROR"` y `code: "NO_BACKENDS"`.

## 4. Operaciones

### 4.1 `LOGIN`

Autentica una cuenta y crea una sesión compartida en la base de datos.

Petición:

```json
{
  "version": "1.0",
  "request_id": "f0b4a4d0-0b8e-4df8-9f2e-7f4a1e2c7a10",
  "op": "LOGIN",
  "account": "1001",
  "password": "1234"
}
```

Respuesta correcta:

```json
{
  "version": "1.0",
  "request_id": "f0b4a4d0-0b8e-4df8-9f2e-7f4a1e2c7a10",
  "op": "LOGIN",
  "status": "OK",
  "code": "LOGIN_OK",
  "message": "Sesión iniciada correctamente",
  "server_id": "app-java-1",
  "processing_ms": 11.8,
  "routed_to": "app-java-1",
  "route_attempts": 1,
  "orchestrator_ms": 12.7,
  "total_ms": 12.7,
  "account": "1001",
  "holder_name": "Ana Torres",
  "balance": 1000.00,
  "token": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "session_expires_in": 3600
}
```

Detalles:

- La verificación es `SHA-256(salt + password)` comparada con
  `accounts.password_hash`.
- El token es un UUID v4 de 36 caracteres y se guarda en `sessions`.
- La sesión vive en la base de datos compartida, por lo que el siguiente
  `BALANCE` puede ser atendido por el otro servidor sin volver a autenticarse.
- `session_expires_in` son segundos (por defecto 3600).
- Un login nuevo no invalida automáticamente tokens anteriores vigentes de la
  misma cuenta; cada token tiene su propia expiración.

Errores habituales: `INVALID_REQUEST` (faltan datos), `AUTH_FAILED` (cuenta o
contraseña incorrectas), `DB_UNAVAILABLE`.

### 4.2 `LOGOUT`

Elimina la sesión. Es idempotente: si el token no existe, igualmente responde
`LOGOUT_OK`.

```json
{
  "version": "1.0",
  "request_id": "3d1f4a6b-30f0-4f8b-9c1d-32b4a5e6f708",
  "op": "LOGOUT",
  "token": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e"
}
```

```json
{
  "version": "1.0",
  "request_id": "3d1f4a6b-30f0-4f8b-9c1d-32b4a5e6f708",
  "op": "LOGOUT",
  "status": "OK",
  "code": "LOGOUT_OK",
  "message": "Sesión cerrada",
  "server_id": "app-python-1",
  "routed_to": "app-python-1",
  "route_attempts": 1
}
```

Después de un `LOGOUT` correcto, cualquier `BALANCE`, `DEPOSIT` o `WITHDRAW` con
ese token responde `AUTH_REQUIRED`.

### 4.3 `BALANCE`

Consulta el saldo de la cuenta de la sesión. El campo `account` es opcional; si
se envía, se valida contra el token.

```json
{
  "version": "1.0",
  "request_id": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "op": "BALANCE",
  "token": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "account": "1001"
}
```

```json
{
  "version": "1.0",
  "request_id": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "op": "BALANCE",
  "status": "OK",
  "code": "BALANCE_OK",
  "message": "Saldo consultado",
  "account": "1001",
  "holder_name": "Ana Torres",
  "balance": 1000.00,
  "server_id": "app-python-1",
  "routed_to": "app-python-1",
  "route_attempts": 1
}
```

Errores: `AUTH_REQUIRED`, `AUTH_MISMATCH`, `ACCOUNT_NOT_FOUND`,
`DB_UNAVAILABLE`.

### 4.4 `DEPOSIT`

Suma un monto al saldo de la cuenta de la sesión.

```json
{
  "version": "1.0",
  "request_id": "b8e4f6a2-4d0b-4d7a-a1b2-9c3d4e5f6a7b",
  "op": "DEPOSIT",
  "token": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "account": "1001",
  "amount": 250.50
}
```

```json
{
  "version": "1.0",
  "request_id": "b8e4f6a2-4d0b-4d7a-a1b2-9c3d4e5f6a7b",
  "op": "DEPOSIT",
  "status": "OK",
  "code": "DEPOSIT_OK",
  "message": "Consignación exitosa",
  "account": "1001",
  "amount": 250.50,
  "balance": 1250.50,
  "server_id": "app-java-1",
  "routed_to": "app-java-1",
  "route_attempts": 1
}
```

Reglas:

- `amount` debe ser un número finito, mayor que cero, con máximo dos
  decimales y dentro de `DECIMAL(15,2)` (`9999999999999.99` como máximo).
- `request_id` es obligatorio, máximo 64 caracteres.
- El saldo nunca puede quedar negativo; una consignación siempre lo aumenta.
- Si se reintenta el mismo `request_id` con la misma cuenta, tipo y monto, el
  servidor devuelve el resultado anterior con `"duplicate": true` y no suma dos
  veces.

Respuesta idempotente:

```json
{
  "version": "1.0",
  "request_id": "b8e4f6a2-4d0b-4d7a-a1b2-9c3d4e5f6a7b",
  "op": "DEPOSIT",
  "status": "OK",
  "code": "DEPOSIT_OK",
  "message": "Operación ya registrada previamente (idempotencia)",
  "account": "1001",
  "amount": 250.50,
  "balance": 1250.50,
  "duplicate": true,
  "server_id": "app-python-1",
  "routed_to": "app-python-1"
}
```

Si el mismo `request_id` se usa con otra cuenta, otro tipo de operación o otro
monto, la respuesta es `REQUEST_ID_CONFLICT` y no se modifica ningún saldo.

### 4.5 `WITHDRAW`

Resta un monto del saldo. Si no hay fondos suficientes, no se modifica el saldo.

```json
{
  "version": "1.0",
  "request_id": "4a7c2e10-9b1d-4c3e-8f5a-1d2b3c4e5f60",
  "op": "WITHDRAW",
  "token": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "account": "1001",
  "amount": 100.00
}
```

```json
{
  "version": "1.0",
  "request_id": "4a7c2e10-9b1d-4c3e-8f5a-1d2b3c4e5f60",
  "op": "WITHDRAW",
  "status": "OK",
  "code": "WITHDRAW_OK",
  "message": "Retiro exitoso",
  "account": "1001",
  "amount": 100.00,
  "balance": 900.00,
  "server_id": "app-java-1",
  "routed_to": "app-java-1"
}
```

Rechazo por fondos insuficientes:

```json
{
  "version": "1.0",
  "request_id": "4a7c2e10-9b1d-4c3e-8f5a-1d2b3c4e5f60",
  "op": "WITHDRAW",
  "status": "ERROR",
  "code": "INSUFFICIENT_FUNDS",
  "message": "Fondos insuficientes",
  "account": "1001",
  "balance": 50.00,
  "server_id": "app-python-1",
  "routed_to": "app-python-1"
}
```

En un rechazo por fondos, `balance` es el saldo que tenía la cuenta antes del
intento. Es un rechazo de negocio: el orquestador **no** reintenta la operación
en el otro servidor.

### 4.6 `HEALTH`

Operación interna usada por el orquestador. No está pensada para el cliente
final, aunque cualquier participante podría consultarla.

```json
{
  "version": "1.0",
  "request_id": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "op": "HEALTH"
}
```

```json
{
  "version": "1.0",
  "request_id": "d7c0e6b3-8c1f-4a07-9b62-86f1e7d4a55e",
  "op": "HEALTH",
  "status": "OK",
  "code": "HEALTH_OK",
  "message": "Servidor Java disponible",
  "server_id": "app-java-1",
  "engine": "java",
  "db": "OK"
}
```

El orquestador considera sano un backend solo si `status == "OK"` y
`db == "OK"`. El campo `engine` permite distinguir la implementación. El
health check no debe usarse como operación de negocio.

## 5. Idempotencia y reintentos

La idempotencia es la propiedad que evita mover dinero dos veces cuando una
petición se repite por un timeout, una caída o un reintento del orquestador.

Mecanismo:

1. El cliente genera un `request_id` único (UUID) por operación monetaria.
2. El orquestador conserva ese identificador al reintentar en otro nodo.
3. El servidor de aplicación busca el `request_id` en `movements` antes de
   tocar el saldo.
4. `movements.request_id` tiene una restricción `UNIQUE`.
5. Si dos servidores intentan insertar el mismo `request_id` a la vez, InnoDB
   permite que solo uno haga `COMMIT`; el otro detecta la violación de
   unicidad y devuelve el movimiento ya registrado.

Casos:

| Situación | Resultado |
|---|---|
| El cliente repite el mismo `request_id`, cuenta, tipo y monto | `OK` con `duplicate: true`; el saldo no cambia. |
| El cliente reutiliza el `request_id` con otro monto, cuenta u operación | `REQUEST_ID_CONFLICT`; el saldo no cambia. |
| El nodo A hace `COMMIT` pero la respuesta se pierde | El orquestador reintenta en B; B encuentra el movimiento y devuelve el mismo resultado. |
| El nodo A cae antes del `COMMIT` | El orquestador reintenta en B; B ejecuta la operación una sola vez. |
| Dos nodos procesan el mismo `request_id` en paralelo | La restricción `UNIQUE` y el bloqueo de fila serializan; solo uno mueve el dinero. |

El orquestador solo reintenta fallos de transporte (conexión rechazada,
timeout, respuesta inválida, cierre inesperado). No reintenta respuestas de
negocio como `INSUFFICIENT_FUNDS`, `AUTH_REQUIRED` o `REQUEST_ID_CONFLICT`,
porque son respuestas válidas del servidor.

## 6. Sesiones

- El token se crea en `LOGIN` y se almacena en la tabla `sessions`.
- La tabla es compartida por ambos servidores de aplicación.
- La validación es `token = ? AND expires_at > NOW()`.
- El token expira a los 60 minutos por defecto (`SESSION_MINUTES`).
- `LOGOUT` elimina la fila.
- La cuenta se obtiene del token, no del campo `account` del cliente.
- El token no se renueva automáticamente al usarlo; al vencer, el cliente debe
  volver a hacer `LOGIN`.

## 7. Códigos

### Éxito

| Código | Operación | Significado |
|---|---|---|
| `LOGIN_OK` | LOGIN | Sesión creada. |
| `LOGOUT_OK` | LOGOUT | Sesión cerrada (o ya inexistente). |
| `BALANCE_OK` | BALANCE | Saldo consultado. |
| `DEPOSIT_OK` | DEPOSIT | Consignación aplicada o ya registrada. |
| `WITHDRAW_OK` | WITHDRAW | Retiro aplicado o ya registrado. |
| `HEALTH_OK` | HEALTH | Servidor y base de datos disponibles. |

### Error

| Código | HTTP/negocio | Significado | ¿Reintentar? |
|---|---|---|---|
| `INVALID_REQUEST` | Solicitud | JSON válido pero faltan campos, mensaje demasiado grande u operación desconocida. | No, corregir la petición. |
| `BAD_JSON` | Solicitud | El orquestador no pudo interpretar el JSON. | No. |
| `INVALID_AMOUNT` | Validación | Monto nulo, cero, negativo, no numérico o con más de dos decimales. | No. |
| `AUTH_FAILED` | Autenticación | Cuenta o contraseña incorrectas. | No. |
| `AUTH_REQUIRED` | Autenticación | Token ausente, inválido o expirado. | Hacer `LOGIN`. |
| `AUTH_MISMATCH` | Autorización | La cuenta enviada no corresponde al token. | No. |
| `ACCOUNT_NOT_FOUND` | Negocio | La cuenta de la sesión ya no existe. | No. |
| `INSUFFICIENT_FUNDS` | Negocio | El retiro supera el saldo disponible. | No. |
| `REQUEST_ID_CONFLICT` | Idempotencia | El `request_id` ya se usó con datos distintos. | No, usar un identificador nuevo. |
| `DB_UNAVAILABLE` | Infraestructura | El servidor no pudo hablar con la base de datos. | Sí, con otro nodo o más tarde. |
| `INTERNAL_ERROR` | Infraestructura | Error inesperado del servidor. | Sí, con otro nodo. |
| `NO_BACKENDS` | Infraestructura | Ningún servidor de aplicación respondió. | Sí, más tarde. |
| `ORCHESTRATOR_ERROR` | Infraestructura | Error interno del orquestador. | Sí, más tarde. |

`status` es `OK` solo cuando el código termina en `_OK`. Cualquier código de la
tabla de error viene con `status: "ERROR"`.

## 8. Ejemplo de conversación completa

```text
CLIENTE -> ORQUESTADOR
{"version":"1.0","request_id":"a1","op":"LOGIN","account":"1001","password":"1234"}

ORQUESTADOR -> APP JAVA
{"version":"1.0","request_id":"a1","op":"LOGIN","account":"1001","password":"1234","forwarded_by":"orchestrator"}

APP JAVA -> ORQUESTADOR
{"version":"1.0","request_id":"a1","op":"LOGIN","status":"OK","code":"LOGIN_OK","message":"Sesión iniciada correctamente","account":"1001","holder_name":"Ana Torres","balance":1000.00,"token":"t1","session_expires_in":3600,"server_id":"app-java-1","processing_ms":8.1}

ORQUESTADOR -> CLIENTE
{"version":"1.0","request_id":"a1","op":"LOGIN","status":"OK","code":"LOGIN_OK","message":"Sesión iniciada correctamente","account":"1001","holder_name":"Ana Torres","balance":1000.00,"token":"t1","session_expires_in":3600,"server_id":"app-java-1","processing_ms":8.1,"routed_to":"app-java-1","route_attempts":1,"orchestrator_ms":9.0,"total_ms":9.0}

CLIENTE -> ORQUESTADOR
{"version":"1.0","request_id":"a2","op":"WITHDRAW","token":"t1","account":"1001","amount":100.00}

ORQUESTADOR -> APP PYTHON
{"version":"1.0","request_id":"a2","op":"WITHDRAW","token":"t1","account":"1001","amount":100.00,"forwarded_by":"orchestrator"}

APP PYTHON -> ORQUESTADOR
{"version":"1.0","request_id":"a2","op":"WITHDRAW","status":"OK","code":"WITHDRAW_OK","message":"Retiro exitoso","account":"1001","amount":100.0,"balance":900.0,"server_id":"app-python-1","processing_ms":7.4}

ORQUESTADOR -> CLIENTE
{"version":"1.0","request_id":"a2","op":"WITHDRAW","status":"OK","code":"WITHDRAW_OK","message":"Retiro exitoso","account":"1001","amount":100.0,"balance":900.0,"server_id":"app-python-1","processing_ms":7.4,"routed_to":"app-python-1","route_attempts":1,"orchestrator_ms":8.1,"total_ms":8.1}
```

En este ejemplo el login fue atendido por Java y el retiro por Python. El token
funcionó en ambos porque la sesión vive en la base de datos compartida.

## 9. Reglas para implementar un cliente

1. Generar un `request_id` nuevo por cada operación monetaria; no reutilizarlo
   al reintentar la misma operación.
2. Abrir conexión al orquestador, escribir una línea JSON terminada en `\n` y
   leer exactamente una línea.
3. Interpretar `status` y `code`, no solo `message`.
4. Tratar `NO_BACKENDS`, `DB_UNAVAILABLE` y errores de red como transitorios.
5. Si se reintenta una operación monetaria, reutilizar **el mismo**
   `request_id` para que el servidor no duplique el movimiento.
6. No enviar montos con coma decimal (`10,50`); usar `10.50`.
7. No asumir que la misma petición siempre la atiende el mismo servidor.

## 10. Limitaciones conocidas

- No hay TLS: el tráfico viaja sin cifrar. En AWS se mitiga parcialmente con
  security groups y una red privada, pero un entorno real debe usar TLS.
- La contraseña viaja en el JSON de `LOGIN`; no se debe registrar el cuerpo de
  esa petición.
- El protocolo no tiene negociación de versión ni compresión.
- No hay límite de tasa por cliente dentro del orquestador.
- El panel de métricas no tiene autenticación; debe restringirse por security
  group o túnel SSH.
