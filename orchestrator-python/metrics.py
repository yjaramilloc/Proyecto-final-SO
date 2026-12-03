"""Panel HTTP de métricas para evidenciar el balanceo en la sustentación."""
import html
import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from string import Template


class Metrics:
    def __init__(self, manager) -> None:
        self.manager = manager
        self.started_at = time.time()
        self._lock = threading.Lock()
        self._total = 0
        self._ok = 0
        self._errors = 0
        self._recent = deque(maxlen=30)

    def record(self, decision) -> None:
        with self._lock:
            self._total += 1
            if decision.get("status") == "OK":
                self._ok += 1
            else:
                self._errors += 1
            self._recent.appendleft(decision)

    def snapshot(self):
        with self._lock:
            total = self._total
            ok = self._ok
            errors = self._errors
            recent = list(self._recent)
        backends = self.manager.snapshot()
        return {
            "uptime_s": round(time.time() - self.started_at, 1),
            "total_requests": total,
            "ok": ok,
            "errors": errors,
            "strategy": backends["strategy"],
            "total_active": backends["total_active"],
            "backends": backends["backends"],
            "recent": recent,
        }


PAGE = Template(
    """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="2">
<title>Orquestador - Sistema Bancario Distribuido</title>
<style>
  :root { color-scheme: dark; }
  body { font-family: "Segoe UI", Arial, sans-serif; margin: 0; padding: 24px;
         background: #0f172a; color: #e2e8f0; }
  h1 { margin: 0 0 4px 0; font-size: 24px; }
  .sub { color: #94a3b8; margin-bottom: 20px; }
  .cards { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 20px; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 10px;
          padding: 14px 18px; min-width: 150px; }
  .card .label { color: #94a3b8; font-size: 12px; text-transform: uppercase; }
  .card .value { font-size: 26px; font-weight: 700; margin-top: 4px; }
  table { width: 100%; border-collapse: collapse; background: #1e293b;
          border-radius: 10px; overflow: hidden; margin-bottom: 22px; }
  th, td { padding: 10px 12px; text-align: left; border-bottom: 1px solid #334155; }
  th { background: #273449; color: #cbd5e1; font-size: 12px;
       text-transform: uppercase; letter-spacing: .04em; }
  tr:last-child td { border-bottom: none; }
  .ok { color: #4ade80; font-weight: 700; }
  .bad { color: #f87171; font-weight: 700; }
  .muted { color: #94a3b8; }
  .pill { display: inline-block; padding: 2px 8px; border-radius: 999px;
          font-size: 12px; font-weight: 700; }
  .pill.ok { background: #14532d; color: #86efac; }
  .pill.bad { background: #7f1d1d; color: #fecaca; }
  code { color: #93c5fd; }
  .foot { color: #64748b; font-size: 12px; margin-top: 16px; }
</style>
</head>
<body>
  <h1>Orquestador - Balanceador de carga</h1>
  <div class="sub">Actualización automática cada 2 s &middot;
    Estrategia: <code>$strategy</code></div>

  <div class="cards">
    <div class="card"><div class="label">Peticiones totales</div><div class="value">$total</div></div>
    <div class="card"><div class="label">Exitosas</div><div class="value ok">$ok</div></div>
    <div class="card"><div class="label">Errores</div><div class="value bad">$errors</div></div>
    <div class="card"><div class="label">Conexiones activas</div><div class="value">$active</div></div>
    <div class="card"><div class="label">Uptime</div><div class="value">$uptime</div></div>
  </div>

  <h2>Servidores de aplicación</h2>
  <table>
    <thead><tr>
      <th>ID</th><th>Dirección</th><th>Estado</th><th>Activas</th>
      <th>Atendidas</th><th>Errores</th><th>Última latencia</th><th>Último chequeo</th>
    </tr></thead>
    <tbody>$backend_rows</tbody>
  </table>

  <h2>Últimas decisiones de enrutamiento</h2>
  <table>
    <thead><tr>
      <th>Hora</th><th>request_id</th><th>Operación</th><th>Enviado a</th>
      <th>Activas al elegir</th><th>Latencia</th><th>Resultado</th><th>Intentos</th>
    </tr></thead>
    <tbody>$recent_rows</tbody>
  </table>

  <div class="foot">GET <code>/metrics</code> (JSON) &middot; GET <code>/health</code></div>
</body>
</html>
"""
)


