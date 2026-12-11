#!/bin/bash
# Doble clic para regresar los datos a un respaldo anterior (solo si algo salió mal).
cd "$(dirname "$0")/programa" || exit 1
if [ -x .venv/bin/python ]; then exec .venv/bin/python recuperar.py; else exec python3 recuperar.py; fi
