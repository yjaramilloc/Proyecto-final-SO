# Informe técnico

## Sistema bancario distribuido con servidores heterogéneos y balanceo de carga

**Proyecto final de Sistemas Operativos**

| Elemento | Detalle |
|---|---|
| Arquitectura | Cliente/servidor distribuido de tres capas |
| Cliente | Java 17+ (consola) |
| Punto de entrada | Orquestador Python 3.10+ |
| Servidores de aplicación | Uno en Java y uno en Python |
| Base de datos | MySQL 8.x / MariaDB 10.6+ con InnoDB |
| Comunicación | JSON delimitado por línea sobre TCP |
| Estrategia de balanceo | Menor número de conexiones activas con desempate round-robin |
| Fecha de validación local | 1 de diciembre de 2026 |

---

## 1. Resumen ejecutivo

El proyecto implementa un sistema bancario distribuido en el que un cliente de
consola escrito en Java puede autenticarse, consultar saldo, consignar y retirar
dinero. El cliente **solo conoce la dirección del orquestador**; nunca ve los
servidores de aplicación ni la base de datos.

El orquestador, escrito en Python, recibe cada petición, elige un servidor de
aplicación sano, reenvía la petición, recibe la respuesta y la devuelve al
cliente. Hay dos servidores de aplicación heterogéneos: uno implementado en Java
y otro en Python. Ambos ejecutan la misma lógica de negocio y comparten una base
de datos MySQL/MariaDB centralizada.

Las decisiones de dinero se protegen con transacciones InnoDB,
`SELECT ... FOR UPDATE`, restricciones de base de datos y una clave de
idempotencia por operación. El sistema tolera la caída de un servidor de
aplicación: el orquestador lo detecta, lo marca como no disponible y envía las
siguientes peticiones al nodo sano. En la validación local, 30 de 30 peticiones
fueron atendidas correctamente por el nodo restante tras detener el servidor
Java.

Las pruebas locales obtuvieron 20/20 verificaciones funcionales, 60/60 consultas
de saldo concurrentes repartidas 30/30 entre los dos servidores, y 120 retiros
concurrentes sobre un saldo de 1000.00 con resultado exacto de 100 exitosos,
20 rechazos por fondos insuficientes y saldo final 0.00. El sistema no perdió
dinero ni permitió saldos negativos.

---

## 2. Objetivos y alcance

### 2.1 Objetivo general

Construir un sistema bancario distribuido que demuestre, en un caso realista,
los conceptos de comunicación entre procesos, concurrencia, transacciones,
tolerancia a fallos y balanceo de carga vistos en Sistemas Operativos.

### 2.2 Objetivos específicos

1. Separar al cliente de la lógica de negocio y de la base de datos.
2. Tener un único punto de entrada: el orquestador.
3. Implementar dos servidores de aplicación heterogéneos con el mismo protocolo.
4. Garantizar operaciones monetarias atómicas, consistentes y durables.
5. Soportar peticiones concurrentes sobre la misma cuenta sin perder dinero.
6. Balancear la carga y tolerar la caída de un servidor de aplicación.
7. Proveer evidencias de funcionamiento mediante pruebas y un panel de métricas.
8. Documentar el despliegue en AWS con segmentación por security groups.

### 2.3 Alcance

Incluido:

- Autenticación con usuario y contraseña.
- Consulta de saldo.
- Consignación y retiro.
- Rechazo de retiros sin fondos.
- Idempotencia de operaciones monetarias.
- Sesiones compartidas entre los dos servidores de aplicación.
- Balanceo de carga y failover.
- Pruebas funcionales, de carga, de concurrencia y de failover.
- Despliegue local y guía de despliegue en AWS.

Fuera de alcance:

- Transferencias entre cuentas.
- Historial de movimientos en el cliente.
- Aplicación web o móvil.
- TLS, OAuth, MFA.
- Alta disponibilidad de la base de datos.
- Contenedores, Kubernetes o infraestructura como código completa.

---

## 3. Arquitectura

### 3.1 Vista general

```mermaid
flowchart TB
    subgraph Cliente
        C[Cliente Java<br/>consola]
    end

    subgraph Entrada
        O[Orquestador Python<br/>TCP :9000<br/>balanceo + failover + métricas]
    end

    subgraph Aplicación
        J[Servidor Java<br/>AppServer :9100]
        P[Servidor Python<br/>app_server.py :9101]
    end

    subgraph Datos
        DB[(MySQL / MariaDB<br/>InnoDB<br/>bank_db)]
    end

    M[Panel HTTP :8080<br/>métricas y decisiones]

    C -->|JSON/TCP| O
    O -->|JSON/TCP| J
    O -->|JSON/TCP| P
    J -->|JDBC| DB
    P -->|PyMySQL| DB
    O -.->|HTTP| M
```