def _format_time(epoch) -> str:
    if not epoch:
        return "-"
    return time.strftime("%H:%M:%S", time.localtime(epoch))


def _backend_rows(backends) -> str:
    if not backends:
        return '<tr><td colspan="8" class="muted">Sin backends configurados</td></tr>'
    rows = []
    for backend in backends:
        healthy = bool(backend["healthy"])
        pill = (
            '<span class="pill ok">DISPONIBLE</span>'
            if healthy
            else '<span class="pill bad">CAÍDO</span>'
        )
        last_error = backend.get("last_error") or ""
        address = f'{backend["host"]}:{backend["port"]}'
        rows.append(
            "<tr>"
            f'<td><strong>{html.escape(str(backend["id"]))}</strong></td>'
            f"<td>{html.escape(address)}</td>"
            f"<td>{pill}</td>"
            f'<td>{backend["active"]}</td>'
            f'<td>{backend["total"]}</td>'
            f'<td>{backend["errors"]}</td>'
            f'<td>{backend["last_latency_ms"]:.2f} ms</td>'
            f'<td>{_format_time(backend["last_checked"])}'
            + (f'<br><span class="muted">{html.escape(last_error)}</span>' if last_error else "")
            + "</td>"
            "</tr>"
        )
    return "".join(rows)


def _recent_rows(recent) -> str:
    if not recent:
        return '<tr><td colspan="8" class="muted">Aún no hay peticiones</td></tr>'
    rows = []
    for item in recent:
        status = item.get("status", "")
        css = "ok" if status == "OK" else "bad"
        rows.append(
            "<tr>"
            f'<td>{html.escape(str(item.get("time", "")))}</td>'
            f'<td>{html.escape(str(item.get("request_id", "")))}</td>'
            f'<td>{html.escape(str(item.get("op", "")))}</td>'
            f'<td><strong>{html.escape(str(item.get("backend", "")))}</strong></td>'
            f'<td>{html.escape(str(item.get("active", "")))}</td>'
            f'<td>{float(item.get("latency_ms", 0)):.2f} ms</td>'
            f'<td><span class="{css}">{html.escape(status)} '
            f'{html.escape(str(item.get("code", "")))}</span></td>'
            f'<td>{item.get("attempts", 1)}</td>'
            "</tr>"
        )
    return "".join(rows)


def render_dashboard(snapshot) -> str:
    uptime = int(snapshot["uptime_s"])
    hours, remainder = divmod(uptime, 3600)
    minutes, seconds = divmod(remainder, 60)
    return PAGE.substitute(
        strategy=html.escape(snapshot["strategy"]),
        total=snapshot["total_requests"],
        ok=snapshot["ok"],
        errors=snapshot["errors"],
        active=snapshot["total_active"],
        uptime=f"{hours:02d}:{minutes:02d}:{seconds:02d}",
        backend_rows=_backend_rows(snapshot["backends"]),
        recent_rows=_recent_rows(snapshot["recent"]),
    )


class MetricsHandler(BaseHTTPRequestHandler):
    metrics: Metrics = None  # type: ignore[assignment]

    def do_GET(self) -> None:  # noqa: N802 - API de BaseHTTPRequestHandler
        path = self.path.split("?", 1)[0]
        if path == "/metrics":
            body = json.dumps(
                self.metrics.snapshot(), ensure_ascii=False, indent=2
            ).encode("utf-8")
            content_type = "application/json; charset=utf-8"
        elif path == "/health":
            body = b'{"status":"ok"}'
            content_type = "application/json; charset=utf-8"
        elif path in ("/", "/dashboard"):
            body = render_dashboard(self.metrics.snapshot()).encode("utf-8")
            content_type = "text/html; charset=utf-8"
        else:
            body = b'{"error":"not found"}'
            content_type = "application/json; charset=utf-8"
            self.send_response(404)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args) -> None:
        # Evita llenar la consola con cada refresco del panel.
        pass


def start_metrics_server(host: str, port: int, metrics: Metrics) -> ThreadingHTTPServer:
    handler = type("BoundMetricsHandler", (MetricsHandler,), {"metrics": metrics})
    server = ThreadingHTTPServer((host, port), handler)
    thread = threading.Thread(
        target=server.serve_forever, name="metrics-http", daemon=True
    )
    thread.start()
    return server
