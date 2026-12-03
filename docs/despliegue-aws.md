# Despliegue en AWS

Esta guía lleva el sistema desde cero hasta una demostración funcional en AWS,
con cuatro instancias EC2 y security groups separados por capa. Está pensada
para ejecutarse desde la consola web de AWS, sin infraestructura como código.

> **Costo:** cuatro instancias encendidas consumen crédito. Para la
> sustentación, enciéndalas el mismo día y apáguelas al terminar. Al final de la
> guía hay una lista de limpieza.

## 1. Arquitectura objetivo

```mermaid
flowchart LR
    subgraph Internet
        U[Cliente Java<br/>IP pública del estudiante]
    end

    subgraph AWS["VPC / subnet"]
        O[EC2 Orquestador<br/>Python :9000]
        J[EC2 App Java<br/>:9100]
        P[EC2 App Python<br/>:9101]
        D[(EC2 Base de datos<br/>MySQL 8.0 :3306)]
    end

    U -->|TCP 9000<br/>solo IP del cliente| O
    O -->|TCP 9100<br/>security group| J
    O -->|TCP 9101<br/>security group| P
    J -->|TCP 3306<br/>security group| D
    P -->|TCP 3306<br/>security group| D
```

Regla de oro: **el cliente solo conoce la IP pública del orquestador**. Los
puertos `9100`, `9101` y `3306` no se abren a Internet.

### 1.1 Instancias

| Nombre | Rol | Tipo mínimo | Tipo recomendado | Security group |
|---|---|---|---|---|
| `bank-orchestrator` | Orquestador y panel | `t3.micro` | `t3.small` | `sg-orchestrator` |
| `bank-app-java` | Servidor Java | `t3.micro` | `t3.small` | `sg-app-java` |
| `bank-app-python` | Servidor Python | `t3.micro` | `t3.micro` | `sg-app-python` |
| `bank-db` | MySQL 8.0 | `t3.micro` | `t3.small` | `sg-db` |

Todas con Ubuntu Server 24.04 LTS (x86_64), almacenamiento `gp3` de 10 GB (20 GB
para la base de datos) y la misma subred para simplificar el laboratorio. En un
entorno real, la base de datos iría en subredes privadas sin IP pública.

### 1.2 Mapa de direcciones

Complete esta tabla al crear las instancias. La usará en todos los comandos.

| Dato | Valor de ejemplo | Su valor |
|---|---|---|
| IP pública del orquestador | `54.10.20.30` | |
| IP privada del orquestador | `10.0.0.10` | |
| IP privada de app Java | `10.0.0.11` | |
| IP privada de app Python | `10.0.0.12` | |
| IP privada de la base | `10.0.0.20` | |
| IP pública actual del estudiante | `190.20.30.40` | |
| Ruta de la llave SSH | `C:\keys\banco.pem` | |

La IP privada se ve en la consola de EC2, en la ficha de cada instancia, o con
`hostname -I` dentro de la instancia. La IP pública del estudiante se obtiene
con:

```powershell
(Invoke-RestMethod https://checkip.amazonaws.com).Trim()
```

Si la red del campus cambia de IP, actualice la regla `9000` del security group
del orquestador.

## 2. Antes de empezar

1. Cuenta de AWS con permisos para EC2 y VPC.
2. Región elegida, por ejemplo `us-east-1` (N. Virginia), y usada en todos los
   recursos.
3. Un key pair `.pem` creado en esa región.
4. El proyecto disponible para copiarlo a las instancias. Puede ser un
   repositorio Git o una copia por `scp`.
5. El cliente Java compilado en el equipo local.
6. Conocer la IP pública del equipo desde el que se conectará el cliente.

### 2.1 Preparar el acceso SSH en Windows

Si `ssh` se queja de los permisos de la llave, ajústelos:

```powershell
icacls.exe "C:\keys\banco.pem" /inheritance:r
icacls.exe "C:\keys\banco.pem" /grant:r "$($env:USERNAME):(R)"
```

Pruebe la conexión:

```powershell
ssh -i "C:\keys\banco.pem" ubuntu@<IP_PUBLICA>
```

### 2.2 Cómo llevar el proyecto a las instancias

**Opción A, repositorio Git (recomendada).** Suba el proyecto a un repositorio
privado o público y clone en cada instancia:

```bash
git clone <URL_DEL_REPOSITORIO> /tmp/banco
```

