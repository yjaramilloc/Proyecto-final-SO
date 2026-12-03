# Despliegue

Esta carpeta contiene los archivos para ejecutar el sistema como servicios de
systemd en Linux (Ubuntu 24.04 LTS en AWS o cualquier distribución con
systemd).

## Archivos

```text
deploy/
├── env/
│   ├── app-java.env.example
│   ├── app-python.env.example
│   └── orchestrator.env.example
├── systemd/
│   ├── bank-app-java.service
│   ├── bank-app-python.service
│   └── bank-orchestrator.service
└── README.md
```

## Convenciones

| Elemento | Valor |
|---|---|
| Directorio del proyecto | `/opt/banco` |
| Usuario del servicio | `banco` |
| Archivos de entorno | `/etc/banco/*.env` |
| Propietario de los entornos | `root:banco`, modo `640` |
| Python del servicio | `/opt/banco/.venv/bin/python` |
| Java | `/usr/bin/java` (OpenJDK 21) |

Cada instancia recibe **solo** el servicio que le corresponde:

| Instancia | Servicio | Archivo de entorno |
|---|---|---|
| Orquestador | `bank-orchestrator` | `/etc/banco/orchestrator.env` |
| App Java | `bank-app-java` | `/etc/banco/app-java.env` |
| App Python | `bank-app-python` | `/etc/banco/app-python.env` |
| Base de datos | ninguno de la aplicación | No usa estos archivos |

## Instalación resumida

En cada instancia, después de clonar el repositorio:

```bash
sudo useradd --system --home /opt/banco --shell /usr/sbin/nologin banco || true
sudo mkdir -p /opt/banco /etc/banco
sudo git clone <URL_DEL_REPOSITORIO> /opt/banco
sudo chown -R banco:banco /opt/banco

# Ejemplo para la instancia del orquestador:
sudo cp /opt/banco/deploy/env/orchestrator.env.example /etc/banco/orchestrator.env
sudo nano /etc/banco/orchestrator.env
sudo chown root:banco /etc/banco/orchestrator.env
sudo chmod 640 /etc/banco/orchestrator.env

sudo cp /opt/banco/deploy/systemd/bank-orchestrator.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bank-orchestrator
sudo systemctl status bank-orchestrator
```

Para Java y Python cambie los nombres de archivo y servicio según la tabla
anterior. El procedimiento completo, con security groups, base de datos y
comprobaciones, está en [`../docs/despliegue-aws.md`](../docs/despliegue-aws.md).

## Verificación rápida

```bash
# Estado
systemctl is-active bank-app-java bank-app-python bank-orchestrator

# Logs en vivo
sudo journalctl -u bank-app-java -f
sudo journalctl -u bank-orchestrator -f

# Puertos
sudo ss -ltnp | grep -E ':(9000|9100|9101|8080)'

# Prueba de extremo a extremo desde el orquestador
cd /opt/banco
.venv/bin/python tools/smoke_test.py --host 127.0.0.1 --port 9000 --password 5678
```

## Notas

- `EnvironmentFile` no interpreta comillas ni variables de shell; escriba
  `CLAVE=valor` sin espacios alrededor del `=`.
- No copie los archivos `.env` al repositorio. Las credenciales reales viven
  solo en `/etc/banco/` y no deben quedar en Git.
- El panel de métricas se deja en `127.0.0.1:8080`. Para verlo desde el equipo
  local use un túnel SSH, como se explica en la guía de AWS.
- Para aplicar un cambio de entorno: edite `/etc/banco/*.env`, luego
  `sudo systemctl restart <servicio>`.
- Para actualizar el código: `cd /opt/banco && sudo -u banco git pull`, recompile
  Java si cambió, y `sudo systemctl restart <servicio>`.
