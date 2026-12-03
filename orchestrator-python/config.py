"""Configuración del orquestador (archivo JSON + variables de entorno)."""
import json
import os
from dataclasses import dataclass, field
from typing import List

VALID_STRATEGIES = ("least_connections", "round_robin")


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class BackendConfig:
    id: str
    host: str
    port: int


@dataclass
class Config:
    listen_host: str = "0.0.0.0"
    listen_port: int = 9000
    metrics_host: str = "0.0.0.0"
    metrics_port: int = 8080
    strategy: str = "least_connections"
    tie_slack: int = 1
    connect_timeout: float = 3.0
    read_timeout: float = 15.0
    health_interval: float = 5.0
    health_timeout: float = 2.0
    max_message: int = 65536
    log_level: str = "INFO"
    backends: List[BackendConfig] = field(
        default_factory=lambda: [
            BackendConfig("app-java", "127.0.0.1", 9100),
            BackendConfig("app-python", "127.0.0.1", 9101),
        ]
    )

    @staticmethod
    def load() -> "Config":
        config = Config()
        module_dir = os.path.dirname(os.path.abspath(__file__))
        path = os.environ.get("ORCH_CONFIG") or os.path.join(module_dir, "config.json")

        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            for key, value in data.items():
                if key == "backends":
                    config.backends = [
                        BackendConfig(str(item["id"]), str(item["host"]), int(item["port"]))
                        for item in value
                    ]
                elif hasattr(config, key):
                    setattr(config, key, value)

        # Variables de entorno: tienen prioridad sobre el archivo.
        config.listen_host = _env("ORCH_LISTEN_HOST", config.listen_host)
        config.listen_port = _int("ORCH_LISTEN_PORT", config.listen_port)
        config.metrics_host = _env("ORCH_METRICS_HOST", config.metrics_host)
        config.metrics_port = _int("ORCH_METRICS_PORT", config.metrics_port)
        config.strategy = _env("ORCH_STRATEGY", config.strategy)
        config.tie_slack = _int("ORCH_TIE_SLACK", config.tie_slack)
        config.connect_timeout = _float("ORCH_CONNECT_TIMEOUT", config.connect_timeout)
        config.read_timeout = _float("ORCH_READ_TIMEOUT", config.read_timeout)
        config.health_interval = _float("ORCH_HEALTH_INTERVAL", config.health_interval)
        config.health_timeout = _float("ORCH_HEALTH_TIMEOUT", config.health_timeout)
        config.max_message = _int("ORCH_MAX_MESSAGE", config.max_message)
        config.log_level = _env("ORCH_LOG_LEVEL", config.log_level).upper()

        raw_backends = os.environ.get("ORCH_BACKENDS")
        if raw_backends:
            config.backends = _parse_backends(raw_backends)

        _validate(config)
        return config


def _parse_backends(raw: str) -> List[BackendConfig]:
    result = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(
                f"Backend inválido '{item}'. Formato esperado: id=host:puerto"
            )
        backend_id, address = item.split("=", 1)
        host, port_text = address.rsplit(":", 1)
        result.append(BackendConfig(backend_id.strip(), host.strip(), int(port_text)))
    return result


def _validate(config: Config) -> None:
    if config.strategy not in VALID_STRATEGIES:
        raise ValueError(
            f"Estrategia inválida '{config.strategy}'. Use una de {VALID_STRATEGIES}"
        )
    if not config.backends:
        raise ValueError("Debe configurar al menos un servidor de aplicación")
    ids = set()
    for backend in config.backends:
        if backend.id in ids:
            raise ValueError(f"Backend duplicado: {backend.id}")
        ids.add(backend.id)
        if not (1 <= backend.port <= 65535):
            raise ValueError(f"Puerto inválido para {backend.id}: {backend.port}")
