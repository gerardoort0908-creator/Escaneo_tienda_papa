"""La tienda en su propia ventana: se abre sin barra de navegador y, al cerrarla, se apaga."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import ventana


def test_comando_es_modo_aplicacion_con_perfil_propio(tmp_path):
    cmd = ventana.comando(Path("/x/msedge"), "http://localhost:8000/vender", tmp_path)
    assert cmd[0] == str(Path("/x/msedge"))
    assert "--app=http://localhost:8000/vender" in cmd
    assert f"--user-data-dir={tmp_path}" in cmd
    assert "--no-first-run" in cmd


def test_sin_candado_no_esta_abierta(tmp_path):
    assert not ventana.abierta(tmp_path)


def test_candado_de_windows_significa_abierta(tmp_path):
    (tmp_path / "lockfile").write_text("")
    assert ventana.abierta(tmp_path)


@pytest.mark.skipif(sys.platform == "win32", reason="enlaces de Mac/Linux")
def test_candado_de_mac_con_proceso_vivo_o_muerto(tmp_path):
    os.symlink(f"equipo-{os.getpid()}", tmp_path / "SingletonLock")
    assert ventana.abierta(tmp_path)
    os.remove(tmp_path / "SingletonLock")
    muerto = subprocess.Popen([sys.executable, "-c", "pass"])
    muerto.wait()
    os.symlink(f"equipo-{muerto.pid}", tmp_path / "SingletonLock")
    assert not ventana.abierta(tmp_path)  # candado viejo de un navegador que tronó


def test_sin_navegador_abre_el_normal(tmp_path, monkeypatch):
    abiertos = []
    monkeypatch.setattr(ventana, "buscar_navegador", lambda: None)
    monkeypatch.setattr(ventana.webbrowser, "open", abiertos.append)
    assert ventana.abrir("http://localhost:8000/vender", tmp_path / "perfil") is None
    assert abiertos == ["http://localhost:8000/vender"]


def test_busca_el_primero_que_existe(tmp_path, monkeypatch):
    edge = tmp_path / "msedge"
    edge.write_text("")
    monkeypatch.setattr(ventana, "candidatos", lambda: [tmp_path / "no-existe", edge])
    assert ventana.buscar_navegador() == edge


class _Proceso:
    def __init__(self):
        self.vivo = True

    def poll(self):
        return None if self.vivo else 0


def test_espera_hasta_que_se_cierra_la_ventana(tmp_path):
    """Edge a veces suelta el proceso que lanzamos y sigue con otro: manda el candado."""
    candado = tmp_path / "lockfile"
    proceso = _Proceso()
    listo = threading.Event()

    def esperar():
        ventana.esperar_cierre(proceso, tmp_path, pausa_s=0.02)
        listo.set()

    threading.Thread(target=esperar, daemon=True).start()
    candado.write_text("")
    time.sleep(0.1)
    proceso.vivo = False  # el proceso lanzado terminó...
    time.sleep(0.1)
    assert not listo.is_set()  # ...pero la ventana sigue abierta
    candado.unlink()
    assert listo.wait(2)


def test_si_el_navegador_no_arranca_no_se_queda_esperando(tmp_path):
    proceso = _Proceso()
    proceso.vivo = False
    inicio = time.monotonic()
    ventana.esperar_cierre(proceso, tmp_path, pausa_s=0.02)
    assert time.monotonic() - inicio < 1