**Opción B, copia directa.** Desde PowerShell, en la carpeta que contiene el
proyecto:

```powershell
# Empaqueta sin datos locales ni artefactos de compilación.
# El propio archivo se excluye para no incluirlo dentro de sí mismo.
tar -czf banco.tar.gz --exclude=.runtime --exclude=out --exclude=.venv `
  --exclude=banco.tar.gz --exclude='*/out/*' .
scp -i "C:\keys\banco.pem" banco.tar.gz ubuntu@<IP_PUBLICA>:/tmp/banco.tar.gz
```

En la instancia:

```bash
mkdir -p /tmp/banco
tar -xzf /tmp/banco.tar.gz -C /tmp/banco
```

En ambos casos, los comandos posteriores suponen que el contenido del proyecto
está en `/tmp/banco`. Luego se copia a `/opt/banco`.

## 3. Crear los security groups

Cree los cuatro grupos en **EC2 > Security Groups** dentro de la VPC por
defecto. Primero cree los grupos con sus nombres; después agregue las reglas de
entrada. Las reglas de salida pueden quedar en el valor por defecto (todo el
tráfico) para permitir `apt`, `pip` y la descarga del conector MySQL. Si desea
endurecerlas, al final de esta sección hay una nota.

### 3.1 Reglas de entrada

| Security group | Tipo | Puerto | Origen | Propósito |
|---|---|---|---|---|
| `sg-orchestrator` | SSH | 22 | Mi IP/32 | Administración. |
| `sg-orchestrator` | Custom TCP | 9000 | Mi IP/32 | Cliente bancario. |
| `sg-app-java` | SSH | 22 | Mi IP/32 | Despliegue y diagnóstico. |
| `sg-app-java` | Custom TCP | 9100 | `sg-orchestrator` | Solo el orquestador. |
| `sg-app-python` | SSH | 22 | Mi IP/32 | Despliegue y diagnóstico. |
| `sg-app-python` | Custom TCP | 9101 | `sg-orchestrator` | Solo el orquestador. |
| `sg-db` | SSH | 22 | Mi IP/32 | Administración de la base. |
| `sg-db` | MySQL/Aurora | 3306 | `sg-app-java` | Solo app Java. |
| `sg-db` | MySQL/Aurora | 3306 | `sg-app-python` | Solo app Python. |

Notas:

- En la consola, cuando el origen es otro security group, elija el tipo de
  origen **Security Group** y seleccione el grupo; no escriba una CIDR.
- **No** agregue `8080` al security group. El panel se consulta con un túnel SSH
  en la sección 10.
- El puerto `22` es solo administrativo. Después de terminar el despliegue puede
  eliminarlo o usar AWS Systems Manager Session Manager para no abrir SSH.
- Si su proveedor de Internet le asigna IP dinámica, actualice la regla `9000`
  antes de la demo.

### 3.2 Reglas de salida

Para el laboratorio, deje la regla por defecto `All traffic` en cada security
group. Es necesaria para instalar paquetes y descargar MySQL Connector/J.

Si desea restringirla después de instalar todo:

| Security group | Destino | Puerto | Propósito |
|---|---|---|---|
| `sg-orchestrator` | `sg-app-java` | 9100 | Reenviar peticiones. |
| `sg-orchestrator` | `sg-app-python` | 9101 | Reenviar peticiones. |
| `sg-app-java` | `sg-db` | 3306 | JDBC. |
| `sg-app-python` | `sg-db` | 3306 | PyMySQL. |
| Todos | `0.0.0.0/0` | 443 | Actualizaciones y descargas. |

El tráfico de retorno de una conexión entrante ya está permitido por el
comportamiento *stateful* de los security groups.

## 4. Lanzar las cuatro instancias

Para cada fila de la tabla:

1. **EC2 > Instances > Launch instance**.
2. Nombre: el de la tabla.
3. AMI: **Ubuntu Server 24.04 LTS (HVM), SSD Volume Type**, 64-bit x86.
4. Tipo: el mínimo o el recomendado.
5. Key pair: el creado en el paso 2.
6. En **Network settings > Select existing security group**, elija el grupo de
   la tabla.
7. En **Advanced details**, deje el resto por defecto.
8. Almacenamiento: 10 GB `gp3` (20 GB en la base).
9. Lance la instancia y espere a que el estado sea `running` y los chequeos
   `2/2`.

Repita para las cuatro. Anote IP pública e IP privada de cada una.

> **IP pública del orquestador:** si quiere que el cliente no cambie de IP,
> asocie una **Elastic IP** a `bank-orchestrator`. Es gratuita mientras esté
> asociada a una instancia encendida.

## 5. Base de datos

Conéctese a `bank-db`:

```powershell
ssh -i "C:\keys\banco.pem" ubuntu@<IP_PUBLICA_DB>
```

### 5.1 Instalar MySQL 8.0

Se usa el paquete `mysql-server` de Ubuntu 24.04 (MySQL 8.0), el mismo motor con
el que se validó el proyecto. Evite MariaDB: el driver Java es MySQL
Connector/J 9.7 y Oracle no garantiza su compatibilidad con versiones nuevas de
MariaDB.

```bash
sudo apt update
sudo apt upgrade -y
sudo apt install -y mysql-server mysql-client
sudo systemctl enable --now mysql
sudo systemctl status mysql --no-pager
```

Opcional, para asegurar la instalación local:

```bash
sudo mysql_secure_installation
```

En Ubuntu, `root` usa autenticación por socket: `sudo mysql` entra sin
contraseña. La instancia no está expuesta a Internet; el puerto 3306 solo acepta
los security groups de las aplicaciones. Si el asistente ofrece cambiar la
contraseña de `root`, puede responder `n` y seguir usando `sudo mysql`.

### 5.2 Escuchar en la red privada

Ubuntu instala MySQL escuchando solo en `127.0.0.1`. Hay que cambiarlo a la IP
privada de la instancia:

```bash
DB_PRIVATE_IP=$(hostname -I | awk '{print $1}')
echo "IP privada de la base: $DB_PRIVATE_IP"
sudo sed -i "s/^bind-address.*/bind-address = ${DB_PRIVATE_IP}/" \
  /etc/mysql/mysql.conf.d/mysqld.cnf
