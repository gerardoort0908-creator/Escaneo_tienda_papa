"""Abrir la tienda sola al prender la computadora (Windows).

Pone un archivo "Tienda.bat" en la carpeta Inicio de Windows del usuario; quitarlo
lo desactiva. No toca el registro de Windows ni necesita permisos de administrador.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parent.parent
NOMBRE = "Tienda.bat"


def carpeta_inicio() -> Path | None:
    appdata = os.environ.get("APPDATA")
    if sys.platform != "win32" or not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def disponible() -> bool:
    return carpeta_inicio() is not None


def contenido(programa: Path = PROGRAMA) -> str:
    # chcp 65001: el archivo va en UTF-8 para que carpetas con acentos ("papá") funcionen.
    return ("@echo off\r\nchcp 65001 >nul\r\n"
            "REM Abre la tienda al prender la computadora. Se quita desde Ajustes del programa.\r\n"
            f'cd /d "{programa}"\r\n'
            'start "Tienda" /min iniciar.bat\r\n')


def activo(carpeta: Path | None = None) -> bool:
    carpeta = carpeta or carpeta_inicio()
    return bool(carpeta) and (carpeta / NOMBRE).exists()


def poner(encender: bool, carpeta: Path | None = None, programa: Path = PROGRAMA) -> None:
    carpeta = carpeta or carpeta_inicio()
    if carpeta is None:
        raise OSError("Solo en Windows")
    archivo = carpeta / NOMBRE
    if encender:
        carpeta.mkdir(parents=True, exist_ok=True)
        archivo.write_bytes(contenido(programa).encode("utf-8"))
    else:
        archivo.unlink(missing_ok=True)
