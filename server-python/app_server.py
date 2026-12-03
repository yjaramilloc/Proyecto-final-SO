"""Servidor de aplicaciones bancario en Python.

Implementa exactamente el mismo protocolo y las mismas garantías que el
servidor Java:

  - Autenticación con token compartido en la tabla sessions.
  - Operaciones monetarias dentro de una transacción.
  - SELECT ... FOR UPDATE para serializar el acceso a una cuenta.
  - Idempotencia mediante movements.request_id UNIQUE.
  - Reintento de deadlocks / lock wait timeouts.
"""
import hashlib
import hmac
import json
import logging
import signal
import socketserver
import threading
import time
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional

import pymysql

from db import DbPool
from settings import Settings

log = logging.getLogger("app-python")

VERSION = "1.0"
MAX_AMOUNT = Decimal("9999999999999.99")
CONNECTION_ERROR_CODES = {2002, 2003, 2006, 2013, 1045}


# ----------------------------------------------------------------------
# Utilidades de protocolo
# ----------------------------------------------------------------------

def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _trim(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _base(request: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "version": VERSION,
        "request_id": _text(request.get("request_id")),
        "op": _text(request.get("op")).upper(),
    }


def ok(request: Dict[str, Any], code: str, message: str, **extra: Any) -> Dict[str, Any]:
    response = _base(request)
    response.update(status="OK", code=code, message=message)
    response.update(extra)
    return response


def error(request: Dict[str, Any], code: str, message: str, **extra: Any) -> Dict[str, Any]:
    response = _base(request)
    response.update(status="ERROR", code=code, message=message)
    response.update(extra)
    return response


def error_for(request_id: str, op: str, code: str, message: str) -> Dict[str, Any]:
    return {
        "version": VERSION,
        "request_id": _text(request_id),
        "op": _text(op).upper(),
        "status": "ERROR",
        "code": code,
        "message": message,
    }


def normalize_amount(value: Any) -> Optional[Decimal]:
    """Monto positivo, finito y con máximo dos decimales."""
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    if amount.as_tuple().exponent < -2:
        try:
            quantized = amount.quantize(Decimal("0.01"))
        except InvalidOperation:
            return None
        if quantized != amount:
            return None
        amount = quantized
    else:
        try:
            amount = amount.quantize(Decimal("0.01"))
        except InvalidOperation:
            return None
    if amount > MAX_AMOUNT:
        return None
    return amount


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _session_account(connection, token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT account_number FROM sessions "
            "WHERE token = %s AND expires_at > NOW()",
            (token,),
        )
        row = cursor.fetchone()
        return row["account_number"] if row else None


# ----------------------------------------------------------------------
# Operaciones
# ----------------------------------------------------------------------

def handle_request(
    request: Dict[str, Any], settings: Settings, db: DbPool
) -> Dict[str, Any]:
    op = _text(request.get("op")).strip().upper()
    if op == "HEALTH":
        return _health(request, settings, db)
    if op == "LOGIN":
        return _login(request, settings, db)
    if op == "LOGOUT":
        return _logout(request, db)
    if op == "BALANCE":
        return _balance(request, db)
    if op == "DEPOSIT":
        return _movement(request, settings, db, deposit=True)
    if op == "WITHDRAW":
        return _movement(request, settings, db, deposit=False)
    return error(request, "INVALID_REQUEST", f"Operación desconocida: {op}")


def _health(request, settings: Settings, db: DbPool) -> Dict[str, Any]:
    try:
        with db.connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        return ok(
            request,
            "HEALTH_OK",
            "Servidor Python disponible",
            db="OK",
            server_id=settings.server_id,
            engine="python",
        )
    except Exception:
        log.exception("Health check: base de datos no disponible")
        return error(
            request,
            "DB_UNAVAILABLE",
            "Base de datos no disponible",
            db="ERROR",
            server_id=settings.server_id,
            engine="python",
        )


def _login(request, settings: Settings, db: DbPool) -> Dict[str, Any]:
    account = _trim(request.get("account"))
    password = request.get("password")
    if not account or password is None or str(password) == "":
        return error(
            request, "INVALID_REQUEST", "Cuenta y contraseña son obligatorias"
        )

    password = str(password)
    with db.connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT holder_name, password_salt, password_hash, balance "
                "FROM accounts WHERE account_number = %s",
                (account,),
            )
            row = cursor.fetchone()

        if not row:
            return error(request, "AUTH_FAILED", "Cuenta o contraseña incorrectos")

        expected = sha256_hex(row["password_salt"] + password)
        if not hmac.compare_digest(expected, row["password_hash"].lower()):
            return error(request, "AUTH_FAILED", "Cuenta o contraseña incorrectos")

        token = str(uuid.uuid4())
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM sessions "
                "WHERE account_number = %s AND expires_at <= NOW()",
                (account,),
            )
            cursor.execute(
                "INSERT INTO sessions (token, account_number, expires_at) "
                "VALUES (%s, %s, DATE_ADD(NOW(), INTERVAL %s MINUTE))",
                (token, account, settings.session_minutes),
            )

        return ok(
            request,
            "LOGIN_OK",
            "Sesión iniciada correctamente",
            account=account,
            holder_name=row["holder_name"],
            balance=float(row["balance"]),
            token=token,
            session_expires_in=settings.session_minutes * 60,
        )


