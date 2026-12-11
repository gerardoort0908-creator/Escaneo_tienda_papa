"""Lo que se agregó para vender el programa a otros negocios: respaldo fuera de la PC,
licencia con prueba, PIN del dueño, desconectar celulares, vigilante y revisión de salud."""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

import tienda
from app import arranque, licencia, pin, vigilante
from app.main import Configuracion, crear_app
from tienda.nucleo import ajustes, respaldo_externo, respaldos

LLAVE = "llave-de-prueba-1234567890"
REP = "/api/reportes?desde=2026-12-01&hasta=2026-12-31&lista=false"
EQUIPO = licencia.numero_de_equipo("equipo-de-prueba")


def cobro(producto, operacion):
    return {"operacion": operacion, "renglones": [{"producto_id": producto, "cantidad": 1}],
            "recibido": 2200, "total_visto": 2200}


# ================================================================ respaldo fuera de la computadora

@pytest.fixture
def tienda_con_respaldos(tmp_path):
    datos = tmp_path / "programa" / "datos"
    bd = tienda.abrir(datos)
    bd.respaldos_al_abrir.join()
    yield datos, bd
    bd.cerrar()


def test_sin_destino_avisa_que_solo_esta_en_la_pc(tienda_con_respaldos):
    datos, _ = tienda_con_respaldos
    e = respaldo_externo.estado(datos)
    assert e["destino"] is None and "solo están en esta computadora" in e["alerta"]


@pytest.mark.parametrize("ruta, motivo", [
    ("relativa/usb", "carpeta completa"),
    ("/no/existe/usb", "no existe"),
])
def test_destino_que_no_sirve_se_explica(tienda_con_respaldos, ruta, motivo):
    datos, _ = tienda_con_respaldos
    with pytest.raises(ValueError, match=motivo):
        respaldo_externo.elegir(datos, ruta)


def test_destino_dentro_del_programa_no_cuenta_como_respaldo(tienda_con_respaldos):
    datos, _ = tienda_con_respaldos
    with pytest.raises(ValueError, match="parte del programa"):
        respaldo_externo.elegir(datos, str(datos.parent))


def test_copia_a_la_usb_sana_y_completa(tienda_con_respaldos, tmp_path):
    datos, _ = tienda_con_respaldos
    usb = tmp_path / "USB"
    usb.mkdir()
    respaldo_externo.elegir(datos, str(usb))
    e = respaldo_externo.copiar(datos)
    assert e["alerta"] is None and e["ultimo_ok"]
    copias = list((usb / respaldo_externo.SUBCARPETA).rglob("tienda-*.sqlite"))
    assert len(copias) == 2  # la del día y la del mes
    assert all(respaldos.copia_sana(c) for c in copias)
    assert not list(usb.rglob("*.tmp"))


def test_no_vuelve_a_copiar_lo_que_ya_esta(tienda_con_respaldos, tmp_path, monkeypatch):
    datos, _ = tienda_con_respaldos
    usb = tmp_path / "USB"
    usb.mkdir()
    respaldo_externo.elegir(datos, str(usb))
    respaldo_externo.copiar(datos)
    copiadas = []
    original = respaldo_externo.shutil.copy2
    monkeypatch.setattr(respaldo_externo.shutil, "copy2", lambda a, b: copiadas.append(a) or original(a, b))
    respaldo_externo.copiar(datos)
    assert copiadas == []


def test_si_quitan_la_usb_no_truena_y_avisa_a_los_dos_dias(tienda_con_respaldos, tmp_path):
    datos, _ = tienda_con_respaldos
    usb = tmp_path / "USB"
    usb.mkdir()
    respaldo_externo.elegir(datos, str(usb))
    respaldo_externo.copiar(datos)
    usb.rename(tmp_path / "USB-quitada")
    e = respaldo_externo.copiar(datos)  # no lanza error
    assert e["error"] and e["ultimo_ok"]
    assert e["alerta"] is None  # la última buena fue hace nada
    tarde = datetime.now() + timedelta(days=3)
    assert "desde hace 3 días" in respaldo_externo.estado(datos, ahora=tarde)["alerta"]


