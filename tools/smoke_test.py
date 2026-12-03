#!/usr/bin/env python3
"""Prueba funcional rápida contra el orquestador.

Cubre autenticación, saldo, consignación, retiro, fondos insuficientes,
idempotencia por request_id, conflicto de request_id, montos inválidos,
sesión compartida entre nodos y cierre de sesión.

Uso:
    python tools/smoke_test.py --password 5678

La cuenta de prueba por defecto es 1004 (Carlos Pérez) y el script la deja
con saldo 0.00 al finalizar.
"""
import argparse
import json
import socket
import sys
import uuid
from decimal import Decimal

HOST = "127.0.0.1"
PORT = 9000
ACCOUNT = "1004"


def send(host, port, payload, timeout=30.0):
    with socket.create_connection((host, port), timeout=5.0) as sock:
        sock.settimeout(timeout)
        sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
            if len(data) > 1_000_000:
                raise RuntimeError("respuesta demasiado grande")
    if not data:
        raise RuntimeError("el servidor cerró la conexión sin responder")
    return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))


def call(op, request_id=None, **fields):
    payload = {
        "version": "1.0",
        "request_id": request_id or str(uuid.uuid4()),
        "op": op,
    }
    payload.update(fields)
    return send(HOST, PORT, payload)


def main():
    global HOST, PORT
    parser = argparse.ArgumentParser(description="Prueba funcional del sistema bancario")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--account", default=ACCOUNT)
    parser.add_argument("--password", default=None)
    args = parser.parse_args()

    HOST, PORT = args.host, args.port
    password = args.password or "5678"

    checks = []
    servers = []

    def check(label, condition, detail=""):
        checks.append((label, bool(condition), detail))
        print(f" [{'PASS' if condition else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))

    print("=" * 66)
    print("   PRUEBA FUNCIONAL - SISTEMA BANCARIO DISTRIBUIDO")
    print("=" * 66)
    print(f" Orquestador: {HOST}:{PORT} | Cuenta: {args.account}")
    print("=" * 66)

    # 1) Credenciales inválidas
    bad = call("LOGIN", account=args.account, password=password + "x")
    check("Rechaza contraseña incorrecta", bad.get("code") == "AUTH_FAILED", bad.get("code", ""))

    # 2) Login correcto
    login = call("LOGIN", account=args.account, password=password)
    check("Login correcto", login.get("status") == "OK", login.get("code", ""))
    if login.get("status") != "OK":
        print("\nNo se puede continuar sin sesión.")
        return 1
    token = login["token"]
    servers.append(login.get("server_id"))

    # 3) Saldo inicial
    balance = call("BALANCE", token=token, account=args.account)
    initial = Decimal(str(balance.get("balance")))
    check("Consulta de saldo", balance.get("status") == "OK", str(initial))
    check("La cuenta 1004 inicia en 0.00", initial == Decimal("0.00"), str(initial))
    servers.append(balance.get("server_id"))

    # 4) Retiro sin fondos
    withdraw = call("WITHDRAW", token=token, account=args.account, amount=10.00)
    check(
        "Rechaza retiro sin fondos",
        withdraw.get("code") == "INSUFFICIENT_FUNDS",
        withdraw.get("code", ""),
    )
    check(
        "El saldo no cambia tras el rechazo",
        Decimal(str(withdraw.get("balance", -1))) == Decimal("0.00"),
        str(withdraw.get("balance")),
    )
    servers.append(withdraw.get("server_id"))

    # 5) Consignación e idempotencia
    rid = str(uuid.uuid4())
    deposit = call(
        "DEPOSIT", request_id=rid, token=token, account=args.account, amount=100.00
    )
    check("Consignación exitosa", deposit.get("status") == "OK", deposit.get("code", ""))
    check(
        "Saldo después de consignar",
        Decimal(str(deposit.get("balance"))) == Decimal("100.00"),
        str(deposit.get("balance")),
    )
    servers.append(deposit.get("server_id"))

    duplicate = call(
        "DEPOSIT", request_id=rid, token=token, account=args.account, amount=100.00
    )
    check(
        "Reintento idempotente no duplica el dinero",
        duplicate.get("status") == "OK"
        and duplicate.get("duplicate") is True
        and Decimal(str(duplicate.get("balance"))) == Decimal("100.00"),
        f"duplicate={duplicate.get('duplicate')} saldo={duplicate.get('balance')}",
    )
    servers.append(duplicate.get("server_id"))

    conflict = call(
        "DEPOSIT", request_id=rid, token=token, account=args.account, amount=50.00
    )
    check(
        "Rechaza request_id reutilizado con otro monto",
        conflict.get("code") == "REQUEST_ID_CONFLICT",
        conflict.get("code", ""),
    )

    # 6) Retiro válido
    withdraw2 = call("WITHDRAW", token=token, account=args.account, amount=40.25)
    check("Retiro con fondos suficientes", withdraw2.get("status") == "OK", withdraw2.get("code", ""))
    check(
        "Saldo después del retiro",
        Decimal(str(withdraw2.get("balance"))) == Decimal("59.75"),
        str(withdraw2.get("balance")),
    )
    servers.append(withdraw2.get("server_id"))

    # 7) Validaciones
    for amount, label in ((0, "cero"), (-5, "negativo"), (1.999, "tres decimales")):
        invalid = call("WITHDRAW", token=token, account=args.account, amount=amount)
        check(
            f"Rechaza monto {label}",
            invalid.get("code") == "INVALID_AMOUNT",
            invalid.get("code", ""),
        )

    mismatch = call("BALANCE", token=token, account="1001")
    check(
        "Rechaza consultar otra cuenta con el token",
        mismatch.get("code") == "AUTH_MISMATCH",
        mismatch.get("code", ""),
    )

    # 8) Logout y sesión invalidada
    logout = call("LOGOUT", token=token)
    check("Cierre de sesión", logout.get("status") == "OK", logout.get("code", ""))
    after = call("BALANCE", token=token, account=args.account)
    check(
        "El token deja de ser válido tras logout",
        after.get("code") == "AUTH_REQUIRED",
        after.get("code", ""),
    )

    # 9) Restaurar la cuenta a 0.00
    login2 = call("LOGIN", account=args.account, password=password)
    if login2.get("status") == "OK":
        restore = call(
            "WITHDRAW",
            token=login2["token"],
            account=args.account,
            amount=59.75,
        )
        check(
            "Cuenta restaurada a 0.00",
            Decimal(str(restore.get("balance", -1))) == Decimal("0.00"),
            str(restore.get("balance")),
        )
        call("LOGOUT", token=login2["token"])

    used = sorted({server for server in servers if server})
    check("Se usaron ambos servidores de aplicación", len(used) >= 2, ", ".join(used))

    failed = [label for label, ok, _ in checks if not ok]
    print("\n" + "=" * 66)
    if failed:
        print(f" RESULTADO: {len(failed)} verificación(es) fallaron")
        for label in failed:
            print(f"   - {label}")
        print("=" * 66)
        return 1
    print(f" RESULTADO: {len(checks)} verificaciones correctas")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    sys.exit(main())