def _logout(request, db: DbPool) -> Dict[str, Any]:
    token = _trim(request.get("token"))
    if token:
        with db.connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM sessions WHERE token = %s", (token,))
    return ok(request, "LOGOUT_OK", "Sesión cerrada")


def _balance(request, db: DbPool) -> Dict[str, Any]:
    token = _trim(request.get("token"))
    requested_account = _trim(request.get("account"))

    with db.connection() as connection:
        session_account = _session_account(connection, token)
        if session_account is None:
            return error(
                request,
                "AUTH_REQUIRED",
                "Sesión inválida o expirada. Inicie sesión de nuevo.",
            )
        if requested_account and requested_account != session_account:
            return error(
                request, "AUTH_MISMATCH", "La cuenta no corresponde a la sesión"
            )

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT holder_name, balance FROM accounts WHERE account_number = %s",
                (session_account,),
            )
            row = cursor.fetchone()
            if not row:
                return error(request, "ACCOUNT_NOT_FOUND", "La cuenta no existe")

        return ok(
            request,
            "BALANCE_OK",
            "Saldo consultado",
            account=session_account,
            holder_name=row["holder_name"],
            balance=float(row["balance"]),
        )


def _movement(
    request, settings: Settings, db: DbPool, deposit: bool
) -> Dict[str, Any]:
    request_id = _trim(request.get("request_id"))
    if not request_id or len(request_id) > 64:
        return error(
            request,
            "INVALID_REQUEST",
            "request_id obligatorio (máximo 64 caracteres)",
        )

    amount = normalize_amount(request.get("amount"))
    if amount is None:
        return error(
            request,
            "INVALID_AMOUNT",
            "El monto debe ser positivo y tener máximo 2 decimales",
        )

    token = _trim(request.get("token"))
    requested_account = _trim(request.get("account"))
    expected_type = "DEPOSIT" if deposit else "WITHDRAW"

    with db.connection() as connection:
        session_account = _session_account(connection, token)
        if session_account is None:
            return error(
                request,
                "AUTH_REQUIRED",
                "Sesión inválida o expirada. Inicie sesión de nuevo.",
            )
        if requested_account and requested_account != session_account:
            return error(
                request, "AUTH_MISMATCH", "La cuenta no corresponde a la sesión"
            )
        account = session_account

        last_error: Optional[Exception] = None
        for attempt in range(1, 4):
            try:
                connection.autocommit(False)
                with connection.cursor() as cursor:
                    # Idempotencia: si ya se registró este request_id, se
                    # devuelve el resultado anterior sin volver a mover dinero.
                    cursor.execute(
                        "SELECT account_number, type, amount, balance_after "
                        "FROM movements WHERE request_id = %s",
                        (request_id,),
                    )
                    existing = cursor.fetchone()
                    if existing:
                        connection.commit()
                        return _movement_from_row(
                            request, existing, account, amount, expected_type
                        )

                    cursor.execute(
                        "SELECT balance FROM accounts "
                        "WHERE account_number = %s FOR UPDATE",
                        (account,),
                    )
                    row = cursor.fetchone()
                    if not row:
                        connection.rollback()
                        return error(
                            request, "ACCOUNT_NOT_FOUND", "La cuenta no existe"
                        )

                    before = row["balance"]
                    after = before + amount if deposit else before - amount
                    if after < 0:
                        connection.rollback()
                        return error(
                            request,
                            "INSUFFICIENT_FUNDS",
                            "Fondos insuficientes",
                            account=account,
                            balance=float(before),
                        )

                    cursor.execute(
                        "UPDATE accounts SET balance = %s WHERE account_number = %s",
                        (after, account),
                    )
                    cursor.execute(
                        "INSERT INTO movements "
                        "(request_id, account_number, type, amount, "
                        " balance_before, balance_after, server_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (
                            request_id,
                            account,
                            expected_type,
                            amount,
                            before,
                            after,
                            settings.server_id,
                        ),
                    )
                connection.commit()

                return ok(
                    request,
                    "DEPOSIT_OK" if deposit else "WITHDRAW_OK",
                    "Consignación exitosa" if deposit else "Retiro exitoso",
                    account=account,
                    amount=float(amount),
                    balance=float(after),
                )

            except pymysql.err.IntegrityError as exc:
                connection.rollback()
                if exc.args and exc.args[0] == 1062:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT account_number, type, amount, balance_after "
                            "FROM movements WHERE request_id = %s",
                            (request_id,),
                        )
                        existing = cursor.fetchone()
                    if existing:
                        connection.commit()
                        return _movement_from_row(
                            request, existing, account, amount, expected_type
                        )
                last_error = exc
                break

            except pymysql.err.OperationalError as exc:
                connection.rollback()
                code = exc.args[0] if exc.args else None
                if code in (1213, 1205) and attempt < 3:
                    last_error = exc
                    time.sleep(0.03 * attempt)
                    continue
                raise

            finally:
                try:
                    connection.autocommit(True)
                except Exception:
                    pass

        if last_error is not None:
            raise last_error
        raise RuntimeError("No se pudo completar la operación")


