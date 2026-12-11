"""Cinco años de ventas: ¿el programa sigue rápido?

    python tests/estres/volumen.py [ventas_por_dia]

Llena una tienda de prueba con 1,000 productos y 5 años de ventas (por omisión 150 al
día, unas 274 mil ventas y 1.1 millones de renglones) y mide lo que se siente en el día a día.
"""

import random
import shutil
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

import tienda  # noqa: E402
from app import licencia  # noqa: E402
from app.reportes_rutas import armar, excel  # noqa: E402
from tienda import productos as P, ventas as V  # noqa: E402
from tienda import licencia as licencia_bd  # noqa: E402
from tienda.nucleo import respaldo_externo, respaldos  # noqa: E402


def medir(nombre, trabajo, veces=1):
    inicio = time.perf_counter()
    for _ in range(veces):
        r = trabajo()
    ms = (time.perf_counter() - inicio) * 1000 / veces
    print(f"  {nombre:<42} {ms:9.1f} ms")
    return r


def llenar(bd, por_dia):
    ids = [P.crear(bd, nombre=f"Producto {i}", precio_venta=1000 + i * 100, costo=600 + i * 3) for i in range(1000)]
    P.registrar_llegada(bd, [P.Llegada(i, 100_000, 600) for i in ids])
    precios = {i: 1000 + n * 100 for n, i in enumerate(ids)}
    hoy = date.today()
    dia = hoy - timedelta(days=5 * 365)
    venta_id = linea_id = mov_id = 0
    with bd.transaccion() as con:
        while dia < hoy:
            ventas, lineas, movs = [], [], []
            for _ in range(por_dia):
                venta_id += 1
                cuando = datetime.combine(dia, datetime.min.time()) + timedelta(seconds=random.randint(7 * 3600, 21 * 3600))
                total = costo = 0
                for _ in range(random.randint(1, 7)):
                    linea_id += 1
                    mov_id += 1
                    p, n = random.choice(ids), random.randint(1, 4)
                    sub, c = precios[p] * n, 600 * n
                    total += sub
                    costo += c
                    lineas.append((linea_id, venta_id, p, "x", "pieza", n, precios[p], sub, c))
                    movs.append((p, -n, "venta", 600, venta_id, f"{cuando:%Y-%m-%d %H:%M:%S}"))
                ventas.append((venta_id, f"{cuando:%Y-%m-%d %H:%M:%S}", "efectivo", total, costo, total, 0))
            con.executemany("INSERT INTO ventas (id, cuando, forma_pago, total, costo_total, recibido, cambio)"
                            " VALUES (?, ?, ?, ?, ?, ?, ?)", ventas)
            con.executemany("INSERT INTO venta_lineas VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", lineas)
            con.executemany("INSERT INTO movimientos_inventario (producto_id, cantidad, tipo, costo_unitario, venta_id, cuando)"
                            " VALUES (?, ?, ?, ?, ?, ?)", movs)
            dia += timedelta(days=1)
    return ids, venta_id, linea_id


def main():
    por_dia = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    carpeta = Path(tempfile.mkdtemp(prefix="volumen-"))
    bd = tienda.abrir(carpeta / "datos")
    print("Llenando 5 años de ventas...")
    inicio = time.perf_counter()
    ids, n_ventas, n_lineas = llenar(bd, por_dia)
    bd.cerrar()
    tam = (carpeta / "datos" / tienda.ARCHIVO).stat().st_size / 1e6
    print(f"  {n_ventas:,} ventas, {n_lineas:,} renglones, base de {tam:.0f} MB ({time.perf_counter() - inicio:.0f} s)\n")

    print("Lo que se siente:")
    shutil.rmtree(carpeta / "datos" / "respaldos")
    bd = medir("Abrir el programa (con revisión de salud)", lambda: tienda.abrir(carpeta / "datos"))
    medir("Cobrar MIENTRAS se hace el respaldo", lambda: V.cobrar_efectivo(
        bd, [V.Pedido(random.choice(ids), 1) for _ in range(3)], 10**6), veces=20)
    bd.respaldos_al_abrir.join()
    medir("Revisión de salud sola", lambda: tienda.sana(carpeta / "datos" / tienda.ARCHIVO))
    medir("Cobrar una venta de 3 productos", lambda: V.cobrar_efectivo(
        bd, [V.Pedido(random.choice(ids), 1) for _ in range(3)], 10**6), veces=50)
    medir("Buscar productos (lista de vender)", lambda: P.buscar(bd, "Producto 5", limite=30), veces=20)
    hoy = date.today()
    medir("Reporte de hoy", lambda: armar(bd, hoy, hoy, con_lista=False), veces=5)
    medir("Reporte del mes", lambda: armar(bd, hoy.replace(day=1), hoy, con_lista=False), veces=3)
    medir("Reporte del año", lambda: armar(bd, hoy - timedelta(days=365), hoy, con_lista=False))
    medir("Excel del mes", lambda: excel(bd, hoy.replace(day=1), hoy))
    lic = licencia.Licencias(carpeta / "datos", equipo="AAAA-BBBB-CCCC",
                             inicio_guardado=lambda a: licencia_bd.inicio_de_prueba(bd, a))
    medir("Revisar licencia (al cobrar, 1 vez por minuto)", lic.estado, veces=20)
    medir("Respaldo completo con revisión", lambda: respaldos.respaldar(bd, carpeta / "r", "prueba"))
    shutil.rmtree(carpeta / "datos" / "respaldos")  # los de hoy se hicieron con la base vacía
    medir("Respaldos del día y del mes (aparte, sin detener)", lambda: respaldos.respaldos_al_dia(bd, carpeta / "datos" / "respaldos"))
    usb = carpeta / "USB"
    usb.mkdir()
    respaldo_externo.misma_computadora = lambda a, b: False  # aquí todo vive en /tmp
    respaldo_externo.elegir(carpeta / "datos", str(usb))
    e = medir("Copiar respaldos a la USB (primera vez)", lambda: respaldo_externo.copiar(carpeta / "datos"))
    assert e["alerta"] is None, e
    medir("Copiar respaldos a la USB (sin cambios)", lambda: respaldo_externo.copiar(carpeta / "datos"))
    bd.cerrar()
    shutil.rmtree(carpeta)


if __name__ == "__main__":
    main()
