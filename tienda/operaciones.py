"""Hacer algo una sola vez aunque la pantalla lo pida dos veces.

Dueño de: operaciones.

Cada cobro (y cada abono, llegada de mercancía, retiro...) trae un número único que
inventa la pantalla. Lo que se hace y el número se guardan en la MISMA transacción:

    una_vez(bd, "a1b2c3d4", lambda: cobrar(...))

- Si es la primera vez, se hace y se guarda la respuesta.
- Si el número ya estaba, no se hace nada y se regresa la respuesta de la primera vez.
- Si algo falla a la mitad, no queda ni el cobro ni el número: se puede reintentar.

Sirve contra el doble clic, contra dos peticiones al mismo tiempo y contra un
reinicio del programa entre el cobro y la respuesta.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from .nucleo import reloj
from .nucleo.base_datos import BaseDatos


def una_vez(bd: BaseDatos, operacion: str | None, hacer: Callable[[], Any]) -> Any:
    """`hacer` debe regresar algo que se pueda guardar como JSON (dict, lista, número...)."""
    if not operacion:
        with bd.transaccion():
            return hacer()
    with bd.transaccion() as con:
        previa = con.execute("SELECT respuesta FROM operaciones WHERE operacion = ?", (operacion,)).fetchone()
        if previa is not None:
            return json.loads(previa[0])
        respuesta = hacer()
        con.execute("INSERT INTO operaciones (operacion, respuesta, cuando) VALUES (?, ?, ?)",
                    (operacion, json.dumps(respuesta, ensure_ascii=False), reloj.texto()))
    return respuesta
