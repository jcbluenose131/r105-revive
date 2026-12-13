#!/usr/bin/env bash
# R105-Revive Studio launcher for macOS and Linux.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
    echo "[R105] Creating the virtual environment ..."
    python3 -m venv .venv
fi

.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -e ".[dev]"

echo "[R105] Starting the Web Studio on http://127.0.0.1:18950"
exec .venv/bin/r105 studio "$@"
