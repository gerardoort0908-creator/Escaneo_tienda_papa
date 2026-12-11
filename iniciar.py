"""Arranca el programa de la tienda.

Abre dos puertas en esta computadora:
- http://localhost:8000/vender    → la pantalla de vender (solo desde esta compu).
- https://<ip>:8443/celular       → el escáner del celular (https para que abra la cámara).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import secrets
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path


def _salida_sin_consola() -> None:
    """Con pythonw (ventana propia) no hay ventana negra: lo que se escribiría ahí va a un archivo."""
    if sys.stdout is None or sys.stderr is None:
        datos = Path(__file__).resolve().parent / "datos"
        datos.mkdir(exist_ok=True)
        archivo = open(datos / "consola.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or archivo
        sys.stderr = sys.stderr or archivo


_salida_sin_consola()


def _completar_dependencias() -> None:
    """Si una versión nueva del programa necesita algo más (como openpyxl para el Excel), se instala solo."""
    import importlib.util
    import subprocess

    if importlib.util.find_spec("openpyxl") is not None:
        return
    print("Instalando lo que necesita la versión nueva (solo esta vez)...")
    requisitos = Path(__file__).resolve().parent / "requirements.txt"
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(requisitos)], check=False)


_completar_dependencias()

import uvicorn  # noqa: E402

import tienda  # noqa: E402
from app import ejemplo, ventana, vigilante  # noqa: E402
from app.certificados import preparar_certificados  # noqa: E402
from app.main import Configuracion, crear_app  # noqa: E402
from app.puertos import liberar  # noqa: E402
from tienda.nucleo import respaldos  # noqa: E402
from tienda.nucleo.base_datos import BaseDatos  # noqa: E402
from app.red import ip_en_la_red  # noqa: E402

CARPETA = Path(__file__).resolve().parent
DATOS = CARPETA / "datos"
PERFIL_VENTANA = DATOS / "ventana"


def leer_o_crear_llave(ruta: Path) -> str:
    """La llave que autoriza a los celulares; se guarda para que el QR siga sirviendo."""
    if ruta.exists():
        llave = ruta.read_text(encoding="utf-8").strip()
        if len(llave) >= 16:
            return llave
    llave = secrets.token_urlsafe(18)
    ruta.write_text(llave, encoding="utf-8")
    return llave


def configurar_registro() -> None:
    DATOS.mkdir(exist_ok=True)
    archivo = RotatingFileHandler(DATOS / "escaner.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    archivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    registro = logging.getLogger("escaner")
    registro.setLevel(logging.INFO)
    registro.addHandler(archivo)


def servidores(config: Configuracion, bd: BaseDatos) -> list[uvicorn.Server]:
    app = crear_app(config, bd)
    assert config.certificados is not None
    http = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=config.puerto_http, log_level="warning",
                                       timeout_keep_alive=120))
    https = uvicorn.Server(
        uvicorn.Config(
            app, host="0.0.0.0", port=config.puerto_https, log_level="warning",
            timeout_keep_alive=120,  # el celular reusa la conexión segura: no repite el saludo TLS
            ssl_certfile=str(config.certificados.servidor),
            ssl_keyfile=str(config.certificados.servidor_llave),
        )
    )
    return [http, https]


async def servir(lista: list[uvicorn.Server]) -> None:
    await asyncio.gather(*(s.serve() for s in lista))


def responde(url: str, espera_s: float = 0.0) -> bool:
    """¿Contesta la tienda en esa dirección? Reintenta hasta espera_s segundos."""
    import urllib.request

    limite = time.monotonic() + espera_s
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return r.status == 200
        except OSError:
            if time.monotonic() >= limite:
                return False
            time.sleep(0.3)


def en_ventana(lista: list[uvicorn.Server], url: str) -> None:
    """La tienda vive mientras su ventana esté abierta; al cerrarla se apaga."""
    errores: list[BaseException] = []

    def correr() -> None:
        try:
            asyncio.run(servir(lista))
        except BaseException as e:  # noqa: BLE001 — se avisa abajo
            errores.append(e)

    hilo = threading.Thread(target=correr, name="servidor", daemon=True)
    hilo.start()
    if not responde(url, espera_s=30) or errores:
        ventana.avisar("No se pudo arrancar la tienda: otra ventana o programa está usando la puerta 8000 u 8443.\n\n"
                       "Cierra las otras ventanas del programa (o reinicia la computadora) y vuelve a intentar.")
        sys.exit(vigilante.NO_REINTENTAR)
    proceso = ventana.abrir(url, PERFIL_VENTANA)

    def si_se_cae() -> None:
        """Si la tienda truena con la ventana abierta, se sale con error para que el vigilante la reabra."""
        hilo.join()
        if not any(s.should_exit for s in lista):
            logging.getLogger("escaner").error("El servidor se detuvo con la ventana abierta: %r", errores)
            if proceso is not None:
                proceso.terminate()
            os._exit(70)

    threading.Thread(target=si_se_cae, name="si-se-cae", daemon=True).start()
    if proceso is None:  # sin Edge/Chrome: se abrió el navegador normal y la tienda sigue como antes
        hilo.join()
        return
    ventana.esperar_cierre(proceso, PERFIL_VENTANA)
    print("  Se cerró la ventana: apagando la tienda.")
    for s in lista:
        s.should_exit = True
    hilo.join(timeout=10)


def con_vigilante() -> int:
    """Arranca la tienda como "hijo" y la vuelve a abrir si se cierra por un error o se traba."""
    DATOS.mkdir(exist_ok=True)
    archivo = RotatingFileHandler(DATOS / "vigilante.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
    archivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    registro = logging.getLogger("vigilante")
    registro.setLevel(logging.INFO)
    registro.addHandler(archivo)
    comando = [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], "--hijo"]
    return vigilante.vigilar(comando, "http://127.0.0.1:8000/api/hora", ventana.avisar)


def main() -> None:
    parser = argparse.ArgumentParser(description="Programa de la tienda")
    parser.add_argument("--ip", help="Usar esta IP en lugar de detectarla")
    parser.add_argument("--sin-navegador", action="store_true", help="No abrir la pantalla al arrancar")
    parser.add_argument("--ejemplo", action="store_true",
                        help="Probar con productos de ejemplo (se guarda aparte, en datos/ejemplo)")
    parser.add_argument("--ventana", action="store_true",
                        help="Abrir en su propia ventana (sin ventana negra); al cerrarla se apaga la tienda")
    parser.add_argument("--sin-vigilante", action="store_true",
                        help="No volver a abrir solo si se cierra por un error (para pruebas)")
    parser.add_argument("--hijo", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if not (args.hijo or args.sin_vigilante):
        sys.exit(con_vigilante())

    if args.ventana and responde("http://127.0.0.1:8000/vender"):
        ventana.abrir("http://localhost:8000/vender", PERFIL_VENTANA)  # ya estaba prendida: solo mostrarla
        return
    problema = liberar([8000, 8443])
    if problema:
        if args.ventana:
            ventana.avisar(f"No se pudo arrancar la tienda.\n\n{problema}")
        print(f"\n  No se pudo arrancar. {problema}\n")
        sys.exit(vigilante.NO_REINTENTAR)
    configurar_registro()
    carpeta = DATOS / "ejemplo" if args.ejemplo else DATOS
    try:
        bd = tienda.abrir(carpeta)
    except tienda.BaseDanada as e:
        ventana.avisar(str(e))
        sys.exit(vigilante.NO_REINTENTAR)
    if args.ejemplo:
        ejemplo.cargar(bd)
    ip = args.ip or ip_en_la_red()
    config = Configuracion(
        ip=ip,
        # La práctica tiene su propia llave: un celular conectado a la práctica no puede
        # mandar sus ventas de prueba a la tienda de verdad (ni al revés).
        llave=leer_o_crear_llave(carpeta / "llave.txt"),
        ruta_llave=carpeta / "llave.txt",
        certificados=preparar_certificados(DATOS / "certificados", ip),
        ejemplo=args.ejemplo,
    )
    print()
    print("  La tienda está funcionando." + ("  (MODO EJEMPLO: nada de esto es real)" if args.ejemplo else ""))
    print(f"  Pantalla de la computadora: http://localhost:{config.puerto_http}/vender")
    print(f"  Dirección para el celular:  https://{ip}:{config.puerto_https}/celular")
    if ip == "127.0.0.1":
        print("  OJO: esta computadora no parece estar en un WiFi; el celular no la va a encontrar.")
    lista = servidores(config, bd)
    respaldos.vigilar(bd, carpeta / "respaldos")  # el del día, aunque el programa quede prendido días
    try:
        _servir(args, lista, config)
    finally:
        bd.cerrar()


def _servir(args: argparse.Namespace, lista: list[uvicorn.Server], config: Configuracion) -> None:
    if args.ventana:
        print("  En su propia ventana: al cerrarla se apaga la tienda.\n")
        en_ventana(lista, f"http://localhost:{config.puerto_http}/vender")
        return
    print("  Para apagarlo cierra esta ventana o presiona Ctrl+C.")
    print()
    if not args.sin_navegador:
        threading.Timer(1.5, webbrowser.open, args=(f"http://localhost:{config.puerto_http}/vender",)).start()
    try:
        asyncio.run(servir(lista))
    except KeyboardInterrupt:
        pass
    except (OSError, SystemExit):
        print("\n  No se pudo arrancar: otra ventana o programa está usando la puerta 8000 u 8443."
              "\n  Cierra las otras ventanas del programa (o reinicia la computadora) y vuelve a intentar.")
        sys.exit(vigilante.NO_REINTENTAR)


if __name__ == "__main__":
    main()
