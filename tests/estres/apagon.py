"""Apagón simulado: se vende sin parar y el proceso se mata de golpe (como si se fuera la luz).

    python tests/estres/apagon.py [veces]

Después de cada "apagón" revisa que la base esté sana y que ninguna venta haya quedado
a medias: cada venta tiene sus renglones, su total cuadra y su salida de inventario existe.
"""

import os
import random
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

VENDEDOR = """
import sys
sys.path.insert(0, %r)
from pathlib import Path
import tienda
from tienda import productos as P, ventas as V
bd = tienda.abrir(Path(sys.argv[1]))
ids = [p.id for p in P.buscar(bd, limite=1000)]
if not ids:
    ids = [P.crear(bd, nombre=f"Producto {i}", precio_venta=1000 + i * 100, costo=500) for i in range(50)]
    P.registrar_llegada(bd, [P.Llegada(i, 10**7, 500) for i in ids])
print("listo", flush=True)
import random
while True:
    pedidos = [V.Pedido(random.choice(ids), random.randint(1, 5)) for _ in range(random.randint(1, 8))]
    V.cobrar_efectivo(bd, pedidos, 10**7)
""" % str(RAIZ)


def revisar(carpeta: Path) -> tuple[int, list[str]]:
    import tienda

    problemas = []
    if not tienda.sana(carpeta / tienda.ARCHIVO):
        return 0, ["base dañada"]
    bd = tienda.abrir(carpeta)
    with bd.lectura() as con:
        n = con.execute("SELECT COUNT(*) FROM ventas").fetchone()[0]
        mal_total = con.execute(
            "SELECT COUNT(*) FROM ventas v WHERE total != (SELECT COALESCE(SUM(subtotal), 0) FROM venta_lineas l WHERE l.venta_id = v.id)"
        ).fetchone()[0]
        sin_salida = con.execute(
            "SELECT COUNT(*) FROM venta_lineas l WHERE NOT EXISTS (SELECT 1 FROM movimientos_inventario m"
            " WHERE m.venta_id = l.venta_id AND m.producto_id = l.producto_id AND m.tipo = 'venta')"
        ).fetchone()[0]
    bd.cerrar()
    if mal_total:
        problemas.append(f"{mal_total} ventas con total que no cuadra")
    if sin_salida:
        problemas.append(f"{sin_salida} renglones sin salida de inventario")
    return n, problemas


def main() -> None:
    veces = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    carpeta = Path(tempfile.mkdtemp(prefix="apagon-"))
    guion = carpeta / "vendedor.py"
    guion.write_text(VENDEDOR)
    antes = 0
    for i in range(1, veces + 1):
        p = subprocess.Popen([sys.executable, str(guion), str(carpeta / "datos")], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        time.sleep(random.uniform(0.05, 1.5))
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
        n, problemas = revisar(carpeta / "datos")
        estado = "BIEN" if not problemas and n >= antes else "MAL " + "; ".join(problemas)
        print(f"Apagón {i:2d}: {n:6d} ventas guardadas · {estado}")
        if problemas or n < antes:
            sys.exit(1)
        antes = n
    print(f"\n{veces} apagones: ninguna venta a medias, base sana siempre.")


if __name__ == "__main__":
    main()