def _movement_from_row(
    request,
    row,
    account: str,
    amount: Decimal,
    expected_type: str,
) -> Dict[str, Any]:
    stored_amount = Decimal(str(row["amount"]))
    if (
        row["account_number"] != account
        or row["type"] != expected_type
        or stored_amount != amount
    ):
        return error(
            request,
            "REQUEST_ID_CONFLICT",
            "request_id reutilizado con datos distintos",
        )

    return ok(
        request,
        "DEPOSIT_OK" if expected_type == "DEPOSIT" else "WITHDRAW_OK",
        "Operación ya registrada previamente (idempotencia)",
        account=row["account_number"],
        amount=float(stored_amount),
        balance=float(row["balance_after"]),
        duplicate=True,
    )


# ----------------------------------------------------------------------
# Servidor TCP
# ----------------------------------------------------------------------

class BankRequestHandler(socketserver.StreamRequestHandler):
    def setup(self) -> None:
        super().setup()
        try:
            self.request.settimeout(self.server.settings.socket_timeout)
        except OSError:
            pass

    def handle(self) -> None:
        settings: Settings = self.server.settings
        db: DbPool = self.server.db

        while True:
            try:
                line = self.rfile.readline(settings.max_message + 1)
            except (OSError, TimeoutError):
                return
            if not line:
                return
            if len(line) > settings.max_message:
                self._send(
                    error_for("", "", "INVALID_REQUEST", "Mensaje demasiado grande")
                )
                return
            if not line.strip():
                continue

            started = time.perf_counter()
            request_id = ""
            op = ""
            try:
                request = json.loads(line.decode("utf-8"))
                if not isinstance(request, dict):
                    raise ValueError("se esperaba un objeto JSON")
                request_id = _text(request.get("request_id"))
                op = _text(request.get("op"))

                if (
                    settings.artificial_delay_ms > 0
                    and op.upper() != "HEALTH"
                ):
                    time.sleep(settings.artificial_delay_ms / 1000.0)

                response = handle_request(request, settings, db)
            except ValueError as exc:
                response = error_for(
                    request_id, op, "INVALID_REQUEST", f"JSON inválido: {exc}"
                )
            except pymysql.err.OperationalError as exc:
                log.exception("Error de base de datos rid=%s op=%s", request_id, op)
                code = "DB_UNAVAILABLE" if (exc.args and exc.args[0] in CONNECTION_ERROR_CODES) else "INTERNAL_ERROR"
                response = error_for(
                    request_id,
                    op,
                    code,
                    "No se pudo completar la operación en la base de datos",
                )
            except Exception:
                log.exception("Error inesperado rid=%s op=%s", request_id, op)
                response = error_for(
                    request_id, op, "INTERNAL_ERROR", "Error interno del servidor"
                )

            if "server_id" not in response:
                response["server_id"] = settings.server_id

            elapsed_ms = (time.perf_counter() - started) * 1000.0
            response["processing_ms"] = round(elapsed_ms, 3)
            log.info(
                "rid=%s op=%s status=%s code=%s %.3fms",
                (request_id[:8] or "-"),
                op,
                response.get("status"),
                response.get("code"),
                elapsed_ms,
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


class ThreadedServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, address, handler, settings: Settings, db: DbPool) -> None:
        self.settings = settings
        self.db = db
        super().__init__(address, handler)


def main() -> None:
    settings = Settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    db = DbPool(settings)
    server = ThreadedServer(
        (settings.listen_host, settings.listen_port), BankRequestHandler, settings, db
    )

    def shutdown(signum, _frame):
        log.info("Señal %s recibida; deteniendo servidor...", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    log.info("Servidor %s (Python) escuchando en %s:%s | %s",
             settings.server_id, settings.listen_host, settings.listen_port,
             settings.describe())
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        db.close()
        log.info("Servidor detenido")


if __name__ == "__main__":
    main()