sudo systemctl restart mysql
sudo ss -ltnp | grep 3306
```

Debe aparecer la IP privada, no `0.0.0.0`. Si el archivo no tiene una línea
`bind-address`, agréguela dentro de la sección `[mysqld]`.

### 5.3 Cargar esquema y datos

Primero copie el proyecto a `/tmp/banco` en esta instancia, como se explicó en
la sección 2.2. Luego:

```bash
sudo mkdir -p /opt/banco
sudo cp -a /tmp/banco/. /opt/banco/
sudo mysql < /opt/banco/database/schema.sql
sudo mysql < /opt/banco/database/seed.sql
sudo mysql -e "SELECT account_number, holder_name, balance FROM bank_db.accounts;"
```

Debe mostrar las cuatro cuentas con saldos 1000.00, 500.00, 2500.00 y 0.00.

### 5.4 Crear el usuario de aplicación

Reemplace los valores entre `<>` por las IP privadas reales y por una contraseña
fuerte. Use **la misma contraseña** en los dos archivos de entorno de las
aplicaciones. MySQL 8.0 usa `caching_sha2_password` por defecto; tanto
`PyMySQL[rsa]` como Connector/J (con `allowPublicKeyRetrieval=true`) lo soportan.

```bash
sudo mysql
```

Dentro de la consola SQL:

```sql
CREATE USER IF NOT EXISTS 'bankapp'@'<IP_PRIVADA_APP_JAVA>'
  IDENTIFIED BY '<CLAVE_FUERTE>';
CREATE USER IF NOT EXISTS 'bankapp'@'<IP_PRIVADA_APP_PYTHON>'
  IDENTIFIED BY '<CLAVE_FUERTE>';

GRANT SELECT, INSERT, UPDATE, DELETE ON bank_db.*
  TO 'bankapp'@'<IP_PRIVADA_APP_JAVA>';
GRANT SELECT, INSERT, UPDATE, DELETE ON bank_db.*
  TO 'bankapp'@'<IP_PRIVADA_APP_PYTHON>';

