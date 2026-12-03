#!/usr/bin/env bash
# Ejecuta el cliente interactivo.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="${1:-${ORCH_HOST:-127.0.0.1}}"
PORT="${2:-${ORCH_PORT:-9000}}"

exec java -Dfile.encoding=UTF-8 -cp "$ROOT/client-java/out" BankClient "$HOST" "$PORT"
