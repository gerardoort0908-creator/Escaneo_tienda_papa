#!/bin/bash
# Doble clic para abrir la tienda.
cd "$(dirname "$0")/programa" || exit 1
exec ./iniciar.command "$@"
