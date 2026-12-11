"""Cuándo empezó la prueba del programa en esta tienda (lo usa app/licencia.py)."""

from __future__ import annotations

from datetime import datetime

from .nucleo import reloj
from .nucleo.base_datos import BaseDatos


def inicio_de_prueba(bd: BaseDatos, ahora: datetime) -> datetime:
    """La primera vez guarda 'ahora'; después siempre regresa esa misma fecha."""
    with bd.transaccion() as con:
        con.execute("INSERT OR IGNORE INTO licencia_prueba (id, desde) VALUES (1, ?)", (reloj.texto(ahora),))
        desde = con.execute("SELECT desde FROM licencia_prueba WHERE id = 1").fetchone()[0]
    return datetime.strptime(desde, reloj.FORMATO)
