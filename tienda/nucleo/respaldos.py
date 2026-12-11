"""Respaldos de la base de datos.

Cada día se guarda una copia en datos/respaldos/diarios (se conservan las
últimas 30). Además, cada mes se guarda una copia completa (tienda-2026-11.sqlite) en datos/respaldos.
Se hace sola al abrir el programa si la del mes todavía no existe. Las copias no
se borran: el SAT pide conservar los registros 5 años.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

from . import registro
from .base_datos import BaseDatos
from .errores import ErrorTienda

_log = registro.obtener("respaldos")


class RespaldoDanado(ErrorTienda):
    """La copia salió mal; se borra y se avisa."""


def respaldar(bd: BaseDatos, carpeta: Path, nombre: str) -> Path:
    """Copia la base de datos, revisa que la copia esté sana y solo entonces la deja."""
    carpeta.mkdir(parents=True, exist_ok=True)
    final = carpeta / f"{nombre}.sqlite"
    temporal = carpeta / f".{nombre}.sqlite.tmp"
    temporal.unlink(missing_ok=True)
    try:
        bd.respaldar_en(temporal)
        if not copia_sana(temporal):
            raise RespaldoDanado("El respaldo salió dañado; se intentará de nuevo")
        os.replace(temporal, final)
    except Exception:
        temporal.unlink(missing_ok=True)
        _log.exception("Falló el respaldo %s", nombre)
        raise
    _log.info("Respaldo guardado: %s (%d KB)", final.name, final.stat().st_size // 1024)
    return final


def copia_sana(ruta: Path) -> bool:
    try:
        con = sqlite3.connect(ruta.resolve().as_uri() + "?mode=ro", uri=True)  # as_uri: rutas con espacios en Windows
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except sqlite3.Error:
        return False


def respaldo_mensual(bd: BaseDatos, carpeta: Path, hoy: date | None = None) -> Path | None:
    """Hace el respaldo del mes si falta. Devuelve la ruta nueva, o None si ya existía."""
    hoy = hoy or date.today()
    nombre = f"tienda-{hoy:%Y-%m}"
    if (carpeta / f"{nombre}.sqlite").exists():
        return None
    return respaldar(bd, carpeta, nombre)


DIARIOS_A_GUARDAR = 30


def respaldo_diario(bd: BaseDatos, carpeta: Path, hoy: date | None = None) -> Path | None:
    """Copia del día si falta; después borra las diarias más viejas que las últimas 30.
    Las mensuales nunca se borran."""
    hoy = hoy or date.today()
    diarios = carpeta / "diarios"
    nombre = f"tienda-{hoy:%Y-%m-%d}"
    nueva = None if (diarios / f"{nombre}.sqlite").exists() else respaldar(bd, diarios, nombre)
    for vieja in listar(diarios)[:-DIARIOS_A_GUARDAR]:
        vieja.unlink()
        _log.info("Respaldo diario viejo quitado: %s", vieja.name)
    return nueva


def respaldos_al_dia(bd: BaseDatos, carpeta: Path, hoy: date | None = None) -> None:
    """Hace los que falten (diario y mensual). Se llama al abrir y una vez al día.
    Si el del mes falta y el del día se acaba de hacer, el del mes es una copia de ese
    archivo (ya revisado): con años de ventas eso ahorra varios segundos."""
    hoy = hoy or date.today()
    diario = respaldo_diario(bd, carpeta, hoy)
    mensual = carpeta / f"tienda-{hoy:%Y-%m}.sqlite"
    if diario is not None and not mensual.exists():
        temporal = carpeta / f".{mensual.name}.tmp"
        try:
            shutil.copy2(diario, temporal)
            if copia_sana(temporal):
                os.replace(temporal, mensual)
                _log.info("Respaldo guardado: %s (copia del diario)", mensual.name)
        finally:
            temporal.unlink(missing_ok=True)
    respaldo_mensual(bd, carpeta, hoy)  # si la copia no salió, se hace completo


def listar(carpeta: Path) -> list[Path]:
    if not carpeta.exists():
        return []
    return sorted(carpeta.glob("tienda-*.sqlite"))


def vigilar(bd: BaseDatos, carpeta: Path, cada_s: float = 1800) -> threading.Event:
    """Si el programa se queda abierto varios días, el respaldo del día se hace igual:
    cada media hora revisa si ya hay uno de hoy. Regresa un aviso para detenerlo."""
    alto = threading.Event()

    def revisar() -> None:
        while not alto.wait(cada_s):
            try:
                respaldos_al_dia(bd, carpeta)
            except Exception:  # queda en respaldos.log; se reintenta en la siguiente vuelta
                pass
            from . import respaldo_externo  # aquí adentro: respaldo_externo usa este módulo

            respaldo_externo.copiar(carpeta.parent)  # nunca lanza error; si falla, lo deja anotado

    threading.Thread(target=revisar, name="respaldos", daemon=True).start()
    return alto


# ---------------------------------------------------------------- recuperar un respaldo

def describir(ruta: Path) -> dict:
    """Lo que trae un respaldo, para elegir cuál recuperar: ventas, productos y la última venta."""
    con = sqlite3.connect(ruta.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        ventas, ultima = con.execute("SELECT COUNT(*), MAX(cuando) FROM ventas").fetchone()
        productos = con.execute("SELECT COUNT(*) FROM productos WHERE activo = 1").fetchone()[0]
    finally:
        con.close()
    return {"archivo": ruta.name, "ventas": ventas, "ultima_venta": ultima, "productos": productos}


def recuperar(respaldo: Path, carpeta_datos: Path, archivo: str = "tienda.sqlite") -> Path:
    """Pone un respaldo en lugar de la base actual. El programa debe estar CERRADO.

    Nada se pierde: la base actual se guarda primero en datos/respaldos/antes-de-recuperar/
    (por si uno se equivocó de respaldo). Regresa dónde quedó guardada la base anterior."""
    if not copia_sana(respaldo):
        raise RespaldoDanado("Ese respaldo está dañado; elige otro")
    actual = carpeta_datos / archivo
    apartado = carpeta_datos / "respaldos" / "antes-de-recuperar" / f"tienda-{datetime.now():%Y-%m-%d-%H%M%S}"
    apartado.mkdir(parents=True, exist_ok=True)
    for extra in ("", "-wal", "-shm"):  # la base y sus dos archivos de trabajo, si existen
        origen = actual.with_name(actual.name + extra)
        if origen.exists():
            shutil.copy2(origen, apartado / origen.name)
    temporal = actual.with_name(f".{archivo}.recuperando")
    shutil.copy2(respaldo, temporal)
    try:
        for extra in ("-wal", "-shm"):
            actual.with_name(actual.name + extra).unlink(missing_ok=True)
        os.replace(temporal, actual)
    except OSError:  # en Windows: el programa sigue abierto y tiene el archivo tomado
        temporal.unlink(missing_ok=True)
        raise
    _log.warning("Se recuperó el respaldo %s; la base anterior quedó en %s", respaldo.name, apartado)
    return apartado
