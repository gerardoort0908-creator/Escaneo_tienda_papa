"""Pantalla de Ajustes (solo en la computadora): respaldo fuera de la PC, celulares,
PIN del dueño, licencia y abrir con Windows. También los avisos de la barra de arriba."""

from __future__ import annotations

import secrets
import shutil
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from tienda.nucleo import respaldo_externo

from . import arranque
from .licencia import ClaveInvalida, Licencias
from .pin import COOKIE, Candado

POCO_ESPACIO = 1_000_000_000  # 1 GB


class Ruta(BaseModel):
    ruta: str = Field("", max_length=500)


class Pin(BaseModel):
    pin: str = Field(max_length=8)


class PinNuevo(BaseModel):
    pin: str | None = Field(None, max_length=8)  # None o "" lo quita


class Clave(BaseModel):
    clave: str = Field(min_length=10, max_length=2000)


class Inicio(BaseModel):
    activo: bool


def avisos(carpeta_datos: Path, licencias: Licencias, ejemplo: bool) -> list[dict]:
    """Lo que la barra de arriba debe avisar, del más importante al menos."""
    lista = []
    lic = licencias.estado()
    if lic.aviso:
        lista.append({"tipo": "licencia", "grave": not lic.puede_vender, "texto": lic.aviso})
    if not ejemplo:
        externo = respaldo_externo.estado(carpeta_datos)
        if externo["alerta"]:
            lista.append({"tipo": "respaldo", "grave": bool(externo["destino"]), "texto": externo["alerta"]})
    try:
        if shutil.disk_usage(carpeta_datos).free < POCO_ESPACIO:
            lista.append({"tipo": "disco", "grave": True,
                          "texto": "Queda poco espacio en el disco. Borra archivos que no uses para que los respaldos sigan."})
    except OSError:
        pass
    return lista


def crear_rutas(carpeta_datos: Path, exigir_local: Callable[[Request], None], licencias: Licencias,
                candado: Candado, cambiar_llave: Callable[[], None], *, ejemplo: bool,
                licencia_cambio: Callable[[], None] = lambda: None) -> APIRouter:
    rutas = APIRouter()

    def local(request: Request) -> None:
        exigir_local(request)

    @rutas.get("/api/ajustes")
    def todo(request: Request):
        local(request)
        return {
            "respaldo": respaldo_externo.estado(carpeta_datos) | {"sugerencias": respaldo_externo.sugerencias()},
            "pin": candado.puesto,
            "licencia": licencias.estado().json(),
            "inicio_con_windows": arranque.disponible() and arranque.activo(),
            "inicio_disponible": arranque.disponible(),
            "ejemplo": ejemplo,
        }

    @rutas.get("/api/ajustes/avisos")
    def barra(request: Request):
        local(request)
        return {"avisos": avisos(carpeta_datos, licencias, ejemplo)}

    # ---- respaldo fuera de la computadora
    @rutas.post("/api/ajustes/respaldo")
    async def elegir(datos: Ruta, request: Request):
        local(request)
        try:
            await run_in_threadpool(respaldo_externo.elegir, carpeta_datos, datos.ruta)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        return await run_in_threadpool(respaldo_externo.copiar, carpeta_datos)

    @rutas.post("/api/ajustes/respaldo/ahora")
    async def ahora(request: Request):
        local(request)
        return await run_in_threadpool(respaldo_externo.copiar, carpeta_datos)

    # ---- celulares
    @rutas.post("/api/ajustes/celulares/desconectar")
    def desconectar(request: Request):
        local(request)
        cambiar_llave()
        return {"ok": True}

    # ---- PIN del dueño
    @rutas.post("/api/ajustes/pin")
    def poner_pin(datos: PinNuevo, request: Request):
        local(request)
        if not datos.pin:
            candado.quitar()
            return {"pin": False}
        try:
            candado.poner(datos.pin)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        respuesta = JSONResponse({"pin": True})
        _dar_pase(respuesta, candado.comprobar(datos.pin))  # quien lo puso sigue adentro
        return respuesta

    @rutas.post("/api/ajustes/pin/entrar")
    def entrar(datos: Pin, request: Request):
        local(request)
        try:
            pase = candado.comprobar(datos.pin)
        except ValueError as e:
            raise HTTPException(status_code=403, detail=str(e)) from None
        respuesta = JSONResponse({"ok": True})
        _dar_pase(respuesta, pase)
        return respuesta

    @rutas.post("/api/ajustes/pin/salir")
    def salir(request: Request):
        local(request)
        candado.cerrar(request.cookies.get(COOKIE))
        respuesta = JSONResponse({"ok": True})
        respuesta.delete_cookie(COOKIE, path="/")
        return respuesta

    # ---- licencia
    @rutas.post("/api/ajustes/licencia")
    def activar(datos: Clave, request: Request):
        local(request)
        try:
            estado = licencias.activar(datos.clave).json()
            licencia_cambio()
            return estado
        except ClaveInvalida as e:
            raise HTTPException(status_code=422, detail=str(e)) from None

    # ---- abrir con Windows
    @rutas.post("/api/ajustes/inicio")
    def inicio(datos: Inicio, request: Request):
        local(request)
        if not arranque.disponible():
            raise HTTPException(status_code=422, detail="Esto solo funciona en Windows.")
        try:
            arranque.poner(datos.activo)
        except OSError:
            raise HTTPException(status_code=500, detail="Windows no dejó hacer el cambio.") from None
        return {"inicio_con_windows": arranque.activo()}

    return rutas


def _dar_pase(respuesta: JSONResponse, pase: str) -> None:
    respuesta.set_cookie(COOKIE, pase, httponly=True, samesite="strict", path="/")


def nueva_llave() -> str:
    return secrets.token_urlsafe(18)