FLUSH PRIVILEGES;
SELECT User, Host FROM mysql.user WHERE User = 'bankapp';
EXIT;
```

El usuario no recibe privilegios `CREATE`, `DROP` ni `ALTER`: el esquema lo
administra el estudiante con `sudo mysql`. Esto limita el daño si una
credencial de aplicación se filtra.

Si las IP privadas cambian, cree usuarios nuevos o use `ALTER USER` y ajuste los
security groups.

### 5.5 Verificación

```bash
sudo mysql -e "SELECT 1;"
sudo systemctl is-active mysql
sudo ss -ltnp | grep 3306
```

No ejecute todavía una prueba desde el cliente: el puerto 3306 no está abierto a
Internet y así debe quedar.

## 6. Preparar las instancias de aplicación

El paso 6.1 se repite en `bank-app-java` y `bank-app-python`, cada una con su
security group. Los pasos 6.2 y 6.3 solo aplican a Java; el paso 6.4 solo a
Python.

### 6.1 Usuario y copia del proyecto

En cada instancia:

```bash
sudo apt update
sudo apt install -y git curl ca-certificates
sudo useradd --system --home /opt/banco --shell /usr/sbin/nologin banco || true
sudo mkdir -p /opt/banco /etc/banco
sudo cp -a /tmp/banco/. /opt/banco/
sudo chown -R banco:banco /opt/banco
sudo chmod 750 /opt/banco
```

Si usó Git, clone en `/tmp/banco` primero. El usuario `banco` no tiene shell de
login, pero puede ejecutar comandos con `sudo -u banco`.

### 6.2 Instalar Java (solo app Java)

```bash
sudo apt install -y openjdk-21-jdk-headless
java -version
```

Compile el servidor como usuario `banco`:

```bash
sudo -u banco bash -lc 'cd /opt/banco && ./server-java/build.sh'
ls -l /opt/banco/server-java/out/AppServer.class
ls -l /opt/banco/server-java/lib/mysql-connector-j-9.7.0.jar
```

La primera compilación descarga MySQL Connector/J; requiere salida a Internet.

### 6.3 Configurar y arrancar app Java

```bash
sudo cp /opt/banco/deploy/env/app-java.env.example /etc/banco/app-java.env
sudo nano /etc/banco/app-java.env
```

Ajuste como mínimo:

```ini
SERVER_ID=app-java-1
LISTEN_PORT=9100
DB_HOST=<IP_PRIVADA_DB>
DB_PASSWORD=<CLAVE_FUERTE>
POOL_SIZE=15
```

Guarde, proteja el archivo e instale el servicio:

```bash
sudo chown root:banco /etc/banco/app-java.env
sudo chmod 640 /etc/banco/app-java.env

sudo cp /opt/banco/deploy/systemd/bank-app-java.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bank-app-java
sudo systemctl status bank-app-java --no-pager
```

Si falla:

```bash
sudo journalctl -u bank-app-java -n 80 --no-pager
```

Debe aparecer `Pool de base de datos listo` y `escuchando en 0.0.0.0:9100`. Si
aparece un error de conexión, revise `DB_HOST`, el usuario `bankapp`, la
contraseña y la regla 3306 del security group de la base.

Compruebe el puerto:

```bash
sudo ss -ltnp | grep 9100
```

### 6.4 Configurar y arrancar app Python

En `bank-app-python`:

```bash
sudo apt install -y python3 python3-venv python3-pip
sudo -u banco python3 -m venv /opt/banco/.venv
sudo -u banco /opt/banco/.venv/bin/pip install -r /opt/banco/server-python/requirements.txt
sudo -u banco /opt/banco/.venv/bin/python -c "import pymysql; print(pymysql.__version__)"
```

Configure el entorno:

```bash
sudo cp /opt/banco/deploy/env/app-python.env.example /etc/banco/app-python.env
sudo nano /etc/banco/app-python.env
```

```ini
SERVER_ID=app-python-1
LISTEN_PORT=9101
DB_HOST=<IP_PRIVADA_DB>
DB_PASSWORD=<CLAVE_FUERTE>
POOL_SIZE=15
```

Instale el servicio:

```bash
sudo chown root:banco /etc/banco/app-python.env
sudo chmod 640 /etc/banco/app-python.env

