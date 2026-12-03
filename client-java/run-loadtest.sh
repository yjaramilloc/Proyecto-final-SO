#!/usr/bin/env bash
# Ejecuta la prueba de carga.
# Uso: ./run-loadtest.sh [host] [puerto] [n] [BALANCE|DEPOSIT|WITHDRAW] [monto]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="${1:-${ORCH_HOST:-127.0.0.1}}"
PORT="${2:-${ORCH_PORT:-9000}}"
COUNT="${3:-50}"
OPERATION="${4:-BALANCE}"
AMOUNT="${5:-1.00}"

if [ "$OPERATION" = "BALANCE" ]; then
  exec java -Dfile.encoding=UTF-8 -cp "$ROOT/client-java/out" \
    LoadTest "$HOST" "$PORT" "$COUNT" "$OPERATION"
else
  exec java -Dfile.encoding=UTF-8 -cp "$ROOT/client-java/out" \
    LoadTest "$HOST" "$PORT" "$COUNT" "$OPERATION" "$AMOUNT"
fi
