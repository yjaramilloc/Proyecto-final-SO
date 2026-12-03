#!/usr/bin/env python3
"""Prueba de concurrencia y consistencia de saldos.

Lanza N retiros (o consignaciones) simultáneos sobre la misma cuenta y
verifica que:
  - El saldo final coincide exactamente con el esperado.
  - Nunca queda saldo negativo.
  - Los retiros que no caben en el saldo se rechazan con INSUFFICIENT_FUNDS.
  - Las peticiones se reparten entre los dos servidores de aplicación.

Uso típico (saldo inicial 1000, 120 retiros de 10 -> 100 OK y 20 rechazos):
  python tools/concurrency_test.py --count 120 --amount 10 --op WITHDRAW
"""
import argparse
import getpass
import json
import socket
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

MAX_COUNT = 500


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


def call(host, port, op, **fields):
    payload = {
        "version": "1.0",
        "request_id": str(uuid.uuid4()),
        "op": op,
    }
    payload.update(fields)
    return send(host, port, payload)


def worker(barrier, host, port, token, account, operation, amount):
    barrier.wait()
    started = time.perf_counter()
    try:
        response = call(
            host,
            port,
            operation,
            token=token,
            account=account,
            amount=amount,
        )
        return {
            "ok": response.get("status") == "OK",
            "code": response.get("code", ""),
            "server": response.get("server_id") or response.get("routed_to") or "?",
            "balance": response.get("balance"),
            "ms": (time.perf_counter() - started) * 1000.0,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "code": "NETWORK_ERROR",
            "server": "RED",
            "balance": None,
            "error": f"{type(exc).__name__}: {exc}",
            "ms": (time.perf_counter() - started) * 1000.0,
        }


def main():
    parser = argparse.ArgumentParser(description="Prueba de concurrencia bancaria")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--count", type=int, default=120)
    parser.add_argument("--amount", default="10.00")
    parser.add_argument("--op", default="WITHDRAW", choices=["WITHDRAW", "DEPOSIT"])
    parser.add_argument("--account", default="1001")
    parser.add_argument("--password", default=None)
    args = parser.parse_args()

    if not (1 <= args.count <= MAX_COUNT):
        print(f"--count debe estar entre 1 y {MAX_COUNT}")
        return 2

    try:
        amount = Decimal(str(args.amount))
    except Exception:  # noqa: BLE001
        print("Monto inválido")
        return 2
    if amount <= 0 or amount.as_tuple().exponent < -2:
        print("El monto debe ser positivo y tener máximo 2 decimales")
        return 2

    password = args.password or getpass.getpass("Contraseña de la cuenta: ")

    print("=" * 64)
    print("   PRUEBA DE CONCURRENCIA - CONSISTENCIA DE SALDOS")
    print("=" * 64)
    print(f" Orquestador: {args.host}:{args.port}")
    print(f" Operación: {args.op} x {args.count} de {amount} | Cuenta: {args.account}")
    print("=" * 64)

    try:
        session = call(
            args.host,
            args.port,
            "LOGIN",
            account=args.account,
            password=password,
        )
        if session.get("status") != "OK":
            print(f"Login fallido: {session.get('code')} - {session.get('message')}")
            return 1
        token = session["token"]
        account = session["account"]

        initial_response = call(
            args.host, args.port, "BALANCE", token=token, account=account
        )
        initial = Decimal(str(initial_response["balance"]))
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudo preparar la prueba: {exc}")
        return 1

    print(f"Saldo inicial: {initial}")
    print(f"Lanzando {args.count} operaciones simultáneas...\n")

    barrier = threading.Barrier(args.count)
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.count) as pool:
        futures = [
            pool.submit(
                worker,
                barrier,
                args.host,
                args.port,
                token,
                account,
                args.op,
                float(amount),
            )
            for _ in range(args.count)
        ]
        results = [future.result() for future in futures]
    elapsed_ms = (time.perf_counter() - started) * 1000.0

    ok = [result for result in results if result["ok"]]
    errors = [result for result in results if not result["ok"]]
    per_server = Counter(result["server"] for result in results)
    error_codes = Counter(result["code"] for result in errors)
    latencies = sorted(result["ms"] for result in results)

    try:
        final_response = call(
            args.host, args.port, "BALANCE", token=token, account=account
        )
        final = Decimal(str(final_response["balance"]))
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudo consultar el saldo final: {exc}")
        return 1

    if args.op == "WITHDRAW":
        expected_success = min(args.count, int(initial // amount))
        expected_final = initial - amount * expected_success
        expected_error = "INSUFFICIENT_FUNDS"
    else:
        expected_success = args.count
        expected_final = initial + amount * expected_success
        expected_error = None

    print("================= RESULTADOS =================")
    print(f" Tiempo total: {elapsed_ms:.1f} ms")
    print(
        f" Latencia: avg {sum(latencies) / len(latencies):.2f} ms | "
        f"max {latencies[-1]:.2f} ms"
    )
    print(f" Exitosas: {len(ok)} (esperadas: {expected_success})")
    print(f" Rechazadas: {len(errors)}")
    print(f" Saldo final: {final} (esperado: {expected_final})")
    print("\n Distribución por servidor (todas las peticiones):")
    for server, count in per_server.most_common():
        print(f"   {server:<16} {count:4d}")

    if error_codes:
        print("\n Códigos de error:")
        for code, count in error_codes.most_common():
            print(f"   {code:<20} {count:4d}")

    checks = []
    checks.append(("Saldo final exacto", final == expected_final))
    checks.append(("Nunca hay saldo negativo", final >= 0))
    checks.append(("Número de éxitos correcto", len(ok) == expected_success))
    if expected_error is not None:
        unexpected = {
            code: count
            for code, count in error_codes.items()
            if code not in (expected_error, "NETWORK_ERROR")
        }
        checks.append((f"Solo rechazos por {expected_error}", not unexpected))
    checks.append(
        (
            "Ambos servidores participaron",
            len([server for server in per_server if server not in ("RED", "?")]) >= 2,
        )
    )

    print("\n================= VERIFICACIÓN ================")
    all_ok = True
    for label, passed in checks:
        print(f" [{'PASS' if passed else 'FAIL'}] {label}")
        all_ok = all_ok and passed

    print("===============================================")
    if all_ok:
        print(" RESULTADO: CONSISTENCIA CORRECTA")
        print(" Para restaurar el saldo de demostración ejecute:")
        print("   database/reset_demo.sql")
        return 0

    print(" RESULTADO: REVISAR EL SISTEMA")
    return 1


if __name__ == "__main__":
    sys.exit(main())
