#!/usr/bin/env bash
# Ejecuta el orquestador. Configuración por variables de entorno.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export ORCH_LISTEN_HOST="${ORCH_LISTEN_HOST:-0.0.0.0}"
export ORCH_LISTEN_PORT="${ORCH_LISTEN_PORT:-9000}"
export ORCH_METRICS_HOST="${ORCH_METRICS_HOST:-0.0.0.0}"
export ORCH_METRICS_PORT="${ORCH_METRICS_PORT:-8080}"
export ORCH_STRATEGY="${ORCH_STRATEGY:-least_connections}"
export ORCH_BACKENDS="${ORCH_BACKENDS:-app-java=127.0.0.1:9100,app-python=127.0.0.1:9101}"

exec python3 orchestrator-python/orchestrator.py
