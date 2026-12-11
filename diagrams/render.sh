#!/usr/bin/env bash
# Render all architecture diagrams. Requires mmdc (mermaid-cli) and Edge/Chrome.
set -euo pipefail
cd "$(dirname "$0")/.."

MMDC="${MMDC:-mmdc}"
PUPPETEER="diagrams/puppeteer.json"
CONFIG="diagrams/mermaid-config.json"

shopt -s nullglob
files=(diagrams/src/*.mmd)
if [ ${#files[@]} -eq 0 ]; then
  echo "No .mmd files found" >&2
  exit 1
fi

for f in "${files[@]}"; do
  base="$(basename "$f" .mmd)"
  echo "→ $base"
  "$MMDC" -p "$PUPPETEER" -c "$CONFIG" -i "$f" -o "diagrams/svg/$base.svg" -b white -w 2200
  "$MMDC" -p "$PUPPETEER" -c "$CONFIG" -i "$f" -o "diagrams/png/$base.png" -b white -w 2200 -s 2
done

echo "Rendered ${#files[@]} diagrams."