sudo cp /opt/banco/deploy/systemd/bank-app-python.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bank-app-python
sudo systemctl status bank-app-python --no-pager
sudo journalctl -u bank-app-python -n 80 --no-pager
```

Debe aparecer el mensaje de escucha en `0.0.0.0:9101` y el pool listo.

### 6.5 Verificar la conectividad a la base

Desde cada instancia de aplicación, con el cliente de MySQL:

```bash
sudo apt install -y mysql-client
mysql -h <IP_PRIVADA_DB> -u bankapp -p -e "SELECT COUNT(*) FROM bank_db.accounts;"
```

Debe devolver `4`. Si falla con `Access denied`, revise el host del usuario
`bankapp`; si falla con timeout, revise el security group de la base.

## 7. Orquestador

Conéctese a `bank-orchestrator`.

### 7.1 Instalar y copiar

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip
sudo useradd --system --home /opt/banco --shell /usr/sbin/nologin banco || true
sudo mkdir -p /opt/banco /etc/banco
sudo cp -a /tmp/banco/. /opt/banco/
sudo chown -R banco:banco /opt/banco
sudo -u banco python3 -m venv /opt/banco/.venv
sudo -u banco /opt/banco/.venv/bin/pip install -r /opt/banco/server-python/requirements.txt
```

El orquestador solo usa la biblioteca estándar, pero se instala el mismo `venv`
para mantener consistencia.

### 7.2 Configurar backends

```bash
sudo cp /opt/banco/deploy/env/orchestrator.env.example /etc/banco/orchestrator.env
sudo nano /etc/banco/orchestrator.env
```

Edite las IP privadas reales:

```ini
ORCH_LISTEN_HOST=0.0.0.0
ORCH_LISTEN_PORT=9000
ORCH_METRICS_HOST=127.0.0.1
ORCH_METRICS_PORT=8080
ORCH_STRATEGY=least_connections
ORCH_TIE_SLACK=1
ORCH_HEALTH_INTERVAL=5
ORCH_BACKENDS=app-java=<IP_PRIVADA_APP_JAVA>:9100,app-python=<IP_PRIVADA_APP_PYTHON>:9101
```

`ORCH_METRICS_HOST=127.0.0.1` es intencional: el panel no se expone a Internet.

### 7.3 Instalar el servicio

```bash
sudo chown root:banco /etc/banco/orchestrator.env
sudo chmod 640 /etc/banco/orchestrator.env

sudo cp /opt/banco/deploy/systemd/bank-orchestrator.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bank-orchestrator
sudo systemctl status bank-orchestrator --no-pager
sudo journalctl -u bank-orchestrator -n 100 --no-pager
```

Debe aparecer:

```text
Backend app-java DISPONIBLE ...
Backend app-python DISPONIBLE ...
Panel de métricas en http://127.0.0.1:8080/
Orquestador escuchando en 0.0.0.0:9000
```

Si un backend aparece como `NO DISPONIBLE`, revise:

1. Que el servicio del backend esté activo.
2. Que el puerto `9100`/`9101` esté escuchando.
3. Que el security group del backend permita el puerto desde
   `sg-orchestrator`.
4. Que el backend pueda hablar con la base.

### 7.4 Prueba interna

Desde el orquestador:

```bash
cd /opt/banco
.venv/bin/python tools/smoke_test.py --host 127.0.0.1 --port 9000 --password 5678
```

Debe terminar con `20 verificaciones correctas`.

También puede probar el balanceo:

```bash
.venv/bin/python tools/load_test.py --host 127.0.0.1 --port 9000 \
  --count 40 --account 1001 --password 1234 --op BALANCE
```

## 8. Cliente Java desde el equipo local

### 8.1 Regla 9000

En `sg-orchestrator`, la regla del puerto `9000` debe tener como origen la IP
pública actual del equipo:

```powershell
(Invoke-RestMethod https://checkip.amazonaws.com).Trim()
```

En la consola: **Security Groups > sg-orchestrator > Edit inbound rules >
Add rule > Custom TCP, 9000, My IP**. Si cambia de red, actualice la regla.

### 8.2 Compilar y ejecutar

Desde la raíz del proyecto en Windows:

```powershell
.\client-java\build.ps1
.\client-java\run.ps1 -Host_ <IP_PUBLICA_ORQUESTADOR> -Port 9000
```

Si PowerShell bloquea el script:

```powershell
powershell -ExecutionPolicy Bypass -File .\client-java\run.ps1 `
  -Host_ <IP_PUBLICA_ORQUESTADOR> -Port 9000
