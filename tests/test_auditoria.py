"""Pruebas de la auditoría (2026-12): que nada se pierda ni se duplique.

- Doble clic, dos peticiones al mismo tiempo o reinicio a medio cobro: una sola venta.
- Varias ventas a la vez: todas se guardan y el inventario cuadra.
- Apagón a la mitad de una venta: no queda nada a medias. Apagón justo después: la venta está.
- Respaldos: se pueden recuperar y la base anterior se guarda aparte.
- La versión nueva de la base conserva todo lo de la anterior.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import textwrap
import threading
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import tienda
from app.main import Configuracion, crear_app
from tienda import productos as P
from tienda import ventas as V
from tienda.nucleo import respaldos
from tienda.nucleo.base_datos import BaseDatos
from tienda.nucleo.esquema import MIGRACIONES
from tienda.operaciones import una_vez

RAIZ = Path(__file__).resolve().parent.parent


def _cuantas(bd: BaseDatos, tabla: str = "ventas") -> int:
    with bd.lectura() as con:
        return con.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]


@pytest.fixture
def compu(bd, surtido):
    app = crear_app(Configuracion(ip="192.168.1.50", llave="l" * 20, certificados=None), bd)
    return TestClient(app, client=("127.0.0.1", 50000))


def _cobro(surtido, operacion="op-00000001"):
    return {"operacion": operacion, "renglones": [{"producto_id": surtido["coca"], "cantidad": 2}],
            "recibido": 5000, "total_visto": 4400}


# ---------------------------------------------------------------- una sola vez

def test_doble_clic_en_cobrar_es_una_sola_venta(compu, bd, surtido):
    a = compu.post("/api/ventas/cobrar", json=_cobro(surtido)).json()
    b = compu.post("/api/ventas/cobrar", json=_cobro(surtido)).json()
    assert a == b and a["cambio"] == 600
    assert _cuantas(bd) == 1
    assert P.obtener(bd, surtido["coca"]).existencia == 22


def test_dos_cobros_iguales_al_mismo_tiempo_son_una_venta(compu, bd, surtido):
    respuestas = []
    hilos = [threading.Thread(target=lambda: respuestas.append(
        compu.post("/api/ventas/cobrar", json=_cobro(surtido)).json())) for _ in range(6)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len({r["venta_id"] for r in respuestas}) == 1
    assert _cuantas(bd) == 1


def test_la_operacion_se_recuerda_despues_de_reiniciar(tmp_path):
    bd = tienda.abrir(tmp_path)
    coca = P.crear(bd, nombre="Refresco", precio_venta=2200, costo=1500)
    hacer = lambda: {"venta_id": V.cobrar_efectivo(bd, [V.Pedido(coca, 1)], 2200).venta_id}  # noqa: E731
    primera = una_vez(bd, "op-reinicio-1", hacer)
    bd.cerrar()
    bd = tienda.abrir(tmp_path)  # el programa se cerró y se volvió a abrir
    assert una_vez(bd, "op-reinicio-1", hacer) == primera
    assert _cuantas(bd) == 1
    bd.cerrar()


def test_si_falla_no_queda_ni_la_venta_ni_la_operacion(compu, bd, surtido):
    malo = {**_cobro(surtido), "recibido": 100}  # no alcanza
    assert compu.post("/api/ventas/cobrar", json=malo).status_code == 422
    assert compu.post("/api/ventas/cobrar", json=_cobro(surtido)).status_code == 200  # mismo número, ahora sí
    assert _cuantas(bd) == 1


def test_doble_clic_en_entrada_de_mercancia_y_retiro(compu, bd, surtido):
    llegada = {"operacion": "lleg-0001", "renglones": [{"producto_id": surtido["coca"], "cantidad": 12, "costo": 1500}]}
    compu.post("/api/mercancia", json=llegada)
    compu.post("/api/mercancia", json=llegada)
    assert P.obtener(bd, surtido["coca"]).existencia == 36
    compu.post("/api/caja/abrir", json={"monto": "500", "operacion": "abrir-001"})
    for _ in range(2):
        compu.post("/api/caja/retiro", json={"monto": "100", "nota": "Proveedor", "operacion": "retiro-01"})
    assert compu.get("/api/caja").json()["retiros"] == 10000


def test_doble_clic_en_alta_de_producto(compu, bd):
    alta = {"operacion": "alta-00001", "nombre": "Tornillo 1/4", "precio": "3", "unidad": "pieza"}
    a, b = compu.post("/api/inventario", json=alta).json(), compu.post("/api/inventario", json=alta).json()
    assert a["id"] == b["id"] and _cuantas(bd, "productos") == 3


# ---------------------------------------------------------------- varias ventas a la vez

def test_muchas_ventas_al_mismo_tiempo_cuadran(compu, bd, surtido):
    def vender(n):
        for i in range(10):
            r = compu.post("/api/ventas/cobrar", json=_cobro(surtido, f"hilo{n}-venta{i:03d}"))
            assert r.status_code == 200

    hilos = [threading.Thread(target=vender, args=(n,)) for n in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert _cuantas(bd) == 80
    assert P.obtener(bd, surtido["coca"]).existencia == 24 - 160
    with bd.lectura() as con:
        assert con.execute("SELECT SUM(total) FROM ventas").fetchone()[0] == 80 * 4400


# ---------------------------------------------------------------- apagones

def _apagon(carpeta: Path, cuando: str) -> None:
    """Corre una venta en otro programa y lo mata de golpe (como si se fuera la luz)."""
    guion = textwrap.dedent(f"""
        import os, sys
        sys.path.insert(0, {str(RAIZ)!r})
        from pathlib import Path
        import tienda
        from tienda import productos as P, ventas as V
        bd = tienda.abrir(Path({str(carpeta)!r}))
        pid = P.buscar(bd)[0].id
        if {cuando!r} == "a_la_mitad":
            original = P.salida_por_venta
            def salida(*a, **k):
                original(*a, **k)
                os._exit(9)  # se fue la luz: ya se escribió la venta y un renglón, falta terminar
            P.salida_por_venta = salida
        V.cobrar_efectivo(bd, [V.Pedido(pid, 1)], 2200)
        os._exit(9)  # se fue la luz justo después de cobrar
    """)
    r = subprocess.run([sys.executable, "-c", guion], check=False, timeout=60, capture_output=True, text=True)
    assert r.returncode == 9, r.stderr  # murió de golpe, no por un error del guion


@pytest.mark.parametrize("cuando, ventas_esperadas", [("a_la_mitad", 0), ("despues", 1)])
def test_apagon(tmp_path, cuando, ventas_esperadas):
    bd = tienda.abrir(tmp_path)
    pid = P.crear(bd, nombre="Refresco", precio_venta=2200, costo=1500)
    P.registrar_llegada(bd, [P.Llegada(pid, 10, 1500)])
    bd.cerrar()
    _apagon(tmp_path, cuando)
    bd = tienda.abrir(tmp_path)
    with bd.lectura() as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert _cuantas(bd) == ventas_esperadas
    assert _cuantas(bd, "venta_lineas") == ventas_esperadas
    assert P.obtener(bd, pid).existencia == 10 - ventas_esperadas
    bd.cerrar()


# ---------------------------------------------------------------- respaldos

def test_recuperar_un_respaldo(tmp_path):
    bd = tienda.abrir(tmp_path)
    pid = P.crear(bd, nombre="Refresco", precio_venta=2200, costo=1500)
    V.cobrar_efectivo(bd, [V.Pedido(pid, 1)], 2200)
    respaldo = respaldos.respaldar(bd, tmp_path / "respaldos", "tienda-2026-12-01")
    V.cobrar_efectivo(bd, [V.Pedido(pid, 1)], 2200)  # venta después del respaldo
    bd.cerrar()
    assert respaldos.describir(respaldo)["ventas"] == 1
    apartado = respaldos.recuperar(respaldo, tmp_path)
    bd = tienda.abrir(tmp_path)
    assert _cuantas(bd) == 1
    bd.cerrar()
    anterior = sqlite3.connect(apartado / "tienda.sqlite")  # la base de antes quedó guardada, completa
    assert anterior.execute("SELECT COUNT(*) FROM ventas").fetchone()[0] == 2
    anterior.close()


def test_no_se_recupera_un_respaldo_danado(tmp_path):
    malo = tmp_path / "tienda-2026-12-01.sqlite"
    malo.write_bytes(b"esto no es una base de datos" * 100)
    with pytest.raises(respaldos.RespaldoDanado):
        respaldos.recuperar(malo, tmp_path)


def test_respaldo_del_dia_con_el_programa_abierto(tmp_path):
    bd = tienda.abrir(tmp_path)
    for f in respaldos.listar(tmp_path / "respaldos" / "diarios"):
        f.unlink()
    alto = respaldos.vigilar(bd, tmp_path / "respaldos", cada_s=0.05)
    try:
        for _ in range(100):
            if respaldos.listar(tmp_path / "respaldos" / "diarios"):
                break
            threading.Event().wait(0.05)
    finally:
        alto.set()
    assert respaldos.listar(tmp_path / "respaldos" / "diarios")
    bd.cerrar()


# ---------------------------------------------------------------- versión nueva de la base

def test_la_version_nueva_conserva_los_datos(tmp_path):
    ruta = tmp_path / "tienda.sqlite"
    vieja = BaseDatos(ruta)
    for numero, sql in enumerate(MIGRACIONES[:2], start=1):  # una base como la de noviembre (v2)
        with vieja.transaccion() as con:
            from tienda.nucleo.base_datos import _sentencias
            for s in _sentencias(sql):
                con.execute(s)
            con.execute(f"PRAGMA user_version = {numero}")
    pid = P.crear(vieja, nombre="Refresco", precio_venta=2200, costo=1500)
    V.cobrar_efectivo(vieja, [V.Pedido(pid, 3)], 10000)
    vieja.cerrar()
    bd = BaseDatos(ruta)
    bd.migrar()
    assert bd.version == len(MIGRACIONES)
    assert _cuantas(bd) == 1 and P.obtener(bd, pid).existencia == -3
    bd.cerrar()


# ---------------------------------------------------------------- muchos productos y ventas

def test_inventario_con_mas_de_mil_productos(compu, bd):
    with bd.transaccion():
        for i in range(1205):
            P.crear(bd, nombre=f"Artículo {i:04d}", precio_venta=1000)
    datos = compu.get("/api/inventario").json()
    assert len(datos["productos"]) == 1207


def test_lista_de_ventas_por_paginas(compu, bd, surtido):
    for i in range(5):
        V.cobrar_efectivo(bd, [V.Pedido(surtido["coca"], 1)], 2200)
    hoy = date.today().isoformat()
    p1 = compu.get("/api/reportes/ventas", params={"desde": hoy, "hasta": hoy, "cuantas": 3}).json()
    p2 = compu.get("/api/reportes/ventas", params={"desde": hoy, "hasta": hoy, "cuantas": 3, "saltar": 3}).json()
    assert p1["total"] == 5 and p1["siguiente"] == 3 and p2["siguiente"] is None
    ids = [v["id"] for v in p1["ventas"] + p2["ventas"]]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == 5
    assert all(v["renglones"] for v in p1["ventas"])
    sin = compu.get("/api/reportes", params={"desde": hoy, "hasta": hoy, "lista": "false"}).json()
    assert sin["lista_ventas"] is None and sin["numero_ventas_lista"] == 5


# ---------------------------------------------------------------- cierre de caja

def test_cancelar_en_otro_turno_descuenta_el_dinero_devuelto(bd, surtido, monkeypatch):
    from tienda import caja
    from tienda.nucleo import reloj
    horas = iter(["2026-12-12 09:00:00", "2026-12-12 10:00:00", "2026-12-12 14:00:00",
                  "2026-12-12 15:00:00", "2026-12-12 16:00:00", "2026-12-12 16:00:00", "2026-12-12 16:00:00"])
    from datetime import datetime
    monkeypatch.setattr(reloj, "ahora", lambda: datetime.strptime(next(horas), reloj.FORMATO))
    caja.abrir(bd, 0)                                                       # 09:00 turno 1
    venta = V.cobrar_efectivo(bd, [V.Pedido(surtido["coca"], 1)], 2200)      # 10:00
    caja.cerrar(bd, 2200)                                                   # 14:00
    caja.abrir(bd, 1000)                                                    # 15:00 turno 2
    V.cancelar(bd, venta.venta_id, "El cliente lo regresó")                 # 16:00: se le regresan $22
    r = caja.resumen(bd, "2026-12-12 17:00:00")
    assert r.devoluciones == 2200 and r.esperado == 1000 - 2200


# ---------------------------------------------------------------- celular

def test_celular_con_muchas_ventas_pendientes_y_una_mala(bd, surtido):
    from tests.conftest import LLAVE
    app = crear_app(Configuracion(ip="192.168.1.50", llave=LLAVE, certificados=None), bd)
    cel = TestClient(app, client=("192.168.1.77", 50000))
    lista = [{"id": f"cel-venta-{i:05d}", "cuando": "2026-12-10 10:00:00", "celular": "Mostrador",
              "renglones": [{"producto_id": surtido["coca"], "nombre": "Coca", "cantidad": 1, "precio": 2200}],
              "total": 2200, "recibido": 2200} for i in range(1200)]
    lista[700]["renglones"][0]["producto_id"] = 99999  # un producto que no existe en esta PC
    r = cel.post("/api/celular/ventas", json={"ventas": lista}, headers={"x-llave": LLAVE}).json()
    assert r["nuevas"] == 1199 and list(r["problemas"]) == ["cel-venta-00700"]
    r = cel.post("/api/celular/ventas", json={"ventas": lista}, headers={"x-llave": LLAVE}).json()  # llega repetido
    assert r["nuevas"] == 0 and len(r["guardadas"]) == 1199
    assert _cuantas(bd) == 1199
