# Sistema Bancario Distribuido

Proyecto final de Sistemas Operativos. Sistema cliente/servidor distribuido con
dos servidores de aplicación heterogéneos (Java y Python), un orquestador
balanceador de carga, base de datos centralizada MySQL/MariaDB y un cliente Java
de consola.

El cliente **solo conoce la IP y el puerto del orquestador**. El orquestador
elige un servidor de aplicación sano, reenvía la petición y devuelve la
respuesta. Los dos servidores de aplicación ejecutan la misma lógica de negocio
sobre la misma base de datos, con transacciones ACID y control de concurrencia.

## Arquitectura

```mermaid
flowchart LR
    C[Cliente Java<br/>consola] -->|JSON por TCP :9000| O[Orquestador Python<br/>balanceo + failover]
    O -->|:9100| J[Servidor Java<br/>AppServer]
    O -->|:9101| P[Servidor Python<br/>app_server.py]
    J -->|JDBC :3306/3307| DB[(MySQL / MariaDB<br/>InnoDB)]
    P -->|PyMySQL :3306/3307| DB
    O -.->|HTTP :8080| M[Panel de métricas]
```

| Componente | Tecnología | Responsabilidad |
|---|---|---|
| Cliente | Java 17+ | Menú de login, saldo, consignación y retiro. Solo habla con el orquestador. |
| Orquestador | Python 3.10+ | Punto único de entrada, balanceo `least_connections`, health checks, failover y métricas. |
| Servidor de aplicación 1 | Java 17+ | Login, saldo, depósito y retiro contra la BD compartida. |
| Servidor de aplicación 2 | Python 3.10+ | La misma lógica y el mismo protocolo, implementados en Python. |
| Base de datos | MySQL 8.x / MariaDB 10.6+ | Cuentas, sesiones y movimientos. InnoDB, transacciones y bloqueos de fila. |

## Características

- Protocolo de mensajes JSON delimitados por línea sobre TCP.
- Autenticación con SHA-256(salt + contraseña) y tokens de sesión de 36 caracteres.
- Sesiones compartidas en la base de datos: un token creado por un nodo sirve en el otro.
- Balanceo por menor número de conexiones activas, con desempate round-robin.
- Health checks periódicos (3 s en local) y failover automático si un nodo no responde.
- Consignaciones y retiros idempotentes mediante `request_id` único.
- Control de concurrencia con `SELECT ... FOR UPDATE`, transacciones y reintentos ante deadlocks.
- Rechazo de retiros sin fondos, montos inválidos y tokens vencidos.
- Panel web de métricas: `http://127.0.0.1:8080/` en local; en AWS se abre por túnel SSH.
- Pruebas de carga, concurrencia, funcionales y de failover incluidas.

## Requisitos

- **Java JDK 17 o superior** (`javac` y `java` en el PATH).
- **Python 3.10 o superior** (`python` o `py` en Windows, `python3` en Linux).
- **MySQL 8.x o MariaDB 10.6+** local o accesible por red.
  - En Windows, `scripts/setup-local.ps1` detecta automáticamente MySQL,
    MariaDB, Laragon, XAMPP o una copia portátil en `.runtime\mysql`.
  - La validación y el despliegue usan **MySQL 8.x**: Connector/J 9.7 está
    probado con MySQL 8.4.3 y no garantiza compatibilidad con MariaDB nuevo.
- **Sin Maven ni Gradle**: el proyecto compila con `javac` y descarga
  MySQL Connector/J con los scripts de compilación.

## Inicio rápido en Windows

Desde la raíz del proyecto:

```powershell
# 1. Inicializa la BD local, crea esquema/datos, compila Java e instala PyMySQL.
.\scripts\setup-local.ps1

# 2. Arranca base de datos + app Java + app Python + orquestador.
.\scripts\start-all.ps1

# 3. Abre el cliente Java (en otra terminal).
.\client-java\run.ps1

# Panel de métricas:
# http://127.0.0.1:8080/
```

Si Windows bloquea los scripts por la política de ejecución:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-local.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\start-all.ps1
```

Cuentas de demostración:

| Cuenta | Contraseña | Titular | Saldo inicial |
|---|---|---|---|
| `1001` | `1234` | Ana Torres | 1000.00 |
| `1002` | `1234` | Luis Gómez | 500.00 |
| `1003` | `1234` | María Rodríguez | 2500.00 |
| `1004` | `5678` | Carlos Pérez | 0.00 |

Para detener todo:

```powershell
.\scripts\stop-all.ps1
```

### Si no hay MySQL/MariaDB instalado

1. Instale MySQL 8.x o MariaDB 10.6+ (por ejemplo con Laragon o XAMPP en Windows).
2. Vuelva a ejecutar `.\scripts\setup-local.ps1`.

También puede colocar una distribución portátil en `.runtime\mysql\bin\mysqld.exe`
(o en `.runtime\mariadb\`) y el script la usará sin instalación.

## Inicio rápido en Linux

```bash
sudo apt update
sudo apt install -y openjdk-21-jdk python3 python3-pip python3-venv mysql-server
sudo systemctl enable --now mysql

# Base de datos (ajuste la contraseña en producción)
sudo mysql < database/schema.sql
sudo mysql < database/seed.sql
sudo mysql -e "CREATE USER IF NOT EXISTS 'bankapp'@'%' IDENTIFIED BY 'bankapp_pwd'; \
  GRANT SELECT, INSERT, UPDATE, DELETE ON bank_db.* TO 'bankapp'@'%'; FLUSH PRIVILEGES;"