```

Flujo de prueba:

1. Login `1002` / `1234`.
2. Consultar saldo (debe ser 500.00).
3. Consignar `10` (510.00).
4. Retirar `5` (505.00).
5. Consultar saldo (505.00).
6. Cerrar sesión.

El cliente debe mostrar `Atendido por: app-java-1` o `app-python-1` en cada
respuesta, alternando según el balanceo.

### 8.3 Prueba externa

```powershell
py tools\smoke_test.py --host <IP_PUBLICA_ORQUESTADOR> --port 9000 --password 5678
py tools\load_test.py --host <IP_PUBLICA_ORQUESTADOR> --port 9000 --count 60 --account 1001 --password 1234 --op BALANCE
```

La primera prueba usa la cuenta 1004 y la restaura a 0.00. La segunda es de solo
lectura. Para la prueba de concurrencia, ejecute primero el reset en la base:

```bash
# En bank-db
sudo mysql < /opt/banco/database/reset_demo.sql
```

```powershell
py tools\concurrency_test.py --host <IP_PUBLICA_ORQUESTADOR> --port 9000 `
  --count 120 --amount 10 --op WITHDRAW --account 1001 --password 1234
```

## 9. Probar el balanceo y el failover en AWS

### 9.1 Balanceo

Abra el panel con el túnel de la sección 10 y ejecute una carga de 60 peticiones.
Debe ver las columnas "Atendidas" de ambos backends aumentar y las últimas
decisiones repartidas entre `app-java-1` y `app-python-1`.

### 9.2 Failover

Detenga el servicio Java **dentro de la instancia**, no la instancia completa,
para que el security group y la red sigan igual:

```bash
# En bank-app-java
sudo systemctl stop bank-app-java
```

Espere 5 a 10 segundos (un intervalo de health check) y ejecute desde el
equipo local:

```powershell
py tools\load_test.py --host <IP_PUBLICA_ORQUESTADOR> --port 9000 --count 30 --account 1002 --password 1234 --op BALANCE
```

Debe responder 30/30 y mostrar 100% de las peticiones en `app-python-1`. En el
panel, `app-java-1` debe figurar como `CAÍDO`.

Reactive Java:

```bash
sudo systemctl start bank-app-java
```

Espere otro intervalo y repita la carga: el reparto debe volver a 50/50.

### 9.3 Concurrencia

```bash
# En bank-db, antes de la prueba
sudo mysql < /opt/banco/database/reset_demo.sql
```

```powershell
py tools\concurrency_test.py --host <IP_PUBLICA_ORQUESTADOR> --port 9000 `
  --count 120 --amount 10 --op WITHDRAW --account 1001 --password 1234
```

Debe dar 100 exitosos, 20 rechazos por fondos insuficientes y saldo final 0.00.
En AWS la latencia puede ser mayor por la red y por las instancias `t3.micro`,
pero el resultado lógico debe ser el mismo.

## 10. Panel de métricas con túnel SSH

El panel escucha solo en `127.0.0.1:8080` del orquestador. Desde el equipo local:

```powershell
ssh -i "C:\keys\banco.pem" -N `
  -L 8080:127.0.0.1:8080 ubuntu@<IP_PUBLICA_ORQUESTADOR>
```

Deje esa terminal abierta y visite `http://127.0.0.1:8080/`. El túnel cifra el
tráfico y evita abrir el puerto 8080 al público.

También puede consultar el JSON:

```powershell
Invoke-RestMethod http://127.0.0.1:8080/metrics | ConvertTo-Json -Depth 5
```

## 11. Operación y actualización

### 11.1 Comandos útiles

```bash
# Estado
sudo systemctl status bank-app-java --no-pager
sudo systemctl status bank-app-python --no-pager
sudo systemctl status bank-orchestrator --no-pager

# Logs en vivo
sudo journalctl -u bank-orchestrator -f
sudo journalctl -u bank-app-java -f
sudo journalctl -u bank-app-python -f

# Reiniciar
sudo systemctl restart bank-app-java

# Puertos
sudo ss -ltnp | grep -E ':(9000|9100|9101|8080|3306)'
```

### 11.2 Actualizar el código

```bash
cd /opt/banco
sudo -u banco git pull
sudo -u banco bash -lc 'cd /opt/banco && ./server-java/build.sh'  # solo Java
sudo systemctl restart bank-app-java
```

Para Python y orquestador no hay compilación; basta reiniciar el servicio. Si
cambian dependencias:

```bash
sudo -u banco /opt/banco/.venv/bin/pip install -r /opt/banco/server-python/requirements.txt
sudo systemctl restart bank-app-python
```

### 11.3 Cambiar la contraseña de la base

