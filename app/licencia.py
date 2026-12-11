"""Licencia por computadora, sin internet.

Cómo funciona, en simple:
- Cada computadora tiene un "número de equipo" (sale de un dato fijo de Windows/Mac).
- El vendedor del programa, con SU llave privada (que nunca viaja con el programa),
  firma una clave para ese número. El programa trae solo la llave PÚBLICA: puede
  comprobar que la firma es auténtica, pero no puede fabricar claves.
- Sin clave, el programa funciona completo durante los días de prueba. Al terminar,
  todo se puede consultar y respaldar, pero ya no deja registrar ventas nuevas en la
  computadora. NUNCA se borra ni se bloquea información, y las ventas que ya se hicieron
  en el celular siempre se reciben.

Clave: "TIENDA1.<datos en base64>.<firma en base64>"; los datos son JSON
{"equipo": "...", "negocio": "...", "emitida": "AAAA-MM-DD", "vence": null | "AAAA-MM-DD"}.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import platform
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from tienda.nucleo import ajustes

_log = logging.getLogger("tienda.licencia")

PREFIJO = "TIENDA1"
DIAS_DE_PRUEBA = 7
LLAVE_PUBLICA = Path(__file__).resolve().parent / "licencia_publica.pem"


# ---------------------------------------------------------------- número de equipo

def _dato_fijo_del_equipo() -> str:
    """Un identificador que Windows/Mac guardan desde que se instaló el sistema."""
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                return str(winreg.QueryValueEx(k, "MachineGuid")[0])
        if sys.platform == "darwin":
            salida = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                                    capture_output=True, text=True, timeout=5).stdout
            for linea in salida.splitlines():
                if "IOPlatformUUID" in linea:
                    return linea.split("=")[-1].strip().strip('"')
        for ruta in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            if Path(ruta).exists():
                return Path(ruta).read_text().strip()
    except Exception:  # noqa: BLE001 — sin el dato, se usa el nombre del equipo
        _log.exception("No se pudo leer el identificador del equipo")
    return platform.node()


def numero_de_equipo(dato: str | None = None) -> str:
    """Corto y fácil de dictar por teléfono: 'K7QD-2MXA-9PFR' (sin 0/O ni 1/I)."""
    crudo = hashlib.sha256(("tienda:" + (dato if dato is not None else _dato_fijo_del_equipo())).encode()).digest()
    alfabeto = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    n = int.from_bytes(crudo[:8], "big")
    letras = "".join(alfabeto[(n >> (5 * i)) & 31] for i in range(12))
    return "-".join(letras[i:i + 4] for i in range(0, 12, 4))


# ---------------------------------------------------------------- claves

def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


def _de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def armar_clave(datos: dict, firmar) -> str:
    """La usa la herramienta del vendedor (firmar = llave_privada.sign)."""
    cuerpo = json.dumps(datos, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    return f"{PREFIJO}.{_b64(cuerpo)}.{_b64(firmar(cuerpo))}"


class ClaveInvalida(ValueError):
    pass


def _llave_publica(ruta: Path) -> Ed25519PublicKey | None:
    try:
        llave = serialization.load_pem_public_key(ruta.read_bytes())
    except (OSError, ValueError):
        return None
    return llave if isinstance(llave, Ed25519PublicKey) else None


def leer_clave(clave: str, equipo: str, llave_publica: Path = LLAVE_PUBLICA, hoy: date | None = None) -> dict:
    """Comprueba la clave. Regresa sus datos o lanza ClaveInvalida con el motivo en palabras sencillas."""
    clave = "".join(clave.split())  # al copiarla de WhatsApp se cuelan espacios y saltos de línea
    partes = clave.split(".")
    if len(partes) != 3 or partes[0] != PREFIJO:
        raise ClaveInvalida("Esa no es una clave del programa. Cópiala completa, empieza con TIENDA1.")
    llave = _llave_publica(llave_publica)
    if llave is None:
        raise ClaveInvalida("A este programa le falta el archivo para comprobar claves. Pide ayuda a quien te lo vendió.")
    try:
        cuerpo, firma = _de_b64(partes[1]), _de_b64(partes[2])
        llave.verify(firma, cuerpo)
        datos = json.loads(cuerpo)
    except (InvalidSignature, ValueError):
        raise ClaveInvalida("La clave no es válida. Revisa que esté completa.") from None
    if not isinstance(datos, dict) or datos.get("equipo") != equipo:
        raise ClaveInvalida(f"Esa clave es de otra computadora. El número de esta es {equipo}.")
    vence = datos.get("vence")
    if vence and date.fromisoformat(vence) < (hoy or date.today()):
        raise ClaveInvalida(f"Esa clave venció el {vence}.")
    return datos


# ---------------------------------------------------------------- estado

@dataclass
class Estado:
    equipo: str
    activa: bool           # con clave válida
    negocio: str | None
    vence: str | None
    dias_restantes: int    # de prueba (o de la clave, si vence)
    puede_vender: bool
    aviso: str | None

    def json(self) -> dict:
        return self.__dict__.copy()


class Licencias:
    """Lee y guarda la licencia de esta computadora (en datos/ajustes.json)."""

    def __init__(self, carpeta_datos: Path, *, ejemplo: bool = False, equipo: str | None = None,
                 llave_publica: Path = LLAVE_PUBLICA, primer_registro=None) -> None:
        self.carpeta = carpeta_datos
        self.ejemplo = ejemplo
        self.equipo = equipo or numero_de_equipo()
        self.llave_publica = llave_publica
        self.primer_registro = primer_registro  # () -> datetime | None: la venta o producto más viejo

    def _inicio_de_prueba(self, ahora: datetime) -> datetime:
        datos = ajustes.leer(self.carpeta)
        inicio = _fecha(datos.get("prueba_desde"))
        if inicio is None:
            inicio = ahora
            ajustes.cambiar(self.carpeta, prueba_desde=ahora.isoformat(timespec="seconds"))
        # Si alguien borra ajustes.json para "reiniciar" la prueba, cuenta desde lo más viejo guardado.
        primero = self.primer_registro() if self.primer_registro else None
        return min(inicio, primero) if primero else inicio

    def _ahora_confiable(self, ahora: datetime) -> datetime:
        """Si alguien atrasa el reloj de la PC, se usa la fecha más alta que ya se vio."""
        visto = _fecha(ajustes.leer(self.carpeta).get("visto_hasta"))
        if visto is None or ahora > visto + timedelta(minutes=5):
            ajustes.cambiar(self.carpeta, visto_hasta=ahora.isoformat(timespec="seconds"))
            return ahora
        return max(ahora, visto)

    def estado(self, ahora: datetime | None = None) -> Estado:
        ahora = self._ahora_confiable(ahora or datetime.now())
        clave = ajustes.leer(self.carpeta).get("licencia")
        if clave:
            try:
                datos = leer_clave(clave, self.equipo, self.llave_publica, ahora.date())
                vence = datos.get("vence")
                dias = (date.fromisoformat(vence) - ahora.date()).days if vence else 0
                aviso = f"La licencia vence en {dias} días." if vence and dias <= 15 else None
                return Estado(self.equipo, True, datos.get("negocio"), vence, dias, True, aviso)
            except ClaveInvalida as e:
                _log.warning("Licencia guardada no válida: %s", e)
        if self.ejemplo:  # la práctica nunca se bloquea
            return Estado(self.equipo, False, None, None, DIAS_DE_PRUEBA, True, None)
        usados = (ahora - self._inicio_de_prueba(ahora)).days
        restan = max(0, DIAS_DE_PRUEBA - usados)
        if restan > 0:
            aviso = f"Versión de prueba: {'queda 1 día' if restan == 1 else f'quedan {restan} días'}."
        else:
            aviso = ("Terminó la prueba. Puedes consultar todo, pero para registrar ventas nuevas "
                     "pon la clave de licencia en Ajustes.")
        return Estado(self.equipo, False, None, None, restan, restan > 0, aviso)

    def activar(self, clave: str) -> Estado:
        leer_clave(clave, self.equipo, self.llave_publica)  # lanza ClaveInvalida con el motivo
        ajustes.cambiar(self.carpeta, licencia="".join(clave.split()))
        _log.info("Licencia activada en el equipo %s", self.equipo)
        return self.estado()


def _fecha(texto: object) -> datetime | None:
    try:
        return datetime.fromisoformat(texto) if isinstance(texto, str) else None
    except ValueError:
        return None
