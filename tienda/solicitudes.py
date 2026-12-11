"""Módulo de Solicitudes: lo que la gente pide y no hay.

Dueño de: solicitudes, solicitudes_atendidas.

Sirve para decidir qué conviene comprar. Se anota:
- a mano, con el botón "Lo pidieron y no hay" (pantalla o celular), y
- solo, cuando se escanea o busca un producto registrado que está en ceros.
Lo que se pide varias veces se junta aunque se escriba distinto ("Pilas AAA" = "pilas aaa").
"""

from __future__ import annotations

import unicodedata
from datetime import datetime, timedelta

from .nucleo import registro, reloj
from .nucleo.base_datos import BaseDatos
from .nucleo.errores import DatoInvalido, NoEncontrado

_log = registro.obtener("solicitudes")

LARGO_NOMBRE = 80
ORIGENES = ("pantalla", "celular", "escaneo")
REPETIDO_MIN = 10  # el mismo producto escaneado varias veces en 10 minutos cuenta como una sola vez


def clave_de(nombre: str) -> str:
    """'  Pilas  AAA ' y 'pilás aaa' dan la misma clave: 'pilas aaa'."""
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", nombre) if unicodedata.category(c) != "Mn")
    return " ".join(sin_acentos.casefold().split())


def anotar(bd: BaseDatos, nombre: str, *, origen: str = "pantalla", producto_id: int | None = None) -> dict:
    """Anota que alguien lo pidió. Regresa cuántas veces lo han pedido (desde que se atendió por última vez)."""
    limpio = " ".join((nombre or "").split())
    if not limpio:
        raise DatoInvalido("Escribe qué te pidieron")
    if len(limpio) > LARGO_NOMBRE:
        raise DatoInvalido(f"El nombre es muy largo (máximo {LARGO_NOMBRE} letras)")
    if origen not in ORIGENES:
        raise DatoInvalido("Origen no válido")
    clave = clave_de(limpio)
    if not clave:
        raise DatoInvalido("Escribe qué te pidieron")
    with bd.transaccion() as con:
        if origen == "escaneo":
            hace_poco = reloj.texto(reloj.ahora() - timedelta(minutes=REPETIDO_MIN))
            if con.execute("SELECT 1 FROM solicitudes WHERE clave = ? AND cuando >= ?", (clave, hace_poco)).fetchone():
                return {"clave": clave, "nombre": limpio, "veces": _veces(con, clave), "nueva": False}
        con.execute("INSERT INTO solicitudes (clave, nombre, producto_id, origen, cuando) VALUES (?, ?, ?, ?, ?)",
                    (clave, limpio, producto_id, origen, reloj.texto()))
        veces = _veces(con, clave)
    _log.info("Lo pidieron y no hay: «%s» (%s), van %d", limpio, origen, veces)
    return {"clave": clave, "nombre": limpio, "veces": veces, "nueva": True}


def mas_solicitados(bd: BaseDatos, limite: int = 50, desde: str | None = None) -> list[dict]:
    """Lo que más piden y no hay, de lo más pedido a lo menos. Solo cuenta lo pedido
    después de la última vez que se marcó como atendido."""
    with bd.lectura() as con:
        filas = con.execute(
            """
            SELECT s.clave,
                   (SELECT nombre FROM solicitudes x WHERE x.clave = s.clave ORDER BY x.id DESC LIMIT 1) AS nombre,
                   MAX(s.producto_id) AS producto_id,
                   COUNT(*) AS veces, MIN(s.cuando) AS primera, MAX(s.cuando) AS ultima
            FROM solicitudes s
            WHERE s.cuando > COALESCE((SELECT MAX(a.cuando) FROM solicitudes_atendidas a WHERE a.clave = s.clave), '')
              AND (? IS NULL OR s.cuando >= ?)
            GROUP BY s.clave
            ORDER BY veces DESC, ultima DESC
            LIMIT ?
            """, (desde, desde, limite),
        ).fetchall()
    return [dict(f) for f in filas]


def atender(bd: BaseDatos, clave: str) -> None:
    """"Ya lo vendo": sale de la lista. Si lo vuelven a pedir y no hay, vuelve a aparecer."""
    clave = clave_de(clave or "")
    with bd.transaccion() as con:
        if not con.execute("SELECT 1 FROM solicitudes WHERE clave = ?", (clave,)).fetchone():
            raise NoEncontrado("Eso no está en la lista")
        ahora = reloj.texto()
        ultima = con.execute("SELECT MAX(cuando) FROM solicitudes WHERE clave = ?", (clave,)).fetchone()[0]
        if ultima and ultima >= ahora:  # pedido en este mismo segundo: que la marca quede después
            ahora = reloj.texto(datetime.strptime(ultima, reloj.FORMATO) + timedelta(seconds=1))
        con.execute("INSERT INTO solicitudes_atendidas (clave, cuando) VALUES (?, ?)", (clave, ahora))
    _log.info("Atendido (ya se vende): %s", clave)


def _veces(con, clave: str) -> int:
    return con.execute(
        "SELECT COUNT(*) FROM solicitudes WHERE clave = ? AND cuando >"
        " COALESCE((SELECT MAX(cuando) FROM solicitudes_atendidas WHERE clave = ?), '')", (clave, clave),
    ).fetchone()[0]
