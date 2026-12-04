#!/bin/bash
# Doble clic para practicar con productos de ejemplo (no toca lo real).
cd "$(dirname "$0")/programa" || exit 1
exec ./iniciar.command --ejemplo