1. En `bank-db`, ejecute `ALTER USER 'bankapp'@'<IP>' IDENTIFIED BY '<NUEVA>';`
   para cada host.
2. Edite `/etc/banco/app-java.env` y `/etc/banco/app-python.env`.
3. Reinicie ambos servicios de aplicación.

## 12. Diagnóstico

| Síntoma | Revisar |
|---|---|
| El cliente no conecta al 9000 | Security group `sg-orchestrator`, regla 9000 desde la IP actual; `systemctl status bank-orchestrator`. |
| El orquestador muestra un backend `CAÍDO` | Servicio apagado, puerto equivocado, IP privada equivocada o regla del security group del backend. |
| El backend está activo pero no responde | Logs del servicio; `ss -ltnp`; prueba `mysql -h ...` desde el backend. |
| `Access denied` en MySQL | Usuario `bankapp` creado para la IP privada real; contraseña igual en el `.env`; `FLUSH PRIVILEGES`. |
| `Connection timed out` a MySQL | Security group de la base, `bind-address`, IP privada, puerto 3306. |
| El panel no abre | Falta el túnel SSH; el panel está en loopback por diseño. |
| El reparto no es 50/50 | Es esperado con `least_connections` y `tie_slack=1`; mire las conexiones activas, no solo el total. |
| Error al descargar el conector Java | La instancia no tiene salida a Internet; revise la regla de salida y el DNS. |
| `status=degraded` en systemd | `journalctl -u <servicio> -n 100 --no-pager`. |
| La sesión falla al cambiar de nodo | Ambos backends deben apuntar a la misma base y usar el mismo `bank_db`. |

## 13. Apagar y limpiar

Para evitar cargos:

1. Detener los servicios no es suficiente; **detenga o termine** las instancias.
2. Si solo va a pausar el laboratorio: **Instance state > Stop instance**. La IP
   pública puede cambiar al volver a encender; la privada se conserva mientras
   la instancia no se termine.
3. Para eliminar todo: **Instance state > Terminate instance**.
4. Libere la Elastic IP si creó una: **Elastic IPs > Release**.
5. Elimine los security groups después de terminar las instancias: **Security
   Groups > Delete**.
6. Elimine el key pair si ya no lo necesita.
7. Verifique que no queden volúmenes EBS huérfanos.

> Una instancia detenida no cobra cómputo, pero sí puede cobrar el volumen EBS y
> la Elastic IP. Termine los recursos cuando el proyecto ya esté sustentado.

## 14. Lista de verificación para la sustentación

- [ ] Cuatro instancias en estado `running` y chequeos `2/2`.
- [ ] `sg-orchestrator` permite 9000 solo desde la IP actual del estudiante.
- [ ] `sg-app-java` y `sg-app-python` permiten su puerto solo desde
      `sg-orchestrator`.
- [ ] `sg-db` permite 3306 solo desde los dos security groups de aplicación.
- [ ] MySQL escucha en su IP privada y tiene las cuatro cuentas.
- [ ] `bank-app-java` y `bank-app-python` están `active (running)`.
- [ ] `bank-orchestrator` está `active (running)` y ve ambos backends
      `DISPONIBLE`.
- [ ] El cliente Java conecta a la IP pública del orquestador.
- [ ] `smoke_test.py` da 20/20 desde el equipo local.
- [ ] El panel de métricas se ve por el túnel SSH.
- [ ] Se probó detener `bank-app-java` y el sistema siguió respondiendo.
- [ ] Se restauraron los saldos con `reset_demo.sql` antes de la demo.
- [ ] Se tiene a mano el comando del túnel SSH y la IP pública del orquestador.

## 15. Alternativa con RDS

Si el curso exige RDS en lugar de una EC2 para la base:

1. Cree un **RDS for MySQL** 8.0 en la misma VPC, clase
   `db.t3.micro`, sin acceso público.
2. Use un *DB subnet group* con las subredes de la VPC.
3. Cree un security group `sg-rds` que acepte 3306 desde `sg-app-java` y
   `sg-app-python`.
4. Cargue `schema.sql` y `seed.sql` desde una instancia de la VPC usando el
   endpoint del RDS.
5. Cree el usuario `bankapp` con los mismos permisos.
6. En los archivos `.env`, use el endpoint de RDS como `DB_HOST`.

El resto de la guía no cambia: el orquestador sigue sin conocer la base de
datos y los servidores de aplicación siguen siendo los únicos que hablan con
ella.
