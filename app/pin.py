"""PIN del dueño (opcional, apagado de fábrica).

Cuando está puesto, en la computadora piden el PIN: Productos, Reportes, Ajustes,
los datos del negocio y cancelar una venta. Vender, cobrar, crédito, entrada de
mercancía y cierre de caja siguen libres para quien atienda.

El PIN no se guarda tal cual: se guarda una "huella" (scrypt con sal) de la que no se
puede sacar el PIN. Tras 5 intentos fallidos se espera 5 minutos. Al entrar, el
navegador recibe un pase que dura mientras se use (se cierra solo tras 10 minutos quieto).
"""

from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from pathlib import Path

from tienda.nucleo import ajustes

COOKIE = "pase_dueno"
MINUTOS_QUIETO = 10
INTENTOS = 5
ESPERA_S = 300

# Lo que pide PIN. Las páginas muestran la pantalla del PIN; las APIs contestan 401.
PAGINAS = ("/productos", "/reportes", "/ajustes", "/bienvenida")
_APIS = re.compile(
    r"^/api/(reportes|compras|ajustes)(/|$)"
    r"|^/api/inventario/"                    # ver o cambiar un producto (precio, costo, quitar)
    r"|^/api/ventas/[^/]+/cancelar$"
    r"|^/api/solicitudes/atender$"
)
_APIS_LIBRES = re.compile(r"^/api/ajustes/(pin/entrar|avisos)$")
_SOLO_ESCRITURA = ("/api/negocio",)  # leerlo es libre (lo usan todas las pantallas); cambiarlo no


def _huella(pin: str, sal: bytes) -> str:
    return hashlib.scrypt(pin.encode(), salt=sal, n=2**14, r=8, p=1).hex()


def pin_valido(pin: str) -> bool:
    return bool(re.fullmatch(r"\d{4,8}", pin))


class Candado:
    def __init__(self, carpeta_datos: Path) -> None:
        self.carpeta = carpeta_datos
        self._pases: dict[str, float] = {}
        self._fallos: list[float] = []
        self._candado = threading.Lock()

    @property
    def puesto(self) -> bool:
        return isinstance(ajustes.leer(self.carpeta).get("pin"), dict)

    def poner(self, pin: str) -> None:
        if not pin_valido(pin):
            raise ValueError("El PIN debe tener de 4 a 8 números.")
        sal = secrets.token_bytes(16)
        ajustes.cambiar(self.carpeta, pin={"sal": sal.hex(), "huella": _huella(pin, sal)})
        with self._candado:
            self._pases.clear()

    def quitar(self) -> None:
        ajustes.cambiar(self.carpeta, pin=None)

    def comprobar(self, pin: str, ahora: float | None = None) -> str:
        """Regresa un pase nuevo, o lanza ValueError con el motivo."""
        ahora = ahora if ahora is not None else time.monotonic()
        with self._candado:
            self._fallos = [t for t in self._fallos if ahora - t < ESPERA_S]
            if len(self._fallos) >= INTENTOS:
                faltan = int(ESPERA_S - (ahora - self._fallos[0])) // 60 + 1
                raise ValueError(f"Demasiados intentos. Espera {faltan} min.")
        guardado = ajustes.leer(self.carpeta).get("pin")
        if not isinstance(guardado, dict):
            raise ValueError("No hay PIN puesto.")
        bueno = secrets.compare_digest(_huella(pin, bytes.fromhex(guardado["sal"])), guardado["huella"])
        with self._candado:
            if not bueno:
                self._fallos.append(ahora)
                raise ValueError("PIN incorrecto.")
            self._fallos.clear()
            pase = secrets.token_urlsafe(24)
            self._pases[pase] = ahora
            return pase

    def pase_vigente(self, pase: str | None, ahora: float | None = None) -> bool:
        if not self.puesto:
            return True
        if not pase:
            return False
        ahora = ahora if ahora is not None else time.monotonic()
        with self._candado:
            ultimo = self._pases.get(pase)
            if ultimo is None or ahora - ultimo > MINUTOS_QUIETO * 60:
                self._pases.pop(pase, None)
                return False
            self._pases[pase] = ahora
            return True

    def cerrar(self, pase: str | None) -> None:
        with self._candado:
            self._pases.pop(pase or "", None)


def protegida(metodo: str, ruta: str) -> str | None:
    """'pagina', 'api' o None si esa dirección no pide PIN."""
    if ruta in PAGINAS:
        return "pagina"
    if _APIS_LIBRES.match(ruta):
        return None
    if _APIS.match(ruta) or (metodo == "POST" and ruta in _SOLO_ESCRITURA) \
            or (metodo == "GET" and ruta == "/api/inventario"):  # la lista trae costos
        return "api"
    return None
