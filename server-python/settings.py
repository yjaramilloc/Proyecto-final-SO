"""Configuración del servidor Python, leída de variables de entorno."""
import os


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


class Settings:
    def __init__(self) -> None:
        self.listen_host = _env("LISTEN_HOST", "0.0.0.0")
        self.listen_port = _int("LISTEN_PORT", 9101)
        self.server_id = _env("SERVER_ID", "app-python-1")

        self.db_host = _env("DB_HOST", "127.0.0.1")
        self.db_port = _int("DB_PORT", 3306)
        self.db_name = _env("DB_NAME", "bank_db")
        self.db_user = _env("DB_USER", "bankapp")
        self.db_password = _env("DB_PASSWORD", "bankapp_pwd")

        self.threads = _int("THREADS", 32)
        self.pool_size = _int("POOL_SIZE", 10)
        self.session_minutes = _int("SESSION_MINUTES", 60)
        self.db_connect_timeout = _int("DB_CONNECT_TIMEOUT", 5)
        self.socket_timeout = _int("SOCKET_TIMEOUT", 30)
        self.max_message = _int("MAX_MESSAGE", 65536)
        self.artificial_delay_ms = _int("ARTIFICIAL_DELAY_MS", 0)
        self.log_level = _env("LOG_LEVEL", "INFO").upper()

    def describe(self) -> str:
        return (
            f"id={self.server_id} listen={self.listen_host}:{self.listen_port} "
            f"db={self.db_host}:{self.db_port}/{self.db_name} "
            f"threads={self.threads} pool={self.pool_size} "
            f"delay={self.artificial_delay_ms}ms"
        )
