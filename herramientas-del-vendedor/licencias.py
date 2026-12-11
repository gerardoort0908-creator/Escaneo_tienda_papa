"""Herramienta del VENDEDOR para hacer claves de licencia. NO se instala en las tiendas.

Uso (en la computadora del vendedor):
    python licencias.py crear-llaves
        Solo la primera vez. Crea la llave PRIVADA (secreta, para firmar claves) fuera del
        programa y pone la llave PÚBLICA en programa/app/licencia_publica.pem.
    python licencias.py clave K7QD-2MXA-9PFR "Panadería San José"
        Hace la clave para el número de equipo que aparece en Ajustes de esa tienda.
    python licencias.py clave K7QD-2MXA-9PFR "Ferretería Luna" --vence 2027-12-31
        Clave que vence (para rentas o mensualidades).

La llave privada se guarda en Documentos/07 Negocio/Llave privada del programa de la tienda/
(o en Documentos/ si no existe la carpeta 07 Negocio).
Guárdala también en una USB aparte: si se pierde, ya no podrás hacer claves que
sirvan en los programas que ya vendiste. Nunca la mandes por WhatsApp ni la subas a GitHub.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PROGRAMA = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROGRAMA))
from app.licencia import LLAVE_PUBLICA, armar_clave  # noqa: E402

_NOMBRE = "Llave privada del programa de la tienda"
_OPCIONES = [Path.home() / "Documents" / "07 Negocio" / _NOMBRE, Path.home() / "Documents" / _NOMBRE]
CARPETA = next((c for c in _OPCIONES if c.exists()),
               _OPCIONES[0] if _OPCIONES[0].parent.exists() else _OPCIONES[1])
PRIVADA = CARPETA / "llave-privada.pem"
VENDIDAS = CARPETA / "claves-hechas.jsonl"


def crear_llaves(forzar: bool) -> None:
    if PRIVADA.exists() and not forzar:
        sys.exit(f"Ya existe una llave privada en {PRIVADA}. No se cambió nada.")
    CARPETA.mkdir(parents=True, exist_ok=True)
    llave = Ed25519PrivateKey.generate()
    PRIVADA.write_bytes(llave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()))
    PRIVADA.chmod(0o600)
    LLAVE_PUBLICA.write_bytes(llave.public_key().public_bytes(serialization.Encoding.PEM,
                                                              serialization.PublicFormat.SubjectPublicKeyInfo))
    print(f"Llave privada (SECRETA): {PRIVADA}")
    print(f"Llave pública puesta en el programa: {LLAVE_PUBLICA}")
    print("Copia la carpeta de la llave privada a una USB y guárdala en un lugar seguro.")


def hacer_clave(equipo: str, negocio: str, vence: str | None) -> str:
    if not PRIVADA.exists():
        sys.exit("Primero corre: python licencias.py crear-llaves")
    llave = serialization.load_pem_private_key(PRIVADA.read_bytes(), password=None)
    equipo = equipo.strip().upper()
    if vence:
        date.fromisoformat(vence)  # revisa que la fecha esté bien escrita
    datos = {"equipo": equipo, "negocio": negocio.strip(), "emitida": date.today().isoformat(), "vence": vence}
    clave = armar_clave(datos, llave.sign)
    with open(VENDIDAS, "a", encoding="utf-8") as f:  # tu lista de licencias vendidas
        f.write(json.dumps(datos | {"clave": clave}, ensure_ascii=False) + "\n")
    return clave


def main() -> None:
    p = argparse.ArgumentParser(description="Claves de licencia del programa de la tienda")
    sub = p.add_subparsers(dest="que", required=True)
    c = sub.add_parser("crear-llaves")
    c.add_argument("--forzar", action="store_true", help="Reemplazar la llave (las claves viejas dejarán de servir)")
    k = sub.add_parser("clave")
    k.add_argument("equipo")
    k.add_argument("negocio")
    k.add_argument("--vence", help="AAAA-MM-DD")
    a = p.parse_args()
    if a.que == "crear-llaves":
        crear_llaves(a.forzar)
    else:
        print(hacer_clave(a.equipo, a.negocio, a.vence))


if __name__ == "__main__":
    main()