El cliente solo puede iniciar conexiones al orquestador. El orquestador conoce
a los dos servidores de aplicación. Los servidores de aplicación son los únicos
que conocen la base de datos. El panel de métricas vive dentro del proceso del
orquestador.

### 3.2 Componentes

| Componente | Tecnología | Responsabilidad | Puertos |
|---|---|---|---|
| Cliente | Java 17+ | Menú, autenticación, consulta, consignación y retiro. | Ninguno de escucha |
| Orquestador | Python 3.10+ | Punto único de entrada, selección de backend, health checks, failover, métricas. | 9000, 8080 |
| App Java | Java 17+ | Lógica de negocio y acceso JDBC a la base de datos. | 9100 |
| App Python | Python 3.10+ | La misma lógica y el mismo protocolo, con PyMySQL. | 9101 |
| Base de datos | MySQL 8.x / MariaDB 10.6+ | Cuentas, sesiones y movimientos; transacciones y bloqueos. | 3306 (3307 local) |

### 3.3 Flujo de una petición

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente Java
    participant O as Orquestador
    participant B as Backend elegido
    participant D as MySQL/MariaDB

    C->>O: Petición JSON + \n (TCP 9000)
    O->>O: Normaliza request_id y op
    O->>O: Elige backend sano (least_connections)
    O->>B: Reenvía JSON + \n
    B->>D: Valida sesión y ejecuta operación
    D-->>B: Resultado / COMMIT
    B-->>O: Respuesta JSON + \n
    O->>O: Agrega routed_to y métricas
    O-->>C: Respuesta JSON + \n