# Dependencias y compilación
python3 -m venv .venv
.venv/bin/pip install -r server-python/requirements.txt
./server-java/build.sh
./client-java/build.sh

# Arranque manual (tres terminales)
DB_PORT=3306 ./server-java/run.sh
DB_PORT=3306 ./server-python/run.sh
DB_PORT=3306 ./orchestrator-python/run.sh
```

Para producción en AWS consulte [`docs/despliegue-aws.md`](docs/despliegue-aws.md)
y las unidades systemd de [`deploy/`](deploy/); los detalles de instalación de
los servicios están en [`deploy/README.md`](deploy/README.md).

## Puertos y variables

| Puerto | Servicio | Variable |
|---|---|---|
| `9000` | Orquestador (cliente) | `ORCH_LISTEN_PORT` |
| `8080` | Panel de métricas (HTTP) | `ORCH_METRICS_PORT` |
| `9100` | Servidor Java | `LISTEN_PORT` |
| `9101` | Servidor Python | `LISTEN_PORT` |
| `3306`/`3307` | MySQL/MariaDB | `DB_PORT` |

En local se usa **3307** para no chocar con una instalación existente. En AWS se
usa el puerto estándar **3306**.

Variables principales del orquestador:

| Variable | Por defecto | Descripción |
|---|---|---|
| `ORCH_BACKENDS` | `app-java=127.0.0.1:9100,app-python=127.0.0.1:9101` | Lista `id=host:puerto`. |
| `ORCH_STRATEGY` | `least_connections` | `least_connections` o `round_robin`. |
| `ORCH_TIE_SLACK` | `1` | Diferencia de conexiones tratada como empate. |
| `ORCH_HEALTH_INTERVAL` | `5` (local: `start-all.ps1` usa `3`) | Segundos entre health checks. |
| `ORCH_HEALTH_TIMEOUT` | `2.0` | Timeout de cada health check. |
| `ORCH_READ_TIMEOUT` | `15.0` | Timeout de respuesta de un backend. |

Variables de los servidores de aplicación: `SERVER_ID`, `LISTEN_HOST`,
`LISTEN_PORT`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`,
`THREADS`, `POOL_SIZE`, `ARTIFICIAL_DELAY_MS`, `SESSION_MINUTES`.

## Pruebas

Con el sistema levantado:

```powershell
# Funcional: login, saldo, depósito, retiro, idempotencia, sesión y errores.
py tools\smoke_test.py --password 5678

# Carga: 60 consultas de saldo concurrentes y distribución por servidor.
py tools\load_test.py --count 60 --account 1001 --password 1234 --op BALANCE

# Concurrencia: 120 retiros de 10 sobre saldo 1000. Deben ser 100 OK y 20 rechazos.
powershell -ExecutionPolicy Bypass -File .\scripts\reset-demo.ps1
py tools\concurrency_test.py --count 120 --amount 10 --op WITHDRAW --account 1001 --password 1234

# Failover: detener un nodo y comprobar que el otro atiende todo.
.\scripts\stop-backend.ps1 app-java
Start-Sleep -Seconds 4
py tools\load_test.py --count 30 --account 1002 --password 1234 --op BALANCE
.\scripts\start-backend.ps1 app-java
```

Resultados obtenidos en la validación local: 20/20 verificaciones funcionales,
60/60 consultas sin errores repartidas 30/30 entre ambos nodos, y 120 retiros
con saldo final exacto `0.00` (100 exitosos, 20 rechazados). El detalle está en
[`docs/pruebas.md`](docs/pruebas.md).

## Estructura del repositorio

```text
client-java/            Cliente de consola y generador de carga (Java)
common-java/            Parser JSON y utilidades del protocolo (Java)
database/               Esquema, datos de prueba, reset y usuario local
deploy/                 Unidades systemd y variables de entorno para AWS
docs/                   Protocolo, informe técnico, despliegue y pruebas
orchestrator-python/    Balanceador, health checks y panel de métricas
scripts/                Automatización local (setup, start, stop, estado)
server-java/            Servidor de aplicación Java
server-python/          Servidor de aplicación Python
tools/                  Pruebas de carga, concurrencia y funcionales
```

## Documentación

- [`docs/protocolo.md`](docs/protocolo.md): especificación del protocolo JSON/TCP.
- [`docs/informe-tecnico.md`](docs/informe-tecnico.md): arquitectura, base de
  datos, algoritmo de balanceo, concurrencia y resultados.
- [`docs/despliegue-aws.md`](docs/despliegue-aws.md): guía paso a paso en AWS.
- [`docs/pruebas.md`](docs/pruebas.md): procedimiento y evidencias de las pruebas.
- [`docs/guion-demo.md`](docs/guion-demo.md): guion corto para la sustentación.
- [`deploy/README.md`](deploy/README.md): instalación de los servicios systemd.

## Seguridad y alcance

Este proyecto es académico. La comunicación usa TCP sin TLS y las contraseñas se
transmiten dentro del JSON (se almacenan con salt + SHA-256). Para un entorno real
se debe agregar TLS, rate limiting, rotación de credenciales, auditoría y
privilegios mínimos. En AWS las reglas de los security groups limitan el tráfico
entre capas; no exponga los puertos de los servidores de aplicación ni de la base
de datos a Internet.
