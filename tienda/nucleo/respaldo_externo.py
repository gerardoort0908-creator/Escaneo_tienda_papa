"""Copia de los respaldos FUERA de la computadora: una memoria USB o una carpeta de
Google Drive / OneDrive / Dropbox (que se sube sola a internet).

Si la computadora se descompone o se la roban, los respaldos que viven en ella se
pierden con ella. Por eso, cada vez que se hacen los respaldos del día, también se
copian a la carpeta elegida, dentro de una subcarpeta "Respaldos de la tienda":

    <destino>/Respaldos de la tienda/tienda-2026-12.sqlite        (mensuales: nunca se borran)
    <destino>/Respaldos de la tienda/diarios/tienda-2026-12-11.sqlite (últimos 30)

Cada copia se revisa (integridad) antes de dejarla. Si la USB no está puesta, no se
detiene nada: se anota y la pantalla avisa cuántos días lleva sin copiarse.
"""

from __future__ import annotations

import os
import shutil
import string
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from . import ajustes, registro, respaldos

SUBCARPETA = "Respaldos de la tienda"
DIAS_PARA_AVISAR = 2
_log = registro.obtener("respaldos")


def _ahora() -> datetime:
    return datetime.now().replace(microsecond=0)


def destino(carpeta_datos: Path) -> Path | None:
    valor = ajustes.leer(carpeta_datos).get("respaldo_externo")
    return Path(valor) if isinstance(valor, str) and valor else None


def probar_destino(ruta: Path) -> str | None:
    """None si se puede escribir ahí; si no, el motivo en palabras sencillas."""
    if not ruta.is_absolute():
        return "Escribe la carpeta completa (por ejemplo E:\\ o C:\\Users\\...\\OneDrive)."
    if not ruta.exists():
        return "Esa carpeta no existe o la memoria USB no está puesta."
    if not ruta.is_dir():
        return "Eso es un archivo, no una carpeta."
    prueba = ruta / f".prueba-tienda-{uuid.uuid4().hex[:8]}"
    try:
        prueba.write_bytes(b"ok")
        prueba.unlink()
    except OSError:
        return "No se puede guardar en esa carpeta (puede estar protegida o llena)."
    return None


def misma_computadora(ruta: Path, carpeta_datos: Path) -> bool:
    """¿El destino está dentro de la carpeta del programa? Entonces no sirve de respaldo."""
    try:
        ruta.resolve().relative_to(carpeta_datos.resolve().parent)
        return True
    except ValueError:
        return False


def elegir(carpeta_datos: Path, ruta: str | None) -> None:
    """Guarda el destino (None o "" lo quita). Lanza ValueError con el motivo si no sirve."""
    if not ruta:
        ajustes.cambiar(carpeta_datos, respaldo_externo=None, respaldo_externo_estado=None)
        _log.info("Copia fuera de la computadora: desactivada")
        return
    camino = Path(ruta.strip().strip('"'))
    motivo = probar_destino(camino)
    if motivo is None and misma_computadora(camino, carpeta_datos):
        motivo = "Esa carpeta es parte del programa. Elige una memoria USB o una carpeta de la nube."
    if motivo:
        raise ValueError(motivo)
    ajustes.cambiar(carpeta_datos, respaldo_externo=str(camino), respaldo_externo_estado=None)
    _log.info("Copia fuera de la computadora: %s", camino)


def _copiar_si_cambio(origen: Path, carpeta: Path) -> bool:
    """Copia origen a carpeta si falta o es distinta. La copia se revisa antes de dejarla."""
    final = carpeta / origen.name
    if final.exists() and final.stat().st_size == origen.stat().st_size \
            and final.stat().st_mtime >= origen.stat().st_mtime:
        return False
    carpeta.mkdir(parents=True, exist_ok=True)
    temporal = carpeta / f".{origen.name}.tmp"
    try:
        shutil.copy2(origen, temporal)
        if not respaldos.copia_sana(temporal):
            raise respaldos.RespaldoDanado(f"La copia de {origen.name} salió dañada")
        os.replace(temporal, final)
    finally:
        temporal.unlink(missing_ok=True)
    return True


