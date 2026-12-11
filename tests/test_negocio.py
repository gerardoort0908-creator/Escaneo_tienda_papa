"""Datos del negocio: personalizar.json, pantalla de primera vez y textos para las pantallas."""

import json

import pytest
from fastapi.testclient import TestClient

from app import negocio as N
from app.main import Configuracion, crear_app
from tienda.nucleo.base_datos import BaseDatos


@pytest.fixture
def carpeta(tmp_path):
    return tmp_path / "datos"


def test_personalizar_trae_todos_los_textos_de_fabrica():
    datos = json.loads(N.PERSONALIZAR.read_text(encoding="utf-8"))
    assert set(datos["textos"]) == set(N.TEXTOS_FABRICA)
    assert datos["negocio"]["giro"] in datos["giros"]


def test_sin_configurar_usa_lo_de_fabrica(carpeta):
    neg = N.Negocio(carpeta)
    d = neg.actual()
    assert not neg.configurado and not d["configurado"]
    assert d["textos"]["menu_credito"] == "Crédito"
    assert d["textos"]["menu_caja"] == "Cierre de caja"
    assert d["billetes"][0] == 100000 and d["monedas"][-1] == 50  # $1,000 y 50 centavos
    assert {g["clave"] for g in d["giros"]} >= {"abarrotes", "panaderia", "ferreteria", "otro"}


def test_guardar_y_releer(carpeta):
    neg = N.Negocio(carpeta)
    d = neg.guardar(nombre="  Ferretería   El Tornillo ", giro="ferreteria", credito=False)
    assert d["nombre"] == "Ferretería El Tornillo" and d["giro"] == "ferreteria" and d["credito"] is False
    assert N.Negocio(carpeta).actual()["configurado"] is True
    assert not list(carpeta.glob("*.tmp"))  # no quedan archivos a medias


@pytest.mark.parametrize("nombre, giro", [("", "abarrotes"), ("   ", "abarrotes"), ("Luna", "inventado")])
def test_guardar_rechaza_datos_malos(carpeta, nombre, giro):
    with pytest.raises(ValueError):
        N.Negocio(carpeta).guardar(nombre=nombre, giro=giro, credito=True)
    assert not (carpeta / "negocio.json").exists()


def test_personalizar_roto_no_impide_abrir(tmp_path, carpeta):
    roto = tmp_path / "personalizar.json"
    roto.write_text('{"textos": {"menu_vender": "Cobrar",}', encoding="utf-8")  # coma de más
    d = N.Negocio(carpeta, personalizar=roto).actual()
    assert d["textos"]["menu_vender"] == "Vender" and d["billetes"]


def test_personalizar_cambia_textos_y_billetes(tmp_path, carpeta):
    propio = tmp_path / "personalizar.json"
    propio.write_text(json.dumps({
        "negocio": {"nombre": "Panadería Luna", "giro": "panaderia", "vende_a_credito": False},
        "dinero": {"billetes": [100, 200, 200, "x"], "monedas": [1, 0.5]},
        "textos": {"menu_entrada": "Llegó pan"},
        "giros": {"panaderia": {"titulo": "Panadería", "textos": {"menu_vender": "Mostrador"}}},
    }), encoding="utf-8")
    d = N.Negocio(carpeta, personalizar=propio).actual()
    assert (d["nombre"], d["giro"], d["credito"]) == ("Panadería Luna", "panaderia", False)
    assert d["textos"]["menu_entrada"] == "Llegó pan" and d["textos"]["menu_vender"] == "Mostrador"
    assert d["textos"]["menu_caja"] == "Cierre de caja"  # lo que no se cambió sigue de fábrica
    assert d["billetes"] == [100000, 50000, 20000, 10000, 5000, 2000]  # lista mala → la de fábrica
    assert d["monedas"] == [100, 50]


def test_modo_practica_ya_viene_configurado(carpeta):
    d = N.Negocio(carpeta, ejemplo=True).actual()
    assert d["configurado"] and d["nombre"] == "Negocio de práctica"


@pytest.fixture
def compu(tmp_path):
    (tmp_path / "datos").mkdir()
    bd = BaseDatos(tmp_path / "datos" / "tienda.db")
    bd.migrar()
    app = crear_app(Configuracion(ip="192.168.1.50", llave="x" * 32, certificados=None), bd)
    yield TestClient(app, client=("127.0.0.1", 5000))
    bd.cerrar()


def test_rutas_de_primera_vez(compu, tmp_path):
    assert compu.get("/", follow_redirects=False).headers["location"] == "/bienvenida"
    assert "Nombre del negocio" in compu.get("/bienvenida").text
    js = compu.get("/negocio.js")
    assert js.headers["content-type"].startswith("text/javascript")
    assert js.text.startswith("window.NEGOCIO=") and "window.txt" in js.text

    r = compu.post("/api/negocio", json={"nombre": "", "giro": "abarrotes", "credito": True})
    assert r.status_code == 422 and r.json()["detail"] == "Escribe el nombre del negocio."

    r = compu.post("/api/negocio", json={"nombre": "Papelería Sol", "giro": "papeleria", "credito": False})
    assert r.status_code == 200 and r.json()["nombre"] == "Papelería Sol"
    assert (tmp_path / "datos" / "negocio.json").exists()
    assert compu.get("/", follow_redirects=False).headers["location"] == "/vender"
    assert '"credito": false' in compu.get("/negocio.js").text


def test_el_nombre_no_rompe_la_pagina(compu):
    compu.post("/api/negocio", json={"nombre": "</script><b>x", "giro": "otro", "credito": True})
    assert "</script><b>" not in compu.get("/negocio.js").text


def test_el_celular_lee_pero_no_cambia(tmp_path):
    bd = BaseDatos(tmp_path / "tienda.db")
    bd.migrar()
    app = crear_app(Configuracion(ip="192.168.1.50", llave="x" * 32, certificados=None), bd)
    celular = TestClient(app, client=("192.168.1.77", 5000))
    assert celular.get("/negocio.js").status_code == 200
    assert celular.get("/bienvenida").status_code == 403
    assert celular.post("/api/negocio", json={"nombre": "X", "giro": "otro", "credito": True}).status_code == 403
    bd.cerrar()
