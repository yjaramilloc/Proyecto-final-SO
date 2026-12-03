"""Estado de los backends, selección y health checks."""
import json
import logging
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional, Set

log = logging.getLogger("orchestrator.backends")


@dataclass
class Backend:
    id: str
    host: str
    port: int
    healthy: bool = False
    active: int = 0
    total: int = 0
    errors: int = 0
    last_latency_ms: float = 0.0
    last_checked: float = 0.0
    last_error: str = ""


class BackendManager:
    """Administra el estado compartido entre hilos de los servidores."""

    def __init__(
        self,
        backends: List,
        strategy: str = "least_connections",
        health_interval: float = 5.0,
        health_timeout: float = 2.0,
        max_message: int = 65536,
        tie_slack: int = 1,
    ) -> None:
        self._backends = [Backend(b.id, b.host, b.port) for b in backends]
        self._lock = threading.Lock()
        self._strategy = strategy
        self._rr = 0
        self._tie_slack = max(0, int(tie_slack))
        self._health_interval = max(1.0, health_interval)
        self._health_timeout = max(0.5, health_timeout)
        self._max_message = max_message
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------
    # Selección
    # ------------------------------------------------------------------

    @property
    def backends(self) -> List[Backend]:
        return list(self._backends)

    def choose(self, exclude: Optional[Set[str]] = None) -> Optional[Backend]:
        """Elige un backend sano. Incrementa su contador de conexiones activas."""
        exclude = exclude or set()
        with self._lock:
            healthy = [
                backend
                for backend in self._backends
                if backend.healthy and backend.id not in exclude
            ]
            if not healthy:
                return None

            if self._strategy == "round_robin":
                backend = healthy[self._rr % len(healthy)]
                self._rr += 1
            else:
                # least_connections con histéresis: si las cargas difieren en
                # 1 conexión o menos se considera un empate y se alterna con
                # round-robin. Así un nodo algo más rápido no monopoliza todo
                # el tráfico; con una diferencia real (>= 2) se elige el menos
                # cargado.
                minimum = min(backend.active for backend in healthy)
                candidates = [
                    backend
                    for backend in healthy
                    if backend.active <= minimum + self._tie_slack
                ]
                backend = candidates[self._rr % len(candidates)]
                self._rr += 1

            backend.active += 1
            return backend

    def release(self, backend: Backend, success: bool, latency_ms: float) -> None:
        with self._lock:
            backend.active = max(0, backend.active - 1)
            backend.total += 1
            backend.last_latency_ms = round(latency_ms, 3)
            if not success:
                backend.errors += 1

    def mark_down(self, backend: Backend, reason: str) -> None:
        with self._lock:
            changed = backend.healthy
            backend.healthy = False
            backend.last_checked = time.time()
            backend.last_error = reason
        if changed:
            log.warning("Backend %s marcado como NO DISPONIBLE: %s", backend.id, reason)

    def active_snapshot(self) -> Dict[str, int]:
        with self._lock:
            return {backend.id: backend.active for backend in self._backends}

    def snapshot(self) -> Dict:
        with self._lock:
            backends = [
                {
                    "id": backend.id,
                    "host": backend.host,
                    "port": backend.port,
                    "healthy": backend.healthy,
                    "active": backend.active,
                    "total": backend.total,
                    "errors": backend.errors,
                    "last_latency_ms": backend.last_latency_ms,
                    "last_checked": backend.last_checked,
                    "last_error": backend.last_error,
                }
                for backend in self._backends
            ]
            return {
                "strategy": self._strategy,
                "total_active": sum(backend.active for backend in self._backends),
                "backends": backends,
            }

    # ------------------------------------------------------------------
    # Health checks
    # ------------------------------------------------------------------

    def check_one(self, backend: Backend):
        started = time.perf_counter()
        request = {
            "version": "1.0",
            "request_id": str(uuid.uuid4()),
            "op": "HEALTH",
        }
        try:
            with socket.create_connection(
                (backend.host, backend.port), timeout=self._health_timeout
            ) as sock:
                sock.settimeout(self._health_timeout)
                sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
                data = b""
                while b"\n" not in data:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                    if len(data) > self._max_message:
                        raise ValueError("respuesta de health demasiado grande")
            if not data:
                raise ConnectionError("respuesta vacía")
            response = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
            healthy = (
                isinstance(response, dict)
                and response.get("status") == "OK"
                and response.get("db") == "OK"
            )
            detail = "OK" if healthy else str(response.get("message", "health fallido"))
            latency = (time.perf_counter() - started) * 1000.0
            return healthy, latency, detail
        except Exception as exc:  # noqa: BLE001 - el detalle se muestra en el panel
            latency = (time.perf_counter() - started) * 1000.0
            return False, latency, f"{type(exc).__name__}: {exc}"

    def _set_health(
        self, backend: Backend, healthy: bool, latency: float, detail: str
    ) -> None:
        with self._lock:
            previous = backend.healthy
            backend.healthy = healthy
            backend.last_latency_ms = round(latency, 3)
            backend.last_checked = time.time()
            backend.last_error = "" if healthy else detail
        if previous != healthy:
            if healthy:
                log.info("Backend %s DISPONIBLE (%0.1f ms)", backend.id, latency)
            else:
                log.warning("Backend %s NO DISPONIBLE: %s", backend.id, detail)

    def check_all_once(self) -> None:
        for backend in self._backends:
            healthy, latency, detail = self.check_one(backend)
            self._set_health(backend, healthy, latency, detail)

    def start(self) -> None:
        self.check_all_once()
        self._thread = threading.Thread(
            target=self._health_loop, name="health-check", daemon=True
        )
        self._thread.start()

    def _health_loop(self) -> None:
        while not self._stop.wait(self._health_interval):
            self.check_all_once()

    def stop(self) -> None:
        self._stop.set()
