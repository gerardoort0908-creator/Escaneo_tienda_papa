"""La tienda en su propia ventana, como una aplicación normal.

Usa Edge (Windows) o Chrome/Edge (Mac) en "modo aplicación": una ventana sin barra
de dirección ni pestañas, con su propio perfil guardado en datos/ventana. Así no se
mezcla con el navegador de todos los días y se sabe cuándo la cerraron:
mientras la ventana está abierta, el navegador mantiene un archivo de candado
dentro de ese perfil; cuando se cierra, el candado desaparece y la tienda se apaga.

Si no hay ninguno de esos navegadores, se abre el navegador normal (como antes).
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path


def candidatos() -> list[Path]:
    if sys.platform == "win32":
        bases = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        return [Path(b) / sub for b in bases if b for sub in (
            r"Microsoft\Edge\Application\msedge.exe",
            r"Google\Chrome\Application\chrome.exe",
        )]
    if sys.platform == "darwin":
        return [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    return [Path("/usr/bin/microsoft-edge"), Path("/usr/bin/google-chrome"), Path("/usr/bin/chromium")]


def buscar_navegador() -> Path | None:
    return next((p for p in candidatos() if p.is_file()), None)


def comando(navegador: Path, url: str, perfil: Path) -> list[str]:
    return [
        str(navegador),
        f"--app={url}",
        f"--user-data-dir={perfil}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--start-maximized",
    ]


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # existe pero es de otro usuario
    return True


def abierta(perfil: Path) -> bool:
    """¿Sigue abierta alguna ventana con este perfil?

    En Windows el candado ("lockfile") lo borra el sistema en cuanto el navegador
    se cierra, aunque se haya trabado. En Mac es un enlace "equipo-pid" que puede
    quedar viejo si el navegador truena, así que se revisa que ese pid siga vivo.
    """
    if (perfil / "lockfile").exists():
        return True
    enlace = perfil / "SingletonLock"
    if not os.path.lexists(enlace):
        return False
    try:
        pid = int(os.readlink(enlace).rsplit("-", 1)[-1])
    except (OSError, ValueError):
        return True
    return _vivo(pid)


def abrir(url: str, perfil: Path) -> subprocess.Popen | None:
    """Abre la ventana. Devuelve None si no hay navegador para modo aplicación (se usó el normal)."""
    navegador = buscar_navegador()
    if navegador is None:
        webbrowser.open(url)
        return None
    perfil.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(comando(navegador, url, perfil))


def esperar_cierre(proceso: subprocess.Popen, perfil: Path, *, pausa_s: float = 1.0,
                   arranque_s: float = 15.0) -> None:
    """Regresa cuando ya no queda ninguna ventana de la tienda abierta."""
    limite = time.monotonic() + arranque_s
    while proceso.poll() is None and not abierta(perfil) and time.monotonic() < limite:
        time.sleep(0.2)  # esperar a que aparezca el candado
    while proceso.poll() is None or abierta(perfil):
        time.sleep(pausa_s)


def avisar(mensaje: str, titulo: str = "Tienda") -> None:
    """Aviso en pantalla cuando no hay ventana negra donde escribirlo."""
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(None, mensaje, titulo, 0x40)  # type: ignore[attr-defined]
            return
        except (AttributeError, OSError):
            pass
    print(mensaje)
