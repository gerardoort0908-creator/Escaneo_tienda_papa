"""Lo pidieron y no hay, y la lista de compras (pantalla, celular y PDF)."""

import pytest
from fastapi.testclient import TestClient

from app.compras import pdf, sugerido
from app.main import Configuracion, crear_app
from tests.conftest import LLAVE
from tienda import productos as P
from tienda import solicitudes as S


@pytest.fixture
def app(bd, surtido):
    return crear_app(Configuracion(ip="192.168.1.50", llave=LLAVE, certificados=None), bd)


@pytest.fixture
def compu(app):
    return TestClient(app, client=("127.0.0.1", 50000))


@pytest.fixture
def celular(app):
    return TestClient(app, client=("192.168.1.77", 50000))


def test_se_juntan_aunque_se_escriban_distinto(bd):
    S.anotar(bd, "Pilas AAA")
    S.anotar(bd, "  pilás   aaa ")
    r = S.anotar(bd, "Foco 60 W")
    assert r["veces"] == 1
    lista = S.mas_solicitados(bd)
    assert [(x["clave"], x["veces"]) for x in lista] == [("pilas aaa", 2), ("foco 60 w", 1)]


def test_vacio_o_muy_largo_no_se_anota(bd):
    from tienda.nucleo.errores import DatoInvalido
    for malo in ("", "   ", "x" * 81):
        with pytest.raises(DatoInvalido):
            S.anotar(bd, malo)


def test_ya_lo_vendo_lo_quita_y_si_lo_vuelven_a_pedir_regresa(bd, monkeypatch):
    from datetime import datetime
    from tienda.nucleo import reloj
    horas = iter(["2026-12-12 09:00:00", "2026-12-12 10:00:00", "2026-12-13 09:00:00"])
    monkeypatch.setattr(reloj, "ahora", lambda: datetime.strptime(next(horas), reloj.FORMATO))
    S.anotar(bd, "Pan integral")
    S.atender(bd, "Pan Integral")
    assert S.mas_solicitados(bd) == []
    S.anotar(bd, "pan integral")
    assert S.mas_solicitados(bd)[0]["veces"] == 1


def test_escaneo_repetido_cuenta_una_vez(bd, surtido):
    S.anotar(bd, "Coca-Cola 600 ml", origen="escaneo", producto_id=surtido["coca"])
    r = S.anotar(bd, "Coca-Cola 600 ml", origen="escaneo", producto_id=surtido["coca"])
    assert r["nueva"] is False and r["veces"] == 1


def test_anotar_desde_la_compu_y_el_celular(compu, celular, surtido):
    r = compu.post("/api/solicitudes", json={"operacion": "solic-0001", "nombre": "Clavos 2 pulgadas"}).json()
    compu.post("/api/solicitudes", json={"operacion": "solic-0001", "nombre": "Clavos 2 pulgadas"})  # doble clic
    assert r["veces"] == 1
    assert celular.post("/api/celular/solicitudes", json={"nombre": "clavos 2 PULGADAS"}).status_code == 401
    r = celular.post("/api/celular/solicitudes", json={"nombre": "clavos 2 PULGADAS"}, headers={"x-llave": LLAVE})
    assert r.json()["veces"] == 2
    r = compu.post("/api/solicitudes", json={"producto_id": surtido["huevo"]}).json()  # registrado pero sin existencia
    assert r["nombre"] == "Huevo blanco"
    assert celular.get("/api/solicitudes").status_code == 403  # la lista completa solo en la compu


def test_lista_de_compras(compu, bd, surtido):
    P.ajustar_conteo(bd, surtido["coca"], 0, "Conteo")  # se acabó (mínimo 6)
    S.anotar(bd, "Pilas AAA")
    d = compu.get("/api/compras").json()
    coca = next(x for x in d["faltan"] if x["id"] == surtido["coca"])
    assert coca["nivel"] == "acabado" and coca["sugerido"] == 12 and coca["costo_aprox"] == 12 * 1550
    assert d["solicitados"][0]["nombre"] == "Pilas AAA"


def test_sugerido_minimo_una_unidad():
    p = P.Producto(1, None, "Tornillo", "pieza", 100, 50, 0, True, 0)
    k = P.Producto(2, None, "Clavo", "kg", 100, 50, 0, True, -500)
    assert sugerido(p) == 1 and sugerido(k) == 1000


def test_pdf_de_la_lista(compu, celular, bd, surtido):
    P.ajustar_conteo(bd, surtido["coca"], 0, "Conteo")
    S.anotar(bd, "Cepillo de dientes (suave)")
    r = compu.get("/api/compras/lista.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF-1.4") and r.content.rstrip().endswith(b"%%EOF")
    assert b"Coca-Cola 600 ml" in r.content and b"Cepillo de dientes \\(suave\\)" in r.content
    assert celular.get("/api/celular/lista-compras.pdf").status_code == 401
    assert celular.get("/api/celular/lista-compras.pdf", params={"k": LLAVE}).content.startswith(b"%PDF")


def test_pdf_largo_usa_varias_hojas_y_acentos():
    datos = {"faltan": [{"nombre": f"Artículo ñ {i}", "unidad": "pieza", "existencia": 0, "minimo": 2,
                         "nivel": "acabado", "sugerido": 4, "costo_aprox": 1000} for i in range(80)],
             "costo_aprox": 80_000, "solicitados": []}
    contenido = pdf(datos, "Ferretería Ñandú")
    assert contenido.count(b"/Type /Page ") == 3
    assert "Ferretería Ñandú".encode("cp1252") in contenido


def test_reporte_y_excel_traen_los_solicitados(compu, bd):
    import io
    from datetime import date
    from openpyxl import load_workbook
    S.anotar(bd, "Pilas AAA")
    hoy = date.today().isoformat()
    assert compu.get("/api/reportes", params={"desde": hoy, "hasta": hoy}).json()["solicitados"][0]["veces"] == 1
    libro = load_workbook(io.BytesIO(compu.get("/api/reportes/excel", params={"desde": hoy, "hasta": hoy}).content))
    assert list(libro["Más solicitados"].iter_rows(min_row=2, values_only=True))[0][:2] == ("Pilas AAA", 1)