def copiar(carpeta_datos: Path) -> dict:
    """Pasa los respaldos al destino. Nunca lanza error: lo anota y lo deja en el estado."""
    fuera = destino(carpeta_datos)
    if fuera is None:
        return estado(carpeta_datos)
    propios = carpeta_datos / "respaldos"
    meta = fuera / SUBCARPETA
    copiados = 0
    try:
        motivo = probar_destino(fuera)
        if motivo:
            raise OSError(motivo)
        for archivo in respaldos.listar(propios):
            copiados += _copiar_si_cambio(archivo, meta)
        for archivo in respaldos.listar(propios / "diarios")[-respaldos.DIARIOS_A_GUARDAR:]:
            copiados += _copiar_si_cambio(archivo, meta / "diarios")
        for vieja in respaldos.listar(meta / "diarios")[:-respaldos.DIARIOS_A_GUARDAR]:
            vieja.unlink()
    except Exception as e:  # noqa: BLE001 — la USB puede no estar; no debe detener la venta
        anterior = ajustes.leer(carpeta_datos).get("respaldo_externo_estado") or {}
        nuevo = {**anterior, "ultimo_error": _ahora().isoformat(), "error": _motivo(e)}
        ajustes.cambiar(carpeta_datos, respaldo_externo_estado=nuevo)
        _log.warning("No se pudo copiar fuera de la computadora: %s", e)
        return estado(carpeta_datos)
    ajustes.cambiar(carpeta_datos, respaldo_externo_estado={"ultimo_ok": _ahora().isoformat()})
    if copiados:
        _log.info("Copia fuera de la computadora: %d archivo(s) en %s", copiados, meta)
    return estado(carpeta_datos)


def _motivo(e: Exception) -> str:
    if isinstance(e, OSError) and e.args and isinstance(e.args[0], str) and len(e.args) == 1:
        return e.args[0]
    if isinstance(e, OSError) and getattr(e, "errno", None) == 28:
        return "La memoria o la carpeta está llena."
    if isinstance(e, respaldos.RespaldoDanado):
        return "La copia salió dañada; puede que la memoria USB esté fallando."
    return "No se pudo copiar. Revisa que la memoria USB esté puesta."


def estado(carpeta_datos: Path, ahora: datetime | None = None) -> dict:
    """Lo que la pantalla necesita: a dónde, cuándo fue la última vez y si hay que avisar."""
    ahora = ahora or _ahora()
    datos = ajustes.leer(carpeta_datos)
    fuera = datos.get("respaldo_externo")
    e = datos.get("respaldo_externo_estado") or {}
    ultimo_ok = _fecha(e.get("ultimo_ok"))
    if not fuera:
        alerta = "Los respaldos solo están en esta computadora. Elige una memoria USB o una carpeta de la nube."
    elif ultimo_ok is None or ahora - ultimo_ok > timedelta(days=DIAS_PARA_AVISAR):
        dias = (ahora - ultimo_ok).days if ultimo_ok else None
        cuando = f"desde hace {dias} días" if dias else "todavía"
        alerta = f"No se ha podido copiar el respaldo fuera de la computadora {cuando}. {e.get('error', '')}".strip()
    else:
        alerta = None
    return {
        "destino": fuera,
        "ultimo_ok": e.get("ultimo_ok"),
        "ultimo_error": e.get("ultimo_error"),
        "error": e.get("error"),
        "alerta": alerta,
    }


def _fecha(texto: object) -> datetime | None:
    try:
        return datetime.fromisoformat(texto) if isinstance(texto, str) else None
    except ValueError:
        return None


def sugerencias() -> list[dict[str, str]]:
    """Lugares donde probablemente quiera guardar: memorias USB y carpetas de la nube."""
    casa = Path.home()
    lista: list[dict[str, str]] = []

    def agregar(ruta: Path, que: str) -> None:
        if ruta.is_dir() and all(s["ruta"] != str(ruta) for s in lista):
            lista.append({"ruta": str(ruta), "que": que})

    for d in sorted(casa.glob("OneDrive*")):
        agregar(d, "OneDrive (se sube a internet)")
    agregar(casa / "Dropbox", "Dropbox (se sube a internet)")
    agregar(casa / "Google Drive", "Google Drive (se sube a internet)")
    for d in sorted((casa / "Library" / "CloudStorage").glob("*")) if sys.platform == "darwin" else []:
        agregar(d, "Nube (se sube a internet)")
    if sys.platform == "win32":
        for letra, tipo in _unidades_windows():
            raiz = Path(f"{letra}:\\")
            if tipo == "usb":
                agregar(raiz, f"Memoria USB ({letra}:)")
            for nombre in ("Mi unidad", "My Drive"):
                agregar(raiz / nombre, "Google Drive (se sube a internet)")
    elif sys.platform == "darwin":
        for d in sorted(Path("/Volumes").glob("*")):
            if not d.is_symlink():  # el disco principal aparece como enlace
                agregar(d, f"Memoria o disco ({d.name})")
    return lista


def _unidades_windows() -> list[tuple[str, str]]:
    import ctypes

    k = ctypes.windll.kernel32  # type: ignore[attr-defined]
    mascara = k.GetLogicalDrives()
    unidades = []
    for i, letra in enumerate(string.ascii_uppercase):
        if mascara >> i & 1 and letra != "C":
            tipo = k.GetDriveTypeW(f"{letra}:\\")
            unidades.append((letra, "usb" if tipo == 2 else "otro"))  # 2 = DRIVE_REMOVABLE
    return unidades
