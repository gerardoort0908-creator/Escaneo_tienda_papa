"""Datos tramposos: a cada dirección del programa se le mandan datos raros o maliciosos.
Nunca debe tronar (error 500) ni dejar la base de datos dañada o con números imposibles."""

import itertools

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.main import Configuracion, crear_app

LLAVE = "llave-de-prueba-1234567890"

RAROS = [
    None, "", " ", "0", "-1", "1e309", "NaN", "' OR 1=1 --", "'); DROP TABLE ventas; --", "../../etc/passwd",
    "C:\\Windows\\System32", "<script>alert(1)</script>", "\u0000", "😀" * 50, "a" * 10_000, 0, -1, -2**63, 2**63,
    10**30, 1.5, -0.01, True, [], {}, [1, 2], {"$gt": ""},
]
CAMPOS = ["operacion", "renglones", "recibido", "total_visto", "producto_id", "cantidad", "nombre", "precio_venta",
          "costo", "codigo", "minimo", "unidad", "motivo", "monto", "cliente_id", "pin", "clave", "ruta", "activo",
          "ventas", "id", "fondo", "contado", "nota", "credito", "giro", "llegadas", "existencia", "telefono"]


@pytest.fixture
def programa(bd, surtido):
    return crear_app(Configuracion(ip="192.168.1.50", llave=LLAVE, certificados=None), bd)


def _rutas(app):
    for r in app.routes:
        if isinstance(r, APIRoute):
            for metodo in r.methods - {"HEAD"}:
                yield metodo, r.path


def _rellenar(ruta, valor):
    while "{" in ruta:
        a, b = ruta.index("{"), ruta.index("}")
        ruta = ruta[:a] + str(valor) + ruta[b + 1:]
    return ruta


def _cuerpos():
    yield from RAROS
    for campo, valor in itertools.product(CAMPOS, RAROS[:6]):
        yield {campo: valor}
    yield {c: v for c, v in zip(CAMPOS, itertools.cycle(RAROS))}
    yield {"operacion": "operacion-rara-01", "renglones": [{"producto_id": 1, "cantidad": -5}], "recibido": -100, "total_visto": 0}
    yield {"operacion": "operacion-rara-02", "renglones": [{"producto_id": 99999, "cantidad": 1}] * 600, "recibido": 1, "total_visto": 1}
    yield {"ventas": [{"id": "x" * 8, "cuando": "mañana", "celular": "c", "total": -1, "recibido": 0, "renglones": []}]}


@pytest.mark.parametrize("quien", ["compu", "celular"])
def test_ninguna_direccion_truena_con_datos_raros(programa, bd, quien):
    ip = "127.0.0.1" if quien == "compu" else "192.168.1.77"
    cliente = TestClient(programa, client=(ip, 50000), headers={"X-Llave": LLAVE}, raise_server_exceptions=False)
    tronaron = []
    for metodo, ruta in _rutas(programa):
        if ruta in ("/api/ajustes/celulares/desconectar",):
            continue  # cambia la llave: se prueba aparte
        for parte in ["1", "-1", "abc", "9" * 30]:
            url = _rellenar(ruta, parte)
            if metodo == "GET":
                for valor in ["", "-1", "9" * 40, "2026-13-45", "' OR 1=1", "a" * 5000]:
                    r = cliente.get(url, params={"desde": valor, "hasta": valor, "q": valor, "que": valor,
                                                 "k": valor, "llave": valor, "limite": valor, "pagina": valor})
                    if r.status_code >= 500:
                        tronaron.append((metodo, url, valor, r.status_code))
            else:
                for cuerpo in _cuerpos():
                    r = cliente.post(url, json=cuerpo)
                    if r.status_code >= 500:
                        tronaron.append((metodo, url, str(cuerpo)[:80], r.status_code))
                r = cliente.post(url, content=b"\xff\xfe no es json {{{", headers={"Content-Type": "application/json"})
                if r.status_code >= 500:
                    tronaron.append((metodo, url, "json roto", r.status_code))
    assert not tronaron, sorted({(m, u.split('/')[2:4].__str__()) for m, u, *_ in tronaron})
    with bd.lectura() as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("SELECT COUNT(*) FROM ventas WHERE total <= 0").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM productos WHERE precio_venta < 0").fetchone()[0] == 0
