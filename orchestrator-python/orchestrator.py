#!/usr/bin/env python3
"""Orquestador / balanceador de carga del sistema bancario distribuido.

Es el único punto de entrada que conoce el cliente. Elige un servidor de
aplicación con la estrategia configurada (por defecto least_connections),
reenvía la petición, devuelve la respuesta y registra métricas para la
sustentación. Si un nodo falla, reintenta con otro nodo sano.
"""
import json
import logging
import signal
import socket
import socketserver
import threading
import time
import uuid
from typing import Any, Dict, Optional

from backends import BackendManager
from config import Config
from metrics import Metrics, start_metrics_server

log = logging.getLogger("orchestrator")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def error_response(request_id: str, op: str, code: str, message: str) -> Dict[str, Any]:
    return {
        "version": "1.0",
        "request_id": _text(request_id),
        "op": _text(op).upper(),
        "status": "ERROR",
        "code": code,
        "message": message,
    }


def forward(backend, request: Dict[str, Any], config: Config):
    """Envía una petición al backend y devuelve (respuesta, latencia_ms)."""
    payload = (json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8")
    started = time.perf_counter()

    with socket.create_connection(
        (backend.host, backend.port), timeout=config.connect_timeout
    ) as sock:
        sock.settimeout(config.read_timeout)
        sock.sendall(payload)
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
            if len(data) > config.max_message:
                raise ValueError("respuesta del backend demasiado grande")

    latency_ms = (time.perf_counter() - started) * 1000.0
    if not data:
        raise ConnectionError("el backend cerró la conexión sin responder")

    line = data.split(b"\n", 1)[0]
    response = json.loads(line.decode("utf-8"))
    if not isinstance(response, dict):
        raise ValueError("la respuesta del backend no es un objeto JSON")
    return response, latency_ms


def route(
    request: Dict[str, Any], config: Config, manager: BackendManager, metrics: Metrics
) -> Dict[str, Any]:
    started = time.perf_counter()

    request_id = _text(request.get("request_id")).strip()
    if not request_id:
        request_id = str(uuid.uuid4())
    op = _text(request.get("op")).strip().upper()

    request["version"] = "1.0"
    request["request_id"] = request_id
    request["op"] = op
    request["forwarded_by"] = "orchestrator"

    if not op:
        response = error_response(
            request_id, op, "INVALID_REQUEST", "La petición no incluye 'op'"
        )
        response["orchestrator_ms"] = round(
            (time.perf_counter() - started) * 1000.0, 3
        )
        metrics.record(
            {
                "time": time.strftime("%H:%M:%S"),
                "request_id": request_id[:8],
                "op": "-",
                "backend": "-",
                "active": "-",
                "latency_ms": response["orchestrator_ms"],
                "status": "ERROR",
                "code": "INVALID_REQUEST",
                "attempts": 0,
            }
        )
        return response

    tried = set()
    failures = []
    max_attempts = max(1, len(manager.backends))

    for attempt in range(1, max_attempts + 1):
        backend = manager.choose(exclude=tried)
        if backend is None:
            break
        tried.add(backend.id)
        active_at_choice = manager.active_snapshot()
        attempt_started = time.perf_counter()

        try:
            response, latency_ms = forward(backend, request, config)
            manager.release(backend, True, latency_ms)

            status = _text(response.get("status")) or "ERROR"
            code = _text(response.get("code"))
            response.setdefault("server_id", backend.id)
            response["routed_to"] = backend.id
            response["route_attempts"] = attempt

            elapsed_ms = (time.perf_counter() - started) * 1000.0
            response["orchestrator_ms"] = round(elapsed_ms, 3)
            response["total_ms"] = round(elapsed_ms, 3)

            active_text = ", ".join(
                f"{key}={value}" for key, value in active_at_choice.items()
            )
            metrics.record(
                {
                    "time": time.strftime("%H:%M:%S"),
                    "request_id": request_id[:8],
                    "op": op,
                    "backend": backend.id,
                    "active": active_text,
                    "latency_ms": latency_ms,
                    "status": status,
                    "code": code,
                    "attempts": attempt,
                }
            )
            log.info(
                "rid=%s op=%s -> %s (activas: %s) %.2fms status=%s code=%s",
                request_id[:8],
                op,
                backend.id,
                active_text,
                latency_ms,
                status,
                code,
            )
            return response

        except Exception as exc:  # noqa: BLE001 - cualquier fallo de red permite failover
            latency_ms = (time.perf_counter() - attempt_started) * 1000.0
            manager.release(backend, False, latency_ms)
            reason = f"{type(exc).__name__}: {exc}"
            manager.mark_down(backend, reason)
            failures.append(f"{backend.id} ({reason})")
            log.warning(
                "rid=%s fallo en %s: %s. Probando el siguiente nodo...",
                request_id[:8],
                backend.id,
                reason,
            )

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    message = "No hay servidores de aplicación disponibles"
    if failures:
        message += " (" + "; ".join(failures) + ")"
    response = error_response(request_id, op, "NO_BACKENDS", message)
    response["orchestrator_ms"] = round(elapsed_ms, 3)
    response["total_ms"] = round(elapsed_ms, 3)
    response["route_attempts"] = len(tried)

    metrics.record(
        {
            "time": time.strftime("%H:%M:%S"),
            "request_id": request_id[:8],
            "op": op,
            "backend": "-",
            "active": "-",
            "latency_ms": elapsed_ms,
            "status": "ERROR",
            "code": "NO_BACKENDS",
            "attempts": len(tried),
        }
    )
    log.error("rid=%s op=%s sin backends disponibles", request_id[:8], op)
    return response


class OrchestratorHandler(socketserver.StreamRequestHandler):
    def setup(self) -> None:
        super().setup()
        try:
            self.request.settimeout(self.server.config.read_timeout + 5)
        except OSError:
            pass

    def handle(self) -> None:
        config: Config = self.server.config
        while True:
            try:
                line = self.rfile.readline(config.max_message + 1)
            except (OSError, TimeoutError):
                return
            if not line:
                return
            if len(line) > config.max_message:
                self._send(
                    error_response(
                        "", "", "INVALID_REQUEST", "Mensaje demasiado grande"
                    )
                )
                return
            if not line.strip():
                continue

            try:
                request = json.loads(line.decode("utf-8"))
                if not isinstance(request, dict):
                    raise ValueError("se esperaba un objeto JSON")
                response = route(
                    request, config, self.server.manager, self.server.metrics
                )
            except ValueError as exc:
                response = error_response(
                    "", "", "BAD_JSON", f"JSON inválido: {exc}"
                )
                self.server.metrics.record(
                    {
                        "time": time.strftime("%H:%M:%S"),
                        "request_id": "-",
                        "op": "-",
                        "backend": "-",
                        "active": "-",
                        "latency_ms": 0.0,
                        "status": "ERROR",
                        "code": "BAD_JSON",
                        "attempts": 0,
                    }
                )
            except Exception:
                log.exception("Error inesperado procesando una petición")
                response = error_response(
                    "", "", "ORCHESTRATOR_ERROR", "Error interno del orquestador"
                )

            if not self._send(response):
                return

    def _send(self, response: Dict[str, Any]) -> bool:
        try:
            payload = json.dumps(response, ensure_ascii=False) + "\n"
            self.wfile.write(payload.encode("utf-8"))
            self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, OSError):
            return False


class OrchestratorServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 256

    def __init__(self, address, handler, config, manager, metrics) -> None:
        self.config = config
        self.manager = manager
        self.metrics = metrics
        super().__init__(address, handler)


def main() -> None:
    config = Config.load()
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    log.info(
        "Iniciando orquestador | estrategia=%s | backends=%s",
        config.strategy,
        ", ".join(f"{b.id}={b.host}:{b.port}" for b in config.backends),
    )

    manager = BackendManager(
        config.backends,
        strategy=config.strategy,
        health_interval=config.health_interval,
        health_timeout=config.health_timeout,
        max_message=config.max_message,
        tie_slack=config.tie_slack,
    )
    manager.start()

    metrics = Metrics(manager)
    http_server = None
    try:
        http_server = start_metrics_server(
            config.metrics_host, config.metrics_port, metrics
        )
        log.info(
            "Panel de métricas en http://%s:%d/",
            config.metrics_host,
            config.metrics_port,
        )
    except OSError as exc:
        log.warning("No se pudo iniciar el panel de métricas: %s", exc)

    server = OrchestratorServer(
        (config.listen_host, config.listen_port),
        OrchestratorHandler,
        config,
        manager,
        metrics,
    )

    def shutdown(signum, _frame):
        log.info("Señal %s recibida; deteniendo orquestador...", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    log.info(
        "Orquestador escuchando en %s:%d",
        config.listen_host,
        config.listen_port,
    )
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        manager.stop()
        if http_server is not None:
            http_server.shutdown()
            http_server.server_close()
        log.info("Orquestador detenido")


if __name__ == "__main__":
    main()
