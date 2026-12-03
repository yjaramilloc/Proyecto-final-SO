#!/usr/bin/env python3
"""Prueba de carga: N peticiones simultáneas contra el orquestador.

Muestra cuántas atendió cada servidor de aplicación. No requiere Java.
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


def login(host, port, account, password):
    response = send(
        host,
        port,
        {
            "version": "1.0",
            "request_id": str(uuid.uuid4()),
            "op": "LOGIN",
            "account": account,
            "password": password,
        },
    )
    if response.get("status") != "OK":
        raise RuntimeError(
            f"Login fallido: {response.get('code')} - {response.get('message')}"
        )
    return response


def worker(barrier, host, port, token, account, operation, amount):
    barrier.wait()
    payload = {
        "version": "1.0",
        "request_id": str(uuid.uuid4()),
        "op": operation,
        "token": token,
        "account": account,
    }
    if amount is not None:
        payload["amount"] = amount

    started = time.perf_counter()
    try:
        response = send(host, port, payload)
        return {
            "ok": response.get("status") == "OK",
            "server": response.get("server_id") or response.get("routed_to") or "?",
            "code": response.get("code", ""),
            "ms": (time.perf_counter() - started) * 1000.0,
            "balance": response.get("balance"),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "server": "RED",
            "code": "NETWORK_ERROR",
            "error": f"{type(exc).__name__}: {exc}",
            "ms": (time.perf_counter() - started) * 1000.0,
            "balance": None,
        }


def percentile(sorted_values, pct):
    if not sorted_values:
        return 0.0
    index = max(0, min(len(sorted_values) - 1, int((pct / 100.0) * len(sorted_values) + 0.999999) - 1))
    return sorted_values[index]


def main():
    parser = argparse.ArgumentParser(description="Prueba de carga del sistema bancario")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--account", default="1001")
    parser.add_argument("--password", default=None)
    parser.add_argument(
        "--op", default="BALANCE", choices=["BALANCE", "DEPOSIT", "WITHDRAW"]
    )
    parser.add_argument("--amount", default="1.00")
    args = parser.parse_args()

    if not (1 <= args.count <= MAX_COUNT):
        print(f"--count debe estar entre 1 y {MAX_COUNT}")
        return 2

    password = args.password or getpass.getpass("Contraseña de la cuenta: ")

    print("=" * 62)
    print("   PRUEBA DE CARGA - SISTEMA BANCARIO DISTRIBUIDO")
    print("=" * 62)
    print(f" Orquestador: {args.host}:{args.port}")
    print(f" Peticiones simultáneas: {args.count} | Operación: {args.op}")
    print("=" * 62)

    try:
        session = login(args.host, args.port, args.account, password)
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudo iniciar sesión: {exc}")
        return 1

    token = session["token"]
    account = session["account"]
    print(f"Sesión iniciada: {account} - {session.get('holder_name', '')}")
    print(f"Saldo inicial: {session.get('balance')}")
    print(f"Lanzando {args.count} peticiones concurrentes...\n")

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
                args.amount if args.op != "BALANCE" else None,
            )
            for _ in range(args.count)
        ]
        results = [future.result() for future in futures]
    elapsed_ms = (time.perf_counter() - started) * 1000.0

    ok = [result for result in results if result["ok"]]
    errors = [result for result in results if not result["ok"]]
    latencies = sorted(result["ms"] for result in results)
    per_server = Counter(result["server"] for result in ok)
    error_codes = Counter(result["code"] for result in errors)

    print("================= RESULTADOS =================")
    print(f" Peticiones: {len(results)} | OK: {len(ok)} | Errores: {len(errors)}")
    print(
        f" Tiempo total: {elapsed_ms:.1f} ms | "
        f"Throughput: {len(results) * 1000.0 / elapsed_ms:.1f} req/s"
    )
    print(
        f" Latencia: min {latencies[0]:.2f} | "
        f"avg {sum(latencies) / len(latencies):.2f} | "
        f"p50 {percentile(latencies, 50):.2f} | "
        f"p95 {percentile(latencies, 95):.2f} | "
        f"max {latencies[-1]:.2f} ms"
    )
    print("\n Distribución por servidor de aplicación:")
    if not per_server:
        print("   (sin respuestas exitosas)")
    else:
        for server, count in per_server.most_common():
            print(f"   {server:<16} {count:4d}  ({count * 100.0 / len(ok):.1f}%)")

    if error_codes:
        print("\n Errores por código:")
        for code, count in error_codes.most_common():
            print(f"   {code:<20} {count:4d}")

    try:
        final = send(
            args.host,
            args.port,
            {
                "version": "1.0",
                "request_id": str(uuid.uuid4()),
                "op": "BALANCE",
                "token": token,
                "account": account,
            },
        )
        print(f"\n Saldo final: {final.get('balance')}")
    except Exception as exc:  # noqa: BLE001
        print(f"\n No se pudo consultar el saldo final: {exc}")

    print("==============================================")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
