"""Recuperar un respaldo: regresa los datos de la tienda a como estaban un día anterior.

Úsalo solo si algo salió muy mal (la computadora se dañó, se borró algo por error).
Antes de recuperar, la base de ahora se guarda aparte: nada se pierde.
El programa de la tienda debe estar CERRADO.
"""

from __future__ import annotations

import sys
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
sys.path.insert(0, str(CARPETA))

from tienda.nucleo import respaldos  # noqa: E402

DATOS = CARPETA / "datos"


def _todos() -> list[Path]:
    carpeta = DATOS / "respaldos"
    return sorted(respaldos.listar(carpeta) + respaldos.listar(carpeta / "diarios"),
                  key=lambda r: r.stat().st_mtime, reverse=True)


def _tienda_abierta() -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/api/hora", timeout=1):
            return True
    except OSError:
        return False


def main() -> int:
    print("\n  RECUPERAR UN RESPALDO\n")
    if _tienda_abierta():
        print("  El programa de la tienda está abierto. Ciérralo y vuelve a abrir esto.")
        return 1
    print("  Antes de seguir, cierra el programa de la tienda (su ventana y la ventana negra).\n")
    lista = _todos()
    if not lista:
        print("  No hay respaldos todavía.")
        return 1
    for n, ruta in enumerate(lista[:40], 1):
        try:
            d = respaldos.describir(ruta)
            print(f"  {n:>2}. {ruta.stem.removeprefix('tienda-'):<12}  {d['ventas']:>7,} ventas · "
                  f"última venta: {d['ultima_venta'] or 'ninguna'} · {d['productos']:,} productos")
        except Exception:  # noqa: BLE001
            print(f"  {n:>2}. {ruta.name}  (no se puede leer)")
    eleccion = input("\n  Escribe el número del respaldo que quieres recuperar (o Enter para salir): ").strip()
    if not eleccion.isdigit() or not 1 <= int(eleccion) <= min(40, len(lista)):
        print("  No se cambió nada.")
        return 0
    elegido = lista[int(eleccion) - 1]
    print(f"\n  Vas a regresar los datos a {elegido.stem.removeprefix('tienda-')}.")
    print("  Lo que se vendió después de esa fecha ya no aparecerá (pero queda guardado aparte).")
    if input("  Escribe SI para confirmar: ").strip().upper() != "SI":
        print("  No se cambió nada.")
        return 0
    try:
        apartado = respaldos.recuperar(elegido, DATOS)
    except PermissionError:
        print("\n  No se pudo: el programa de la tienda sigue abierto. Ciérralo y vuelve a intentar.")
        return 1
    except respaldos.RespaldoDanado as e:
        print(f"\n  {e}")
        return 1
    print("\n  Listo. Ya puedes abrir la tienda.")
    print(f"  Los datos de antes quedaron guardados en: {apartado}")
    return 0


if __name__ == "__main__":
    codigo = main()
    input("\n  Presiona Enter para cerrar.")
    sys.exit(codigo)
