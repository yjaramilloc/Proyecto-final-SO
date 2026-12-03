#!/usr/bin/env bash
# Ejecuta el servidor Java. La configuración se toma de variables de entorno.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export LISTEN_HOST="${LISTEN_HOST:-0.0.0.0}"
export LISTEN_PORT="${LISTEN_PORT:-9100}"
export SERVER_ID="${SERVER_ID:-app-java-1}"
export DB_HOST="${DB_HOST:-127.0.0.1}"
export DB_PORT="${DB_PORT:-3306}"
export DB_NAME="${DB_NAME:-bank_db}"
export DB_USER="${DB_USER:-bankapp}"
export DB_PASSWORD="${DB_PASSWORD:-bankapp_pwd}"
export THREADS="${THREADS:-32}"
export POOL_SIZE="${POOL_SIZE:-10}"
export ARTIFICIAL_DELAY_MS="${ARTIFICIAL_DELAY_MS:-0}"

exec java -Dfile.encoding=UTF-8 \
  -cp "server-java/out:server-java/lib/mysql-connector-j-9.7.0.jar" \
  AppServer
