"""La tienda: cimientos del punto de venta.

Módulos (cada uno escribe solo en sus tablas):
    productos  — productos, precios e inventario
    ventas     — cobrar, vender fiado, cancelar
    fiado      — clientes, cargos y abonos
    caja       — fondo, retiros y corte de caja
    reportes   — cuentas de solo lectura
El escáner del celular vive aparte, en la carpeta app/.
"""

from __future__ import annotations

import threading
from pathlib import Path

import sqlite3

from .nucleo import registro, respaldo_externo, respaldos
from .nucleo.base_datos import BaseDatos
from .nucleo.errores import ErrorTienda

ARCHIVO = "tienda.sqlite"


class BaseDanada(ErrorTienda):
    """El archivo de la base de datos está dañado (disco que falla, apagón en mal momento)."""


def sana(ruta: Path) -> bool:
    """Revisión rápida del archivo (PRAGMA quick_check): tarda menos de un segundo.
    Se abre normal (no "solo lectura"): tras un apagón SQLite necesita escribir para
    terminar de acomodar lo último que se guardó (el archivo -wal)."""
    try:
        con = sqlite3.connect(str(ruta), timeout=10)
        try:
            return con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except sqlite3.Error:
        return False


def abrir(carpeta_datos: Path) -> BaseDatos:
    """Arranque: revisión de salud, registros, base de datos al día y respaldos (del día y del mes) si faltan."""
    carpeta_datos.mkdir(parents=True, exist_ok=True)
    registro.configurar(carpeta_datos / "registros")
    if (carpeta_datos / ARCHIVO).exists() and not sana(carpeta_datos / ARCHIVO):
        registro.obtener("base_datos").error("La base de datos no pasó la revisión de salud")
        raise BaseDanada(
            "Los datos de la tienda están dañados (puede pasar si el disco falla o si se fue la luz en mal momento).\n\n"
            "No se perdió nada todavía. Cierra este aviso y abre «Recuperar un respaldo»: ahí eliges la copia "
            "más reciente y el programa vuelve a funcionar. Si necesitas ayuda, llama a quien instaló el programa.")
    bd = BaseDatos(carpeta_datos / ARCHIVO)
    bd.migrar()
    # Con años de ventas el respaldo tarda unos segundos (y la copia a la USB o la nube, más):
    # se hacen aparte para que el programa abra de inmediato. Se puede vender mientras tanto.
    bd.respaldos_al_abrir = threading.Thread(target=_respaldar, args=(bd, carpeta_datos),
                                             name="respaldos-al-abrir", daemon=True)
    bd.respaldos_al_abrir.start()
    return bd


def _respaldar(bd: BaseDatos, carpeta_datos: Path) -> None:
    try:
        respaldos.respaldos_al_dia(bd, carpeta_datos / "respaldos")
    except Exception:  # un respaldo fallido no debe impedir vender; queda en respaldos.log
        pass
    respaldo_externo.copiar(carpeta_datos)
