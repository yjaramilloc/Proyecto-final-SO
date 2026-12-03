"""Pool de conexiones MySQL para el servidor Python."""
import logging
from contextlib import contextmanager
from queue import Empty, Queue

import pymysql
from pymysql.cursors import DictCursor

log = logging.getLogger(__name__)


class DbPool:
    """Cola de conexiones reutilizables.

    Cada conexión se usa por un solo hilo a la vez. Al devolverla se hace
    rollback y se restaura autocommit para que ninguna transacción quede
    abierta entre peticiones.
    """

    def __init__(self, settings) -> None:
        self.settings = settings
        self.size = max(1, settings.pool_size)
        self._queue: Queue = Queue(maxsize=self.size)
        try:
            for _ in range(self.size):
                self._queue.put(self._create())
        except Exception:
            self.close()
            raise
        log.info("Pool de base de datos listo (%d conexiones)", self.size)

    def _create(self):
        return pymysql.connect(
            host=self.settings.db_host,
            port=self.settings.db_port,
            user=self.settings.db_user,
            password=self.settings.db_password,
            database=self.settings.db_name,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=True,
            connect_timeout=max(1, self.settings.db_connect_timeout),
            read_timeout=15,
            write_timeout=15,
        )

    @contextmanager
    def connection(self):
        try:
            connection = self._queue.get(timeout=self.settings.db_connect_timeout)
        except Empty as exc:
            raise RuntimeError("Pool de conexiones agotado") from exc

        try:
            try:
                connection.ping(reconnect=True)
            except Exception:
                try:
                    connection.close()
                except Exception:
                    pass
                connection = self._create()
            yield connection
        finally:
            keep = True
            try:
                if connection.open:
                    connection.rollback()
                    connection.autocommit(True)
            except Exception:
                keep = False

            if not keep:
                try:
                    connection.close()
                except Exception:
                    pass
                try:
                    connection = self._create()
                except Exception:
                    log.exception("No se pudo reponer una conexión del pool")
                    connection = None

            if connection is not None:
                try:
                    self._queue.put_nowait(connection)
                except Exception:
                    try:
                        connection.close()
                    except Exception:
                        pass

    def close(self) -> None:
        while True:
            try:
                connection = self._queue.get_nowait()
            except Empty:
                break
            try:
                connection.close()
            except Exception:
                pass
