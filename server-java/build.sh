#!/usr/bin/env bash
# Compila el servidor Java en Linux (Ubuntu/Debian).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIB="$ROOT/server-java/lib"
JAR="$LIB/mysql-connector-j-9.7.0.jar"
OUT="$ROOT/server-java/out"

mkdir -p "$LIB"
if [ ! -f "$JAR" ]; then
  echo "Descargando MySQL Connector/J 9.7.0..."
  curl -fsSL -o "$JAR" \
    "https://repo1.maven.org/maven2/com/mysql/mysql-connector-j/9.7.0/mysql-connector-j-9.7.0.jar"
fi

rm -rf "$OUT"
mkdir -p "$OUT"
javac -encoding UTF-8 -d "$OUT" -cp "$JAR" \
  "$ROOT"/common-java/*.java "$ROOT"/server-java/src/*.java

echo "Compilación OK -> $OUT"
