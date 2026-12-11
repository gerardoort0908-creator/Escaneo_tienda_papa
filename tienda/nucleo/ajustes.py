"""Ajustes de esta computadora (datos/ajustes.json): a dónde copiar respaldos, PIN, licencia...

Se escribe completo y de golpe (archivo temporal + reemplazo) para que un apagón a la
mitad nunca deje el archivo a medias. Si está roto, se trata como vacío y se anota.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from . import registro

ARCHIVO = "ajustes.json"
_candado = threading.Lock()
_log = registro.obtener("ajustes")


def leer(carpeta_datos: Path) -> dict[str, Any]:
    ruta = carpeta_datos / ARCHIVO
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        _log.exception("ajustes.json no se pudo leer; se usan los de fábrica")
        return {}


def cambiar(carpeta_datos: Path, **valores: Any) -> dict[str, Any]:
    """Cambia solo las claves dadas (None borra la clave) y guarda. Regresa todo."""
    with _candado:
        datos = leer(carpeta_datos)
        for clave, valor in valores.items():
            if valor is None:
                datos.pop(clave, None)
            else:
                datos[clave] = valor
        carpeta_datos.mkdir(parents=True, exist_ok=True)
        temporal = carpeta_datos / f".{ARCHIVO}.tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporal, carpeta_datos / ARCHIVO)
        return datos