```

El cliente abre una conexión TCP por petición. El orquestador también abre una
conexión corta al backend por petición. Esto simplifica el manejo de errores y
evita que una conexión ociosa quede asociada a un nodo caído. El costo es una
conexión TCP adicional por operación, aceptable para el volumen del proyecto.

### 3.4 Topología local y topología AWS

En local, los cinco procesos pueden correr en la misma máquina:

```text
127.0.0.1:9000  orquestador
127.0.0.1:9100  app-java
127.0.0.1:9101  app-python
127.0.0.1:8080  panel de métricas
127.0.0.1:3307  MySQL/MariaDB local
```

En AWS se separan en cuatro instancias: orquestador, app Java, app Python y base
de datos. Los security groups permiten únicamente el tráfico entre capas. La
guía está en [`despliegue-aws.md`](despliegue-aws.md).

La separación permite demostrar que:

- El cliente no tiene ruta directa a los servidores de aplicación ni a la base.
- El orquestador no tiene credenciales de base de datos.
- Los servidores de aplicación no escuchan en Internet.
- La base de datos solo acepta conexiones de los servidores de aplicación.

---

## 4. Modelo de datos

### 4.1 Diagrama entidad-relación

```mermaid
erDiagram
    ACCOUNTS ||--o{ SESSIONS : "tiene"
    ACCOUNTS ||--o{ MOVEMENTS : "registra"

    ACCOUNTS {
        varchar(20) account_number PK
        varchar(100) holder_name
        char(32) password_salt
        char(64) password_hash
        decimal(15,2) balance
        timestamp created_at
        timestamp updated_at
    }

    SESSIONS {
        char(36) token PK
        varchar(20) account_number FK
        timestamp created_at
        datetime expires_at
    }

    MOVEMENTS {
        bigint id PK
        varchar(64) request_id UK
        varchar(20) account_number FK
        enum type
        decimal(15,2) amount
        decimal(15,2) balance_before
        decimal(15,2) balance_after
        varchar(40) server_id
        timestamp(3) created_at
    }
```

### 4.2 Tabla `accounts`

| Columna | Tipo | Restricción | Propósito |
|---|---|---|---|
| `account_number` | `VARCHAR(20)` | PK | Número de cuenta. |
| `holder_name` | `VARCHAR(100)` | NOT NULL | Titular. |
| `password_salt` | `CHAR(32)` | NOT NULL | Sal aleatoria por cuenta. |
| `password_hash` | `CHAR(64)` | NOT NULL | SHA-256(salt + contraseña) en hexadecimal. |
| `balance` | `DECIMAL(15,2)` | NOT NULL, `CHECK (balance >= 0)` | Saldo exacto en centavos. |
| `created_at` | `TIMESTAMP` | DEFAULT NOW | Auditoría. |
| `updated_at` | `TIMESTAMP` | ON UPDATE NOW | Auditoría. |

Se usa `DECIMAL(15,2)` y no `FLOAT` para evitar errores de redondeo en dinero.
El `CHECK` es una última línea de defensa: aunque la lógica de aplicación
fallara, la base rechaza un saldo negativo.

### 4.3 Tabla `sessions`

| Columna | Tipo | Restricción | Propósito |
|---|---|---|---|
| `token` | `CHAR(36)` | PK | UUID de sesión. |
| `account_number` | `VARCHAR(20)` | FK a `accounts` | Dueño de la sesión. |
| `created_at` | `TIMESTAMP` | DEFAULT NOW | Inicio. |
| `expires_at` | `DATETIME` | NOT NULL | Vencimiento absoluto. |

Índices: `idx_sessions_account` y `idx_sessions_expires`. La tabla es el punto
clave de la sesión compartida: como ambos servidores leen la misma tabla, un
token creado en Java funciona en Python y viceversa.

### 4.4 Tabla `movements`

| Columna | Tipo | Restricción | Propósito |
|---|---|---|---|
| `id` | `BIGINT` | PK autoincremental | Identificador interno. |
| `request_id` | `VARCHAR(64)` | UNIQUE | Idempotencia. |
| `account_number` | `VARCHAR(20)` | FK a `accounts` | Cuenta afectada. |
| `type` | `ENUM('DEPOSIT','WITHDRAW')` | NOT NULL | Tipo de movimiento. |
| `amount` | `DECIMAL(15,2)` | NOT NULL | Monto aplicado. |
| `balance_before` | `DECIMAL(15,2)` | NOT NULL | Saldo antes. |
| `balance_after` | `DECIMAL(15,2)` | NOT NULL | Saldo después. |
| `server_id` | `VARCHAR(40)` | NOT NULL | Nodo que aplicó el cambio. |
| `created_at` | `TIMESTAMP(3)` | DEFAULT NOW(3) | Milisegundos para auditoría. |

La restricción `UNIQUE (request_id)` es la pieza central de la idempotencia.
También hay índices por cuenta y por fecha para consultas de auditoría.

### 4.5 Por qué este diseño cumple ACID

- **Atomicidad:** el saldo, el movimiento y el `COMMIT` ocurren en una sola
  transacción. Si algo falla, `ROLLBACK` deja la cuenta como estaba.
- **Consistencia:** `balance >= 0`, claves foráneas y validaciones de monto
  impiden estados inválidos.
- **Isolation:** `SELECT ... FOR UPDATE` bloquea la fila de la cuenta durante la
  transacción. Dos servidores no pueden leer el mismo saldo y escribir encima
  del otro.
- **Durabilidad:** una vez confirmado el `COMMIT`, InnoDB persiste el cambio en
  su log de redo y en las páginas de datos. El movimiento queda registrado.

No se usa `SERIALIZABLE` global porque reduciría el paralelismo sin necesidad:
el bloqueo de fila sobre la cuenta es suficiente para las operaciones actuales.
InnoDB trabaja con su nivel de aislamiento por defecto (`REPEATABLE READ`).

### 4.6 Operación monetaria paso a paso

```mermaid
sequenceDiagram
    autonumber
    participant B as Backend
    participant D as Base de datos

    B->>D: Inicia transacción (autocommit = false)
    B->>D: SELECT ... FROM movements WHERE request_id = ?
    alt request_id ya existe
        D-->>B: Movimiento previo
        B->>D: COMMIT
        B-->>B: Responde duplicate=true
    else request_id nuevo
        B->>D: SELECT balance FROM accounts WHERE account = ? FOR UPDATE
        D-->>B: Fila bloqueada y saldo actual
        B->>B: Calcula saldo después
        alt retiro y saldo insuficiente
            B->>D: ROLLBACK
            B-->>B: INSUFFICIENT_FUNDS
        else operación válida
            B->>D: UPDATE accounts SET balance = ?
            B->>D: INSERT INTO movements (...)
            B->>D: COMMIT
            B-->>B: OK con saldo nuevo
        end
    end
```

El orden importa: se bloquea la cuenta **después** de comprobar la idempotencia
y **antes** de calcular el nuevo saldo. Así el cálculo siempre parte del saldo
más reciente y ninguna otra transacción puede modificarlo hasta el `COMMIT`.

### 4.7 Reintentos y deadlocks

InnoDB puede abortar una transacción por deadlock (`1213`) o por vencimiento del
tiempo de espera de bloqueo (`1205`). Ambos servidores implementan hasta tres
intentos con una espera creciente de 30 y 60 ms. Un deadlock no es un error de
negocio: es una decisión del motor para romper un ciclo de bloqueos, y la
transacción puede repetirse de forma segura porque la idempotencia y el bloqueo
se vuelven a evaluar en cada intento.

---

## 5. Protocolo y comunicación

La especificación completa está en [`protocolo.md`](protocolo.md). Los puntos
que más impactan la arquitectura son:

1. **Mensajes autodelimitados por línea.** Cada mensaje es un objeto JSON
   terminado en `\n`, con UTF-8 y un máximo de 65 536 bytes.
2. **Envoltura uniforme.** Toda petición lleva `version`, `request_id` y `op`;
   toda respuesta lleva `status`, `code`, `message`, `server_id` y métricas.
3. **El orquestador es transparente.** Agrega `forwarded_by`, `routed_to` y
   `route_attempts`, pero no altera la semántica de la operación.
4. **La sesión va en la base.** El token no está atado a un proceso, así que
   puede validarse en cualquiera de los dos servidores.
5. **La idempotencia viaja con la petición.** El `request_id` se conserva en
   los reintentos por fallo de red.

El cliente Java usa un parser JSON propio (`common-java/Json.java`) para no
depender de bibliotecas externas. El servidor Java usa el mismo parser. Python
usa la biblioteca estándar `json`. Esto mantiene el proyecto compilable con
`javac` y sin Maven/Gradle.

---

## 6. Balanceo de carga

### 6.1 Estrategia principal: `least_connections`

El orquestador mantiene, por cada backend, un contador de peticiones en vuelo
(`active`). Al elegir:

1. Filtra los backends sanos que no se hayan intentado en esta petición.
2. Calcula el mínimo de conexiones activas.
3. Construye la lista de candidatos cuyo `active` está dentro del mínimo más
   `tie_slack`.
4. Elige entre los candidatos con un índice round-robin.
5. Incrementa `active` antes de reenviar.
6. Decrementa `active` al recibir la respuesta o al detectar el fallo.

Con `tie_slack = 1`:

```text
si activo_java = 4 y activo_python = 5  -> ambos son candidatos (diferencia 1)
si activo_java = 3 y activo_python = 5  -> gana Java (diferencia 2)
```

La histéresis evita dos comportamientos indeseables:

- Que un nodo ligeramente más rápido monopolice todo el tráfico.
- Que el sistema oscile violentamente entre nodos por una diferencia de una
  sola conexión.

En una ráfaga de 60 peticiones concurrentes, los dos nodos terminan con 30
cada uno. Sin `tie_slack`, un nodo que respondiera unos milisegundos antes podría
recibir muchas más peticiones.

### 6.2 Estrategia alternativa: `round_robin`

Se selecciona `ORCH_STRATEGY=round_robin`. El orquestador recorre la lista de
backends sanos en orden circular. Es útil para demostrar el reparto uniforme,
pero no considera la carga real. La estrategia por defecto es
`least_connections` porque se adapta mejor a peticiones con duración variable.

### 6.3 Health checks

Cada `ORCH_HEALTH_INTERVAL` segundos (3 s en local, 5 s por defecto) el
orquestador envía un `HEALTH` a cada backend con un timeout de 2 s. Un backend
se considera sano solo si responde `status: "OK"` y `db: "OK"`. Si la base de
datos no responde, el backend se marca como caído aunque el proceso siga vivo:
no tendría sentido enviarle tráfico de negocio.

El health check inicial se ejecuta antes de abrir el puerto del orquestador.
Después corre en un hilo propio y no bloquea las peticiones de los clientes.

### 6.4 Failover

Ante una excepción de transporte (conexión rechazada, timeout, respuesta
inválida), el orquestador:

1. Marca el backend como no disponible.
2. Lo excluye del resto de la petición.
3. Elige el siguiente backend sano.
4. Reenvía **la misma petición**, conservando el `request_id`.

El máximo de intentos es la cantidad de backends configurados. Si todos fallan,
devuelve `NO_BACKENDS`. Cuando el nodo vuelve, el siguiente health check lo
marca disponible y vuelve a recibir tráfico.

No se reintentan respuestas de negocio (`INSUFFICIENT_FUNDS`,
`AUTH_REQUIRED`, `REQUEST_ID_CONFLICT`, etc.) porque el servidor sí respondió y
la operación no debe repetirse.

### 6.5 Panel de métricas

El orquestador expone:

| Ruta | Formato | Uso |
|---|---|---|
| `/` | HTML | Panel para la sustentación, actualizado cada 2 s. |
| `/dashboard` | HTML | Igual que `/`. |
| `/metrics` | JSON | Totales, estado de backends y últimas decisiones. |
| `/health` | JSON | `{"status":"ok"}` para monitoreo. |

El panel muestra peticiones totales, éxitos, errores, conexiones activas,
uptime, estado de cada backend, peticiones atendidas, latencia y las últimas 30
decisiones de enrutamiento. Es la evidencia visual del balanceo y del failover.

---

## 7. Concurrencia y sistema operativo

### 7.1 Modelo del cliente

El cliente Java es de un solo hilo: menú, lectura de teclado y envío secuencial.
El generador de carga (`LoadTest`) es distinto: crea un pool de `N` hilos, los
sincroniza con `CountDownLatch` y lanza las peticiones al mismo tiempo para
provocar contención real.

### 7.2 Modelo del orquestador

El orquestador usa `socketserver.ThreadingMixIn`: cada conexión de cliente se
atiende en un hilo. El estado de los backends (`active`, `healthy`, `total`,
`errors`) está protegido por un `threading.Lock`. La selección y la liberación
del contador son operaciones atómicas respecto a los demás hilos.

No hay un único hilo despachador que haga cuello de botella: cada petición abre
su conexión al backend en su propio hilo. El límite práctico lo pone el sistema
operativo, la cantidad de hilos y la base de datos.

### 7.3 Modelo del servidor Java

- Un hilo aceptador ejecuta `accept()`.
- Un `ExecutorService` fijo de `THREADS` hilos atiende las conexiones.
- Un pool JDBC de `POOL_SIZE` conexiones limita la presión sobre MySQL.
- Cada operación pide una conexión al pool y la devuelve en `finally`.
- Si el pool está agotado, la petición espera hasta `DB_CONNECT_TIMEOUT_MS`.

El tamaño del pool JDBC es menor que el de hilos a propósito: es preferible
tener hilos esperando una conexión a abrir cientos de conexiones contra MySQL.

### 7.4 Modelo del servidor Python

- `ThreadingMixIn` crea un hilo por conexión.
- Un `DbPool` de `POOL_SIZE` conexiones PyMySQL se comparte entre los hilos.
- Cada conexión se usa por un solo hilo a la vez.
- Al devolverla se hace `rollback` y se restaura `autocommit` para no dejar
  transacciones abiertas.

### 7.5 Concurrencia en la base de datos

La contención real ocurre en la fila de la cuenta. Dos transacciones que
intentan modificar la cuenta 1001 se serializan:

```text
T1: SELECT ... FOR UPDATE  -> obtiene el bloqueo
T2: SELECT ... FOR UPDATE  -> espera
T1: UPDATE + INSERT + COMMIT
T2: despierta, lee el saldo ya actualizado y continúa
```

Sin el `FOR UPDATE`, ambas podrían leer 1000.00, restar 10 y escribir 990.00,
perdiendo un retiro. Con el bloqueo, una ve 990.00 y escribe 980.00. La prueba de
120 retiros confirma que el resultado final es exactamente 0.00 y que no hay
saldos negativos.

La tabla `movements` no necesita un bloqueo adicional para la idempotencia: su
índice `UNIQUE` y la transacción son suficientes. Si dos nodos intentan insertar
el mismo `request_id`, uno recibe el error de duplicado y devuelve el movimiento
ganador.

### 7.6 Relación con conceptos de Sistemas Operativos

| Concepto | Dónde aparece |
|---|---|
| Procesos | Cliente, orquestador, dos servidores y motor de base de datos son procesos separados. |
| Hilos | Orquestador y servidores atienden conexiones concurrentes con hilos. |
| Sincronización | `Lock` en el orquestador; transacciones y bloqueos de fila en MySQL. |
| Comunicación entre procesos | Sockets TCP y protocolo JSON. |
| Planificación | El planificador del SO reparte CPU entre hilos de clientes, servidores y motor. |
| Concurrencia | Múltiples clientes y peticiones simultáneas sobre la misma cuenta. |
| Exclusión mutua | `SELECT ... FOR UPDATE` sobre la fila de la cuenta. |
| Tolerancia a fallos | Health checks, failover y reintentos idempotentes. |
| Seguridad | Autenticación, sesiones, hashes y security groups. |

---

## 8. Tolerancia a fallos

| Escenario | Comportamiento | Resultado para el cliente |
|---|---|---|
| Se cae un servidor de aplicación | El health check lo marca caído; las peticiones van al otro. | Sin errores; puede aumentar la latencia del primer intento. |
| Un servidor de aplicación deja de responder sin cerrar el socket | El orquestador vence el `read_timeout` y pasa al otro nodo. | La petición tarda hasta el timeout, pero se completa si el otro nodo está sano. |
| La respuesta se pierde después del `COMMIT` | El reintento encuentra el `request_id` en `movements`. | Recibe el mismo resultado con `duplicate: true`. |
| Se cae la base de datos | Ambos health checks fallan; las peticiones reciben `NO_BACKENDS` o `DB_UNAVAILABLE`. | Error controlado, sin corrupción de saldos. |
| Se cae el orquestador | El cliente no tiene punto de entrada. | Error de red; es un punto único de fallo. |
| Un cliente reintenta un retiro ya aplicado | El `request_id` evita el doble débito. | Respuesta idempotente. |

### 8.1 Prueba de failover

Se detuvo el proceso `app-java` y se lanzaron 30 consultas de saldo:

```text
Peticiones: 30 | OK: 30 | Errores: 0
Distribución: app-python-1 30 (100.0%)
```

Después se reinició `app-java` y se repitieron las 30 consultas:

```text
Peticiones: 30 | OK: 30 | Errores: 0
Distribución: app-java-1 15 (50.0%), app-python-1 15 (50.0%)
```

El failover no perdió ninguna petición y el retorno del nodo fue automático. En
la primera tanda se observó una latencia alta en algunos intentos por la
transición de salud del nodo; una vez estabilizado, el reparto volvió a 50/50.

### 8.2 Punto único de fallo

El orquestador es un punto único de entrada. Para el alcance académico es
aceptable y simplifica la demostración, pero un sistema real necesitaría al
menos dos orquestadores detrás de un balanceador L4, o un DNS con health checks.
La base de datos también es un punto único: no se implementó replicación ni
conmutación por error del motor.

---

## 9. Seguridad

### 9.1 Controles implementados

- Contraseñas almacenadas como `SHA-256(salt + contraseña)`, con sal única por
  cuenta. Nunca se guarda la contraseña en claro.
- Comparación en tiempo constante (`MessageDigest.isEqual` en Java,
  `hmac.compare_digest` en Python) para reducir ataques de temporización.
- Tokens de sesión UUID v4 de 36 caracteres con vencimiento.
- Validación de que la cuenta de la petición coincide con la cuenta del token.
- Consultas SQL parametrizadas en ambos servidores.
- Credenciales de base de datos por variables de entorno, no en el código.
- Security groups en AWS: los servidores de aplicación y la base de datos no
  exponen sus puertos a Internet.
- El cliente no tiene ruta directa a la base de datos.

### 9.2 Limitaciones de seguridad

- El protocolo no usa TLS. La contraseña y el token viajan en claro dentro de la
  red. En AWS se mitiga con una red privada y security groups, pero no sustituye
  TLS.
- SHA-256 con sal es mejor que texto plano, pero para producción se recomienda
  Argon2id, bcrypt o scrypt, que son funciones lentas y resistentes a GPU.
- No hay límite de intentos de login ni bloqueo de cuenta.
- No hay rate limiting en el orquestador.
- El panel de métricas no tiene autenticación.
- Las credenciales de demostración están documentadas y son débiles; en AWS se
  deben reemplazar por contraseñas fuertes.
- No hay auditoría de accesos ni rotación de secretos.

---

## 10. Implementación

### 10.1 Estructura

```text
client-java/            Cliente de consola y generador de carga
common-java/            Parser JSON y utilidades del protocolo
database/               Esquema, datos, reset y usuario local
deploy/                 Unidades systemd y archivos de entorno para AWS
docs/                   Protocolo, informe, despliegue, pruebas y guion
orchestrator-python/    Balanceador, health checks y panel de métricas
scripts/                Automatización local en PowerShell
server-java/            Servidor de aplicación Java
server-python/          Servidor de aplicación Python
tools/                  Pruebas funcionales, de carga y concurrencia
```

### 10.2 Decisiones de implementación

- **Sin Maven ni Gradle:** se compila con `javac` y se descarga MySQL
  Connector/J con un script. Reduce dependencias y facilita la reproducibilidad.
- **Parser JSON propio en Java:** evita agregar Jackson/Gson y mantiene el
  proyecto pequeño.
- **Pool de conexiones propio:** tanto Java como Python implementan un pool
  acotado para no abrir una conexión nueva contra MySQL por cada petición.
- **Sesiones en la base:** permiten que el orquestador cambie de nodo sin que el
  cliente vuelva a autenticarse.
- **Idempotencia en la base:** es la única forma robusta de sobrevivir a un
  fallo de red después del `COMMIT`.
- **Panel dentro del orquestador:** no requiere un proceso adicional y sirve
  como evidencia visual.

### 10.3 Configuración relevante

| Variable | Componente | Valor local | Propósito |
|---|---|---|---|
| `ORCH_LISTEN_PORT` | Orquestador | `9000` | Puerto del cliente. |
| `ORCH_BACKENDS` | Orquestador | `app-java=127.0.0.1:9100,app-python=127.0.0.1:9101` | Lista de backends. |
| `ORCH_STRATEGY` | Orquestador | `least_connections` | Estrategia de balanceo. |
| `ORCH_TIE_SLACK` | Orquestador | `1` | Histéresis del desempate. |
| `ORCH_HEALTH_INTERVAL` | Orquestador | `3` s local | Frecuencia de health checks. |
| `ORCH_READ_TIMEOUT` | Orquestador | `15` s | Timeout de respuesta de un backend. |
| `THREADS` | App Java | `32` (64 local) | Hilos de atención. |
| `POOL_SIZE` | Apps | `10` (15 local) | Conexiones a la base. |
| `SESSION_MINUTES` | Apps | `60` | Duración de la sesión. |
| `ARTIFICIAL_DELAY_MS` | Apps | `0` | Retardo para demostrar balanceo. |

`ARTIFICIAL_DELAY_MS` es útil en la sustentación: al agregar un retardo al nodo
Java, el algoritmo de menor número de conexiones empieza a preferir Python, y
se puede explicar visualmente por qué no es un simple round-robin.

---

## 11. Pruebas y resultados

### 11.1 Entorno de validación

| Elemento | Valor |
|---|---|
| Sistema operativo | Windows 10 Enterprise LTSC |
| CPU | AMD Ryzen 5 5600GT, 4 procesadores lógicos |
| Memoria | 16 GB |
| Java | OpenJDK 23.0.2 |
| Python | 3.12.7 |
| Base de datos | MySQL 8.4.3 (Laragon), puerto 3307 |
| Topología | Todos los procesos en la misma máquina, por loopback |

Los resultados son evidencia funcional en un entorno de desarrollo, no un
benchmark de producción. La topología AWS agrega latencia de red real.

### 11.2 Pruebas funcionales

Comando:

```powershell
py tools\smoke_test.py --password 5678
```

Resultado: **20/20 verificaciones correctas**.

Cubre:

- Rechazo de contraseña incorrecta.
- Login correcto.
- Consulta de saldo.
- Retiro sin fondos y saldo intacto.
- Consignación.
- Reintento idempotente sin duplicar dinero.
- Conflicto de `request_id` con otro monto.
- Retiro con fondos.
- Rechazo de monto cero, negativo y con tres decimales.
- Rechazo de consultar otra cuenta con el token.
- Logout y token invalidado.
- Uso de ambos servidores en una misma sesión.

### 11.3 Prueba de carga y balanceo

Comando:

```powershell
py tools\load_test.py --count 60 --account 1001 --password 1234 --op BALANCE
```

Resultado:

```text
Peticiones: 60 | OK: 60 | Errores: 0
Tiempo total: 84.1 ms | Throughput: 713.3 req/s
Latencia: min 7.31 | avg 37.50 | p50 34.13 | p95 70.94 | max 72.22 ms
Distribución:
  app-java-1     30 (50.0%)
  app-python-1   30 (50.0%)
```

También se ejecutó el generador de carga en Java:

```powershell
$env:BANK_PASSWORD = "1234"
"1002" | powershell -ExecutionPolicy Bypass -File .\client-java\run-loadtest.ps1 -Count 40 -Operation BALANCE
```

Resultado: **40/40 OK**, reparto **20/20**, throughput **632.7 req/s**.

### 11.4 Prueba de concurrencia

Comando:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1
py tools\concurrency_test.py --count 120 --amount 10 --op WITHDRAW --account 1001 --password 1234
```

Escenario: saldo inicial 1000.00, 120 retiros simultáneos de 10.00. Solo caben
100 retiros; los otros 20 deben rechazarse.

Resultado:

```text
Tiempo total: 233.6 ms
Latencia: avg 124.65 ms | max 210.96 ms
Exitosas: 100 (esperadas: 100)
Rechazadas: 20
Saldo final: 0.0 (esperado: 0.0)
Distribución:
  app-java-1     60
  app-python-1   60
Códigos:
  INSUFFICIENT_FUNDS 20
```

Verificaciones: saldo final exacto, nunca negativo, número de éxitos correcto,
solo rechazos por fondos insuficientes y participación de ambos servidores.

### 11.5 Prueba de failover

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stop-backend.ps1 app-java
py tools\load_test.py --count 30 --account 1002 --password 1234 --op BALANCE
powershell -ExecutionPolicy Bypass -File .\scripts\start-backend.ps1 app-java
```

Resultado con un solo nodo: **30/30 OK, 0 errores, 100% en `app-python-1`**.
Tras reiniciar Java: **30/30 OK, reparto 15/15**. El detalle de las pruebas está
en [`pruebas.md`](pruebas.md).

### 11.6 Matriz de cobertura

| Requisito | Evidencia |
|---|---|
| Cliente Java | Flujo interactivo y `LoadTest`. |
| Orquestador único | Cliente configurado solo con host/puerto 9000. |
| Dos servidores heterogéneos | Java y Python con el mismo protocolo. |
| BD centralizada | Ambos usan `bank_db`; sesiones compartidas. |
| Autenticación | `LOGIN`, hash con sal y tokens. |
| Consulta de saldo | `BALANCE`. |
| Consignación | `DEPOSIT`. |
| Retiro y fondos insuficientes | `WITHDRAW`, prueba de 120 retiros. |
| ACID y concurrencia | Transacciones, `FOR UPDATE`, `UNIQUE`, prueba de consistencia. |
| Balanceo dinámico | 60/60 repartidas 30/30. |
| Tolerancia a fallos | Failover 30/30 con un nodo caído. |
| AWS y security groups | [`despliegue-aws.md`](despliegue-aws.md). |
| Protocolo documentado | [`protocolo.md`](protocolo.md). |
| README y demo | [`README.md`](../README.md), [`guion-demo.md`](guion-demo.md). |

---

## 12. Limitaciones y trabajo futuro

1. **TLS:** agregar cifrado de transporte con certificados y `SSLContext` en
   Java / `ssl` en Python.
2. **Hash de contraseñas:** migrar de SHA-256 con sal a Argon2id o bcrypt.
3. **Alta disponibilidad:** replicación MySQL, Prometheus/Grafana, dos
   orquestadores y un balanceador externo.
4. **Cuotas y rate limiting:** limitar intentos de login y peticiones por IP.
5. **Observabilidad:** logs estructurados, trazas distribuidas y alertas.
6. **Persistencia de métricas:** hoy el panel vive en memoria y se reinicia con
   el orquestador.
7. **Limpieza de datos:** programar la purga de sesiones vencidas y de
   movimientos antiguos.
8. **Transferencias:** agregar una operación transaccional entre dos cuentas,
   con bloqueo ordenado para evitar deadlocks.
9. **Backups:** programar respaldos de la base y probar la restauración.
10. **Pruebas de caos:** matar la base, llenar el pool y simular latencia de red
    de forma automatizada.

---

## 13. Conclusiones

El sistema cumple con los requisitos del proyecto:

- El cliente solo conoce al orquestador.
- El orquestador balancea entre dos servidores heterogéneos y tolera la caída de
  uno de ellos.
- Ambos servidores comparten la misma base de datos y el mismo protocolo.
- Las operaciones de dinero son transaccionales, idempotentes y consistentes
  bajo concurrencia.
- La documentación incluye protocolo, diseño, pruebas y despliegue en AWS.

La prueba más representativa es la de 120 retiros concurrentes: 100 se
aplicaron, 20 se rechazaron por fondos insuficientes, el saldo final fue
exactamente 0.00 y ambos servidores participaron. Ese resultado demuestra que el
bloqueo de fila, la transacción y la idempotencia funcionan en conjunto.

El diseño es deliberadamente simple en su topología y deliberadamente estricto
en sus garantías de datos. Esa combinación permite explicar con claridad los
conceptos de Sistemas Operativos y, al mismo tiempo, deja una base concreta para
extender el sistema con TLS, replicación y alta disponibilidad.

---

## Anexo A. Comandos de reproducción

```powershell
# Preparación local
.\scripts\setup-local.ps1

# Arranque
.\scripts\start-all.ps1

# Cliente
.\client-java\run.ps1

# Panel
Start-Process "http://127.0.0.1:8080/"

# Pruebas
py tools\smoke_test.py --password 5678
py tools\load_test.py --count 60 --account 1001 --password 1234 --op BALANCE
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1
py tools\concurrency_test.py --count 120 --amount 10 --op WITHDRAW --account 1001 --password 1234

# Failover
powershell -ExecutionPolicy Bypass -File .\scripts\stop-backend.ps1 app-java
py tools\load_test.py --count 30 --account 1002 --password 1234 --op BALANCE
powershell -ExecutionPolicy Bypass -File .\scripts\start-backend.ps1 app-java

# Detener todo
.\scripts\stop-all.ps1
```
