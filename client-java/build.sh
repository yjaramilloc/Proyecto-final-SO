#!/usr/bin/env bash
# Compila el cliente Java.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/client-java/out"

rm -rf "$OUT"
mkdir -p "$OUT"
javac -encoding UTF-8 -d "$OUT" \
  "$ROOT"/common-java/*.java "$ROOT"/client-java/src/*.java

echo "Cliente compilado -> $OUT"
