"""El vigilante: si el programa se cierra por un error o se queda trabado, lo vuelve a abrir.

iniciar.py arranca primero al vigilante, y el vigilante arranca la tienda de verdad
(el "hijo"). Si el hijo termina normal (se cerró la ventana, Ctrl+C) o con un problema
que no se arregla reiniciando (puerta ocupada, datos dañados), el vigilante también
termina. Si termina por un error, o deja de contestar por más de un minuto, se
vuelve a abrir. Si truena más de 5 veces en 10 minutos, avisa y deja de intentar
(algo más serio está pasando y reiniciar no lo arregla).
"""

from __future__ import annotations

import logging
import subprocess
import time
import urllib.request
from collections.abc import Callable, Sequence

NORMAL = 0
NO_REINTENTAR = 3  # el hijo ya avisó del problema y reiniciar no lo arreglaría
MAX_REINICIOS = 5
VENTANA_S = 600
ARRANQUE_S = 90     # tiempo para que el hijo empiece a contestar
REVISAR_CADA_S = 15
FALLOS_SEGUIDOS = 4  # 4 x 15 s = un minuto sin contestar

_log = logging.getLogger("vigilante")


def contesta(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status == 200
    except OSError:
        return False


def cuidar(hijo: subprocess.Popen, url: str, *, revisar: Callable[[str], bool] = contesta,
           arranque_s: float = ARRANQUE_S, cada_s: float = REVISAR_CADA_S, fallos: int = FALLOS_SEGUIDOS,
           dormir: Callable[[float], None] = time.sleep) -> int | None:
    """Espera a que el hijo termine; regresa su código. None = estaba trabado y se detuvo."""
    inicio = time.monotonic()
    vivo_alguna_vez = False
    seguidos = 0
    while hijo.poll() is None:
        dormir(cada_s)
        if hijo.poll() is not None:
            break
        if revisar(url):
            vivo_alguna_vez, seguidos = True, 0
            continue
        if not vivo_alguna_vez and time.monotonic() - inicio < arranque_s:
            continue  # todavía está arrancando
        seguidos += 1
        if seguidos >= fallos:
            _log.error("La tienda dejó de contestar; se reinicia")
            hijo.kill()
            hijo.wait()
            return None
    return hijo.returncode


def vigilar(comando: Sequence[str], url: str, avisar: Callable[[str], None], *,
            abrir: Callable[[Sequence[str]], subprocess.Popen] = subprocess.Popen,
            esperar: Callable[[subprocess.Popen, str], int | None] = cuidar,
            dormir: Callable[[float], None] = time.sleep, reloj: Callable[[], float] = time.monotonic) -> int:
    reinicios: list[float] = []
    while True:
        hijo = abrir(list(comando))
        try:
            codigo = esperar(hijo, url)
        except KeyboardInterrupt:  # Ctrl+C también le llega al hijo: se le espera a que guarde y cierre
            try:
                hijo.wait(timeout=15)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                hijo.kill()
            return NORMAL
        if codigo in (NORMAL, NO_REINTENTAR):
            return codigo
        ahora = reloj()
        reinicios = [t for t in reinicios if ahora - t < VENTANA_S] + [ahora]
        _log.warning("La tienda %s; reinicio %d", "estaba trabada" if codigo is None else f"se cerró sola (código {codigo})",
                     len(reinicios))
        if len(reinicios) > MAX_REINICIOS:
            avisar("La tienda se cerró varias veces seguidas y ya no se volverá a abrir sola.\n\n"
                   "Reinicia la computadora. Si vuelve a pasar, llama a quien instaló el programa y "
                   "dile que revise la carpeta datos\\registros.")
            return 1
        dormir(2)
