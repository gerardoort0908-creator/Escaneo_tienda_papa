"""La app del celular: se abre con el QR de "Conectar celular" y se instala en la pantalla de inicio.

Escanea o elige productos, cobra con cambio y guarda la venta en el celular, aunque la compu
esté apagada. Al prender la compu las ventas entran solas al programa (ventas, inventario,
reportes y corte de caja), cada una una sola vez aunque llegue repetida.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from tienda import productos, ventas
from tienda.nucleo.base_datos import BaseDatos
from tienda.nucleo.errores import ErrorTienda

ESTATICOS = Path(__file__).parent / "static"


class RenglonCelular(BaseModel):
    producto_id: int = Field(gt=0)
    nombre: str = Field(min_length=1, max_length=80)
    cantidad: int = Field(gt=0, le=100_000)
    precio: int = Field(gt=0, le=100_000_000)


class VentaCelular(BaseModel):
    id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    cuando: str = Field(min_length=19, max_length=19, description="AAAA-MM-DD HH:MM:SS, hora del celular")
    celular: str = Field(min_length=1, max_length=40)
    renglones: list[RenglonCelular] = Field(min_length=1, max_length=200)
    total: int = Field(gt=0)
    recibido: int = Field(gt=0)


class Paquete(BaseModel):
    # Hasta 5,000: un celular que vendió varios días sin la PC no debe quedarse atorado.
    ventas: list[VentaCelular] = Field(max_length=5000)


DE_A = 100  # ventas por transacción: rápido (un solo guardado en disco) sin detener la caja mucho rato


def crear_rutas(bd: BaseDatos | None, llave: Callable[[], str], exigir_llave: Callable[[Request], None],
                avisar: Callable[[dict], Awaitable[None]], *, ip: str = "",
                licencia: Callable[[], dict] | None = None) -> APIRouter:
    rutas = APIRouter()

    # ---- lo que abre el celular (se guarda en el celular para funcionar sin la compu)
    def _es_la_llave(k: str) -> bool:
        return bool(k) and secrets.compare_digest(k.encode(), llave().encode())

    @rutas.get("/celular", include_in_schema=False)
    def pagina(llave_dada: str = Query("", alias="llave", max_length=200)):
        # El iPhone lee el manifiesto en cuanto abre la página: ya debe traer la llave para
        # que el icono de inicio la guarde (la app instalada no comparte memoria con Safari).
        html = (ESTATICOS / "celular.html").read_text(encoding="utf-8")
        if _es_la_llave(llave_dada):
            html = html.replace('href="/celular.webmanifest"', f'href="/celular.webmanifest?k={llave()}"')
        return HTMLResponse(html)

    @rutas.get("/prueba", include_in_schema=False)
    def antes(request: Request):
        # Iconos que se agregaron a inicio cuando la app se llamaba "prueba".
        consulta = request.url.query
        return RedirectResponse("/celular" + (f"?{consulta}" if consulta else ""))

    @rutas.get("/celular-sw.js", include_in_schema=False)
    def trabajador():
        # Desde la raíz para que pueda atender /celular aunque la compu esté apagada.
        return FileResponse(ESTATICOS / "celular-sw.js", media_type="text/javascript",
                            headers={"Service-Worker-Allowed": "/"})

    @rutas.get("/celular.webmanifest", include_in_schema=False)
    def manifiesto(k: str = ""):
        # La app instalada en el iPhone no comparte memoria con Safari: le pasamos la llave al abrir.
        inicio = "/celular" + (f"?llave={llave()}" if _es_la_llave(k) else "")
        datos = {
            "name": "Tienda", "short_name": "Tienda", "lang": "es", "display": "standalone",
            "start_url": inicio, "scope": "/", "background_color": "#0A0A0B", "theme_color": "#0A0A0B",
            "icons": [{"src": "/static/celular-icono.png", "sizes": "512x512", "type": "image/png"}],
        }
        return Response(json.dumps(datos), media_type="application/manifest+json")

    @rutas.get("/api/celular/hola")
    def hola(request: Request):
        # Cuando la PC cambia de dirección, el celular prueba en el WiFi hasta que una le
        # contesta aquí con su misma llave: así sabe que es su PC y no otro aparato.
        exigir_llave(request)
        return {"tienda": True, "ip": ip}

    if bd is None:
        return rutas

    # ---- datos (con la llave del QR)
    @rutas.get("/api/celular/productos")
    def lista(request: Request):
        exigir_llave(request)
        return {"productos": [{"id": p.id, "nombre": p.nombre, "unidad": p.unidad, "precio": p.precio_venta,
                               "codigo": p.codigo}
                              for p in productos.buscar(bd, limite=100_000)],
                # Si terminó la prueba, el celular deja de cobrar ventas nuevas (las ya hechas sí se reciben).
                "licencia": licencia() if licencia else {"puede_vender": True, "aviso": None}}

    @rutas.post("/api/celular/ventas")
    async def recibir(paquete: Paquete, request: Request):
        exigir_llave(request)
        # Guardar cientos de ventas toma su tiempo: se hace en otro hilo para que la
        # pantalla de la computadora y los escaneos sigan respondiendo mientras tanto.
        guardadas, problemas, nuevas, total = await run_in_threadpool(_guardar_paquete, paquete)
        if nuevas:
            await avisar({"tipo": "ventas-celular", "nuevas": nuevas, "total": total})
        return {"guardadas": guardadas, "nuevas": nuevas, "problemas": problemas}

    def _guardar_paquete(paquete: Paquete) -> tuple[list[str], dict[str, str], int, int]:
        guardadas, problemas, nuevas, total = [], {}, 0, 0
        for inicio in range(0, len(paquete.ventas), DE_A):
            tanda_guardadas, tanda_nuevas, tanda_total = [], 0, 0
            with bd.transaccion():  # cada venta va en su propio "sub-paso": si una falla, las demás sí entran
                for v in paquete.ventas[inicio:inicio + DE_A]:
                    renglones = [ventas.DelCelular(r.producto_id, r.cantidad, r.precio) for r in v.renglones]
                    try:
                        venta_id, es_nueva = ventas.de_celular(bd, v.id, v.celular, v.cuando, renglones, v.recibido)
                    except ErrorTienda as error:  # p. ej. un producto que no existe: esa venta se queda en el celular
                        problemas[v.id] = str(error)
                        continue
                    tanda_guardadas.append(v.id)
                    if es_nueva:
                        tanda_nuevas += 1
                        tanda_total += ventas.obtener(bd, venta_id)["total"]
            # solo después de que la tanda quedó guardada en el disco se le confirma al celular
            guardadas += tanda_guardadas
            nuevas += tanda_nuevas
            total += tanda_total
        return guardadas, problemas, nuevas, total

    return rutas