def test_en_la_usb_quedan_solo_30_diarios(tienda_con_respaldos, tmp_path):
    datos, bd = tienda_con_respaldos
    usb = tmp_path / "USB"
    usb.mkdir()
    diarios = usb / respaldo_externo.SUBCARPETA / "diarios"
    diarios.mkdir(parents=True)
    hoy = datetime.now().date()
    for i in range(1, 40):  # copias viejas que ya estaban en la USB
        respaldos.respaldar(bd, diarios, f"tienda-{hoy - timedelta(days=i):%Y-%m-%d}")
    respaldo_externo.elegir(datos, str(usb))
    respaldo_externo.copiar(datos)
    quedan = respaldos.listar(diarios)
    assert len(quedan) == 30 and quedan[-1].name == f"tienda-{hoy:%Y-%m-%d}.sqlite"


def test_ajustes_rotos_no_impiden_abrir(tmp_path):
    (tmp_path / "ajustes.json").write_text("{esto no es json", encoding="utf-8")
    assert ajustes.leer(tmp_path) == {}
    assert ajustes.cambiar(tmp_path, a=1) == {"a": 1}


# ================================================================ licencia

@pytest.fixture
def llaves(tmp_path):
    privada = Ed25519PrivateKey.generate()
    publica = tmp_path / "publica.pem"
    publica.write_bytes(privada.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return privada, publica


def clave(privada, equipo=EQUIPO, vence=None):
    return licencia.armar_clave({"equipo": equipo, "negocio": "Panadería Sol", "emitida": "2026-12-11",
                                 "vence": vence}, privada.sign)


def test_numero_de_equipo_es_fijo_y_facil_de_dictar():
    assert licencia.numero_de_equipo("abc") == licencia.numero_de_equipo("abc") != licencia.numero_de_equipo("abd")
    n = licencia.numero_de_equipo()
    assert len(n) == 14 and n.count("-") == 2 and not set(n) & set("01OI")


def test_clave_buena_aunque_se_cuelen_espacios(llaves):
    privada, publica = llaves
    texto = clave(privada)
    con_espacios = texto[:20] + " \n " + texto[20:]
    assert licencia.leer_clave(con_espacios, EQUIPO, publica)["negocio"] == "Panadería Sol"


def test_clave_de_otra_computadora_no_sirve(llaves):
    privada, publica = llaves
    with pytest.raises(licencia.ClaveInvalida, match="otra computadora"):
        licencia.leer_clave(clave(privada, equipo="AAAA-BBBB-CCCC"), EQUIPO, publica)


def test_clave_alterada_o_inventada_no_sirve(llaves):
    privada, publica = llaves
    _, datos, firma = clave(privada).split(".")
    otro = licencia._b64(b'{"equipo":"%s","negocio":"Yo","emitida":"2026-01-01","vence":null}' % EQUIPO.encode())
    with pytest.raises(licencia.ClaveInvalida, match="no es válida"):
        licencia.leer_clave(f"TIENDA1.{otro}.{firma}", EQUIPO, publica)
    falsa = Ed25519PrivateKey.generate()  # firmada por alguien que no es el vendedor
    with pytest.raises(licencia.ClaveInvalida, match="no es válida"):
        licencia.leer_clave(clave(falsa), EQUIPO, publica)
    with pytest.raises(licencia.ClaveInvalida, match="TIENDA1"):
        licencia.leer_clave("hola", EQUIPO, publica)


def test_clave_vencida(llaves):
    privada, publica = llaves
    with pytest.raises(licencia.ClaveInvalida, match="venció"):
        licencia.leer_clave(clave(privada, vence="2026-01-01"), EQUIPO, publica)


def test_sin_archivo_de_llave_publica_nunca_se_activa(tmp_path, llaves):
    privada, _ = llaves
    with pytest.raises(licencia.ClaveInvalida, match="falta el archivo"):
        licencia.leer_clave(clave(privada), EQUIPO, tmp_path / "no-esta.pem")


def test_prueba_de_7_dias_y_luego_no_deja_vender(tmp_path):
    lic = licencia.Licencias(tmp_path, equipo=EQUIPO)
    inicio = datetime(2026, 12, 1, 9, 0)
    e = lic.estado(inicio)
    assert e.puede_vender and e.dias_restantes == 7 and "quedan 7 días" in e.aviso
    assert "queda 1 día" in lic.estado(inicio + timedelta(days=6)).aviso
    fin = lic.estado(inicio + timedelta(days=7))
    assert not fin.puede_vender and "Terminó la prueba" in fin.aviso


def test_atrasar_el_reloj_no_alarga_la_prueba(tmp_path):
    lic = licencia.Licencias(tmp_path, equipo=EQUIPO)
    inicio = datetime(2026, 12, 1, 9, 0)
    lic.estado(inicio)
    lic.estado(inicio + timedelta(days=8))
    assert not lic.estado(inicio + timedelta(days=1)).puede_vender


def test_borrar_ajustes_no_reinicia_la_prueba(tmp_path, bd):
    from tienda import licencia as licencia_bd

    lic = licencia.Licencias(tmp_path, equipo=EQUIPO, inicio_guardado=lambda a: licencia_bd.inicio_de_prueba(bd, a))
    lic.estado(datetime(2026, 11, 1, 9, 0))
    (tmp_path / "ajustes.json").unlink()
    assert not lic.estado(datetime(2026, 12, 11)).puede_vender


def test_tienda_que_ya_tenia_ventas_recibe_sus_7_dias_al_actualizar(bd, surtido, tmp_path):
    from tienda import licencia as licencia_bd

    lic = licencia.Licencias(tmp_path, equipo=EQUIPO, inicio_guardado=lambda a: licencia_bd.inicio_de_prueba(bd, a))
    assert lic.estado().dias_restantes == 7


def test_la_practica_nunca_se_bloquea(tmp_path):
    lic = licencia.Licencias(tmp_path, ejemplo=True, equipo=EQUIPO)
    lic.estado(datetime(2026, 1, 1))
    assert lic.estado(datetime(2027, 1, 1)).puede_vender


def test_activar_licencia(tmp_path, llaves):
    privada, publica = llaves
    lic = licencia.Licencias(tmp_path, equipo=EQUIPO, llave_publica=publica)
    lic.estado(datetime(2026, 1, 1))
    e = lic.activar(clave(privada))
    assert e.activa and e.puede_vender and e.aviso is None
    with pytest.raises(licencia.ClaveInvalida):
        lic.activar(clave(privada, equipo="OTRA-COMP-UTER"))
    assert lic.estado().activa  # la buena sigue puesta


# ================================================================ PIN

def test_pin_se_guarda_como_huella(tmp_path):
    c = pin.Candado(tmp_path)
    c.poner("4821")
    texto = (tmp_path / "ajustes.json").read_text(encoding="utf-8")
    assert "4821" not in texto and c.puesto
    assert c.pase_vigente(c.comprobar("4821"))
    with pytest.raises(ValueError, match="incorrecto"):
        c.comprobar("0000")


@pytest.mark.parametrize("malo", ["12", "abcd", "123456789", ""])
def test_pin_debe_ser_de_4_a_8_numeros(tmp_path, malo):
    with pytest.raises(ValueError):
        pin.Candado(tmp_path).poner(malo)


def test_cinco_intentos_y_hay_que_esperar(tmp_path):
    c = pin.Candado(tmp_path)
    c.poner("4821")
    for i in range(5):
        with pytest.raises(ValueError, match="incorrecto"):
            c.comprobar("1111", ahora=100 + i)
    with pytest.raises(ValueError, match="Espera"):
        c.comprobar("4821", ahora=110)  # ni con el bueno
    assert c.comprobar("4821", ahora=100 + pin.ESPERA_S + 5)


def test_el_pase_se_cierra_tras_10_minutos_quieto(tmp_path):
    c = pin.Candado(tmp_path)
    c.poner("4821")
    pase = c.comprobar("4821", ahora=0)
    assert c.pase_vigente(pase, ahora=9 * 60)
    assert c.pase_vigente(pase, ahora=18 * 60)  # usarlo lo renueva
    assert not c.pase_vigente(pase, ahora=29 * 60)
    assert not c.pase_vigente("inventado", ahora=0)


@pytest.mark.parametrize("metodo, ruta, tipo", [
    ("GET", "/reportes", "pagina"), ("GET", "/productos", "pagina"), ("GET", "/ajustes", "pagina"),
    ("GET", "/api/reportes", "api"), ("GET", "/api/inventario", "api"), ("POST", "/api/inventario/5", "api"),
    ("POST", "/api/ventas/12/cancelar", "api"), ("POST", "/api/negocio", "api"), ("GET", "/api/ajustes", "api"),
    ("GET", "/vender", None), ("POST", "/api/ventas/cobrar", None), ("POST", "/api/inventario", None),
    ("GET", "/api/negocio", None), ("POST", "/api/ajustes/pin/entrar", None), ("GET", "/api/ajustes/avisos", None),
    ("POST", "/api/caja/cerrar", None), ("POST", "/api/mercancia", None), ("POST", "/api/celular/ventas", None),
])
def test_que_pide_pin(metodo, ruta, tipo):
    assert pin.protegida(metodo, ruta) == tipo


# ================================================================ en el programa (API)

@pytest.fixture
def programa(bd, surtido, llaves):
    app = crear_app(Configuracion(ip="192.168.1.50", llave=LLAVE, certificados=None), bd)
    app.state.licencias.llave_publica = llaves[1]
    app.state.licencias.equipo = EQUIPO
    return app


@pytest.fixture
def compu(programa):
    return TestClient(programa, client=("127.0.0.1", 50000))


@pytest.fixture
def celular(programa):
    return TestClient(programa, client=("192.168.1.77", 50000), headers={"X-Llave": LLAVE})


def test_ajustes_solo_en_la_compu(compu, celular):
    assert compu.get("/ajustes").status_code == 200
    assert compu.get("/api/ajustes").json()["licencia"]["dias_restantes"] == 7
    assert celular.get("/ajustes").status_code == 403
    assert celular.get("/api/ajustes").status_code == 403
    assert celular.post("/api/ajustes/celulares/desconectar").status_code == 403


def test_con_pin_las_pantallas_del_dueno_lo_piden(compu, surtido):
    recibo = compu.post("/api/ventas/cobrar", json=cobro(surtido["coca"], "op-pin-1")).json()
    assert compu.post("/api/ajustes/pin", json={"pin": "4821"}).status_code == 200
    otro = TestClient(compu.app, client=("127.0.0.1", 50001))  # otra persona, sin pase
    assert "PIN del dueño" in otro.get("/reportes").text
    assert otro.get(REP).status_code == 401
    assert otro.post(f"/api/ventas/{recibo['venta_id']}/cancelar", json={"motivo": "x"}).json()["pin"] is True
    assert otro.post("/api/ventas/cobrar", json=cobro(surtido["coca"], "op-pin-2")).status_code == 200  # vender sigue libre
    assert otro.post("/api/ajustes/pin/entrar", json={"pin": "0000"}).status_code == 403
    assert otro.post("/api/ajustes/pin/entrar", json={"pin": "4821"}).status_code == 200
    assert otro.get(REP).status_code == 200
    assert "PIN del dueño" not in otro.get("/reportes").text
    otro.post("/api/ajustes/pin/salir")
    assert otro.get(REP).status_code == 401


def test_quitar_el_pin_pide_el_pin(compu):
    compu.post("/api/ajustes/pin", json={"pin": "4821"})
    otro = TestClient(compu.app, client=("127.0.0.1", 50001))
    assert otro.post("/api/ajustes/pin", json={"pin": ""}).status_code == 401
    assert compu.post("/api/ajustes/pin", json={"pin": ""}).json() == {"pin": False}
    assert otro.get(REP).status_code == 200


def test_desconectar_celulares_cambia_la_llave(compu, celular, programa):
    assert celular.get("/api/celular/productos").status_code == 200
    compu.post("/api/ajustes/celulares/desconectar")
    assert celular.get("/api/celular/productos").status_code == 401
    nuevo = TestClient(programa, client=("192.168.1.77", 50000),
                       headers={"X-Llave": programa.state.estado.config.llave})
    assert nuevo.get("/api/celular/productos").status_code == 200


def test_desconectar_guarda_la_llave_nueva(bd, tmp_path):
    ruta = tmp_path / "llave.txt"
    ruta.write_text(LLAVE)
    app = crear_app(Configuracion(ip="1.2.3.4", llave=LLAVE, certificados=None, ruta_llave=ruta), bd)
    TestClient(app, client=("127.0.0.1", 1)).post("/api/ajustes/celulares/desconectar")
    assert ruta.read_text() == app.state.estado.config.llave != LLAVE


def _terminar_prueba(programa):
    programa.state.licencias.estado(datetime(2020, 1, 1))  # la prueba empezó hace mucho
    ajustes.cambiar(programa.state.licencias.carpeta, visto_hasta=None)
    programa.state.permiso_de_vender.olvidar()


def test_sin_licencia_no_cobra_pero_todo_se_consulta(compu, programa, surtido):
    _terminar_prueba(programa)
    r = compu.post("/api/ventas/cobrar", json=cobro(surtido["coca"], "op-lic-1"))
    assert r.status_code == 402 and "Terminó la prueba" in r.json()["detail"]
    assert compu.get(REP).status_code == 200
    assert compu.get("/api/caja").status_code == 200
    avisos = compu.get("/api/ajustes/avisos").json()["avisos"]
    assert avisos[0]["tipo"] == "licencia" and avisos[0]["grave"]


def test_sin_licencia_las_ventas_del_celular_si_entran(celular, programa, surtido):
    _terminar_prueba(programa)
    assert celular.get("/api/celular/productos").json()["licencia"]["puede_vender"] is False
    venta = {"id": "venta-celular-lic", "cuando": "2026-12-10 10:00:00", "celular": "cel-1", "total": 2200,
             "recibido": 2200, "renglones": [{"producto_id": surtido["coca"], "nombre": "Coca", "unidad": "pieza",
                                               "cantidad": 1, "precio": 2200}]}
    assert celular.post("/api/celular/ventas", json={"ventas": [venta]}).json()["guardadas"] == ["venta-celular-lic"]


def test_activar_licencia_desde_ajustes_deja_cobrar_al_momento(compu, programa, surtido, llaves):
    _terminar_prueba(programa)
    assert compu.post("/api/ajustes/licencia", json={"clave": "TIENDA1.mal.mal"}).status_code == 422
    r = compu.post("/api/ajustes/licencia", json={"clave": clave(llaves[0])})
    assert r.status_code == 200 and r.json()["activa"]
    assert compu.post("/api/ventas/cobrar", json=cobro(surtido["coca"], "op-lic-2")).status_code == 200


def test_elegir_usb_desde_ajustes(compu, tmp_path, monkeypatch):
    monkeypatch.setattr(respaldo_externo, "misma_computadora", lambda a, b: False)  # aquí todo vive en /tmp
    assert compu.post("/api/ajustes/respaldo", json={"ruta": "/no/existe"}).status_code == 422
    usb = tmp_path / "USB"
    usb.mkdir()
    r = compu.post("/api/ajustes/respaldo", json={"ruta": str(usb)})
    assert r.status_code == 200 and r.json()["destino"] == str(usb)


# ================================================================ abrir con Windows

def test_abrir_con_windows_pone_y_quita_el_archivo(tmp_path):
    inicio = tmp_path / "Startup"
    programa = Path("C:/Users/Ana/Escritorio/Tienda de papá/programa")
    arranque.poner(True, inicio, programa)
    assert arranque.activo(inicio)
    texto = (inicio / arranque.NOMBRE).read_bytes().decode("utf-8")
    assert "chcp 65001" in texto and "Tienda de papá" in texto and "\r\n" in texto
    arranque.poner(False, inicio)
    assert not arranque.activo(inicio)


# ================================================================ vigilante

class HijoFalso:
    def __init__(self, codigo):
        self.returncode = codigo
        self.muerto = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.muerto = True

    def wait(self, timeout=None):
        return self.returncode


def _vigilar(codigos):
    abiertos, avisos = [], []
    codigos = iter(codigos)

    def abrir(_):
        abiertos.append(1)
        return HijoFalso(next(codigos))

    reloj = iter(range(0, 10_000, 10))
    r = vigilante.vigilar(["x"], "u", avisos.append, abrir=abrir, esperar=lambda h, u: h.returncode,
                          dormir=lambda s: None, reloj=lambda: next(reloj))
    return r, len(abiertos), avisos


def test_vigilante_reabre_si_truena_y_para_al_cerrar_normal():
    assert _vigilar([1, 70, 0]) == (0, 3, [])


def test_vigilante_no_reintenta_lo_que_no_se_arregla_reiniciando():
    assert _vigilar([vigilante.NO_REINTENTAR]) == (vigilante.NO_REINTENTAR, 1, [])


def test_vigilante_se_rinde_si_truena_muchas_veces_seguidas():
    r, abiertos, avisos = _vigilar([1] * 20)
    assert r == 1 and abiertos == vigilante.MAX_REINICIOS + 1 and "varias veces" in avisos[0]


def test_vigilante_detiene_a_la_tienda_trabada():
    class Trabado(HijoFalso):
        def poll(self):
            return 9 if self.muerto else None

    hijo = Trabado(None)
    r = vigilante.cuidar(hijo, "u", revisar=lambda u: False, arranque_s=0, dormir=lambda s: None)
    assert r is None and hijo.muerto


def test_vigilante_espera_mientras_contesta():
    respuestas = iter([True, True, True])

    class Termina(HijoFalso):
        vueltas = 0

        def poll(self):
            self.vueltas += 1
            if self.vueltas > 6:
                self.returncode = 0
            return self.returncode

    r = vigilante.cuidar(Termina(None), "u", revisar=lambda u: next(respuestas, True), dormir=lambda s: None)
    assert r == 0


# ================================================================ revisión de salud

def test_base_danada_se_detecta_al_abrir(tmp_path):
    bd = tienda.abrir(tmp_path)
    bd.cerrar()
    ruta = tmp_path / tienda.ARCHIVO
    contenido = bytearray(ruta.read_bytes())
    contenido[4096:8192] = b"\xff" * 4096  # se "rompe" una página, como un disco que falla
    ruta.write_bytes(bytes(contenido))
    with pytest.raises(tienda.BaseDanada, match="Recuperar un respaldo"):
        tienda.abrir(tmp_path)


def test_tras_un_apagon_con_wal_pendiente_abre_bien(tmp_path):
    bd = tienda.abrir(tmp_path)
    with bd.transaccion() as con:
        con.execute("INSERT INTO clientes (nombre, creado) VALUES ('Ana', '2026-12-11 10:00:00')")
    # Copia "en caliente" de la base y su -wal, como quedaría si se va la luz con el programa abierto.
    apagon = tmp_path / "apagon"
    apagon.mkdir()
    for extra in ("", "-wal"):
        origen = tmp_path / (tienda.ARCHIVO + extra)
        if origen.exists():
            (apagon / origen.name).write_bytes(origen.read_bytes())
    bd.cerrar()
    assert tienda.sana(apagon / tienda.ARCHIVO)
    bd2 = tienda.abrir(apagon)
    with bd2.lectura() as con:
        assert con.execute("SELECT nombre FROM clientes").fetchone()[0] == "Ana"
    bd2.cerrar()


def test_archivo_que_no_es_base_de_datos(tmp_path):
    (tmp_path / tienda.ARCHIVO).write_bytes(b"esto no es sqlite" * 100)
    assert not tienda.sana(tmp_path / tienda.ARCHIVO)
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(tmp_path / tienda.ARCHIVO).execute("SELECT 1 FROM sqlite_master").fetchall()
