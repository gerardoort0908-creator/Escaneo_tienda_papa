"""El servidor: páginas para el celular y la computadora, y la ruta que recibe escaneos."""

from __future__ import annotations

import io
import re
import secrets
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import segno
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from tienda import productos
from tienda.nucleo import reloj
from tienda.nucleo.base_datos import BaseDatos
from tienda.nucleo.errores import ErrorTienda

from .certificados import RutasCertificados, sello_en_der
from .codigos import CodigoInvalido, normalizar
from .escaneos import Escaneo, Pantallas, RegistroEscaneos, ahora_ms, mensaje_de, registro
from .red import es_ip_local
from . import ajustes_rutas, compras, fiado_caja, inventario, negocio as negocio_mod, reportes_rutas, vender_celular
from .licencia import Licencias
from .pin import COOKIE as COOKIE_PIN, Candado, protegida
from .vender import Celular, crear_rutas, error_de_tienda, producto_json

ESTATICOS = Path(__file__).parent / "static"
LOCALES = {"127.0.0.1", "::1"}


@dataclass
class Configuracion:
    ip: str
    llave: str
    certificados: RutasCertificados | None
    puerto_http: int = 8000
    puerto_https: int = 8443
    ejemplo: bool = False  # datos de práctica, guardados aparte
    ruta_llave: Path | None = None  # dónde se guarda la llave (para cambiarla desde Ajustes)

    @property
    def url_celular(self) -> str:
        return f"https://{self.ip}:{self.puerto_https}/celular?llave={self.llave}"

    @property
    def url_sello(self) -> str:
        return f"http://{self.ip}:{self.puerto_http}/sello"


@dataclass
class Estado:
    config: Configuracion
    escaneos: RegistroEscaneos = field(default_factory=RegistroEscaneos)
    pantallas: Pantallas = field(default_factory=Pantallas)
    celular: Celular = field(default_factory=Celular)
    bd: BaseDatos | None = None


class EscaneoEntrante(BaseModel):
    id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    codigo: str = Field(min_length=1, max_length=64)
    formato: str = Field(min_length=1, max_length=20)
    t_detectado: float = Field(description="ms, ya corregido al reloj de la computadora")


def _es_local(host: str | None) -> bool:
    return host in LOCALES


def origen_de_la_tienda(origen: str | None, puerto_https: int) -> bool:
    """True si quien pregunta es la app del celular guardada con otra dirección de esta PC.

    El icono del celular se queda con la dirección que tenía la PC al escanear el QR
    (por ejemplo https://192.168.100.229:8443). Si el módem le da otro número a la PC,
    la app la busca y le habla a la dirección nueva: el navegador solo lo permite si
    la PC contesta que esa dirección vieja también es de la tienda. Solo aceptamos
    direcciones del WiFi casero con la puerta segura; los datos además piden la llave.
    """
    if not origen:
        return False
    m = re.fullmatch(r"https://([0-9.]+):(\d{1,5})", origen)
    return bool(m) and int(m.group(2)) == puerto_https and es_ip_local(m.group(1))


def _permisos_otra_direccion(origen: str) -> dict[str, str]:
    return {
        "Access-Control-Allow-Origin": origen,
        "Access-Control-Allow-Methods": "GET, POST",
        "Access-Control-Allow-Headers": "Content-Type, X-Llave",
        "Access-Control-Allow-Private-Network": "true",  # Chrome lo pide entre equipos del WiFi
        "Access-Control-Max-Age": "600",
        "Vary": "Origin",
    }


def _exigir_local(request: Request) -> None:
    if not _es_local(request.client.host if request.client else None):
        raise HTTPException(status_code=403, detail="Solo desde la computadora de la tienda")


def _exigir_llave(request: Request, estado: Estado) -> None:
    dada = request.headers.get("x-llave", "")
    if not secrets.compare_digest(dada.encode(), estado.config.llave.encode()):
        raise HTTPException(status_code=401, detail="Llave incorrecta: vuelve a escanear el QR")


_COBROS = {"/api/ventas/cobrar", "/api/ventas/fiar"}


def _primer_registro(bd: BaseDatos) -> datetime | None:
    """La venta más vieja guardada: la prueba no puede empezar después de ella."""
    with bd.lectura() as con:
        fila = con.execute("SELECT MIN(cuando) AS c FROM ventas").fetchone()
    try:
        return datetime.strptime(fila["c"], reloj.FORMATO) if fila and fila["c"] else None
    except ValueError:
        return None


class _PermisoDeVender:
    """La licencia se revisa al cobrar; se recuerda un minuto para no leer el archivo en cada venta."""

    def __init__(self, licencias: Licencias) -> None:
        self._licencias = licencias
        self._estado = None
        self._cuando = 0.0

    def estado(self):
        if self._estado is None or time.monotonic() - self._cuando > 60:
            self._estado, self._cuando = self._licencias.estado(), time.monotonic()
        return self._estado

    def olvidar(self) -> None:
        self._estado = None

    def puede(self) -> bool:
        return self.estado().puede_vender

    def aviso(self) -> str:
        return self.estado().aviso or ""


def crear_app(config: Configuracion, bd: BaseDatos | None = None) -> FastAPI:
    """Sin base de datos solo funciona la prueba del escáner; con ella, también Vender."""
    app = FastAPI(title="Tienda", docs_url=None, redoc_url=None, openapi_url=None)
    estado = Estado(config, bd=bd)
    app.state.estado = estado

    @app.middleware("http")
    async def sin_cache(request: Request, call_next):
        origen = request.headers.get("origin")
        de_la_tienda = origen_de_la_tienda(origen, config.puerto_https)
        if request.method == "OPTIONS" and de_la_tienda and "access-control-request-method" in request.headers:
            return Response(status_code=204, headers=_permisos_otra_direccion(origen))
        respuesta = await call_next(request)
        respuesta.headers["Cache-Control"] = "no-store"
        if de_la_tienda:
            respuesta.headers.update(_permisos_otra_direccion(origen))
        return respuesta

    app.mount("/static", StaticFiles(directory=ESTATICOS), name="static")

    if bd is not None and bd.ruta != ":memory:":
        carpeta_datos = Path(bd.ruta).parent
    else:  # pruebas o solo escáner: nada se guarda junto al programa
        carpeta_datos = Path(tempfile.mkdtemp(prefix="tienda-"))
    negocio = negocio_mod.Negocio(carpeta_datos, ejemplo=config.ejemplo)
    app.state.negocio = negocio
    app.include_router(negocio_mod.crear_rutas(negocio, _exigir_local))

    licencias = Licencias(carpeta_datos, ejemplo=config.ejemplo,
                          primer_registro=(lambda: _primer_registro(bd)) if bd is not None else None)
    candado = Candado(carpeta_datos)
    app.state.licencias, app.state.candado = licencias, candado
    permiso = _PermisoDeVender(licencias)
    app.state.permiso_de_vender = permiso

    def cambiar_llave() -> None:
        """Desconecta todos los celulares: la llave vieja deja de servir y hay que escanear el QR nuevo."""
        config.llave = ajustes_rutas.nueva_llave()
        if config.ruta_llave is not None:
            config.ruta_llave.write_text(config.llave, encoding="utf-8")
        registro.warning("Se desconectaron todos los celulares (llave nueva)")

    app.include_router(ajustes_rutas.crear_rutas(carpeta_datos, _exigir_local, licencias, candado, cambiar_llave,
                                                 ejemplo=config.ejemplo, licencia_cambio=permiso.olvidar))

    @app.middleware("http")
    async def candados(request: Request, call_next):
        """PIN del dueño (si está puesto) y licencia (para registrar ventas nuevas en la PC)."""
        ruta, metodo = request.url.path, request.method
        tipo = protegida(metodo, ruta)
        if tipo and candado.puesto and not candado.pase_vigente(request.cookies.get(COOKIE_PIN)):
            if tipo == "pagina":
                return FileResponse(ESTATICOS / "pin.html", headers={"Cache-Control": "no-store"})
            return JSONResponse({"detail": "Esto lo autoriza el dueño: escribe el PIN.", "pin": True}, status_code=401)
        if metodo == "POST" and ruta in _COBROS and not permiso.puede():
            return JSONResponse({"detail": permiso.aviso(), "licencia": True}, status_code=402)
        return await call_next(request)

    @app.get("/ajustes", include_in_schema=False)
    async def pagina_ajustes(request: Request):
        _exigir_local(request)
        return FileResponse(ESTATICOS / "ajustes.html")

    @app.get("/bienvenida", include_in_schema=False)
    async def bienvenida(request: Request):
        """Primera vez: nombre del negocio, giro y si vende a crédito. Después sirve para cambiarlos."""
        _exigir_local(request)
        return FileResponse(ESTATICOS / "bienvenida.html")

    @app.get("/", include_in_schema=False)
    async def inicio(request: Request):
        principal = "/vender" if bd is not None else "/pantalla"
        if bd is not None and not negocio.configurado:
            principal = "/bienvenida"
        destino = principal if _es_local(request.client.host if request.client else None) else "/celular"
        return RedirectResponse(destino)

    @app.get("/pantalla", include_in_schema=False)
    async def pantalla(request: Request):
        _exigir_local(request)
        return FileResponse(ESTATICOS / "pantalla.html")

    @app.get("/vender", include_in_schema=False)
    async def vender(request: Request):
        _exigir_local(request)
        if bd is None:
            raise HTTPException(status_code=404)
        return FileResponse(ESTATICOS / "vender.html")

    @app.get("/productos", include_in_schema=False)
    async def pagina_productos(request: Request):
        _exigir_local(request)
        if bd is None:
            raise HTTPException(status_code=404)
        return FileResponse(ESTATICOS / "productos.html")

    @app.get("/mercancia", include_in_schema=False)
    async def pagina_mercancia(request: Request):
        _exigir_local(request)
        if bd is None:
            raise HTTPException(status_code=404)
        return FileResponse(ESTATICOS / "mercancia.html")

    @app.get("/fiado", include_in_schema=False)
    async def pagina_fiado(request: Request):
        _exigir_local(request)
        if bd is None:
            raise HTTPException(status_code=404)
        return FileResponse(ESTATICOS / "fiado.html")

    @app.get("/caja", include_in_schema=False)
    async def pagina_caja(request: Request):
        _exigir_local(request)
        if bd is None:
            raise HTTPException(status_code=404)
        return FileResponse(ESTATICOS / "caja.html")

    @app.get("/reportes", include_in_schema=False)
    async def pagina_reportes(request: Request):
        _exigir_local(request)
        if bd is None:
            raise HTTPException(status_code=404)
        return FileResponse(ESTATICOS / "reportes.html")

    @app.get("/sello", include_in_schema=False)
    async def guia_sello():
        return FileResponse(ESTATICOS / "sello.html")

    @app.get("/sello-tienda.crt", include_in_schema=False)
    async def descargar_sello():
        if config.certificados is None:
            raise HTTPException(status_code=404)
        return Response(
            sello_en_der(config.certificados),
            media_type="application/x-x509-ca-cert",
            headers={"Content-Disposition": 'attachment; filename="sello-tienda.crt"'},
        )

    @app.get("/api/info")
    async def info(request: Request):
        _exigir_local(request)
        return {
            "ip": config.ip,
            "url_celular": config.url_celular,
            "url_sello": config.url_sello,
            "en_wifi": config.ip != "127.0.0.1",
        }

    @app.get("/api/qr.svg")
    async def qr(request: Request, que: str = "celular"):
        _exigir_local(request)
        url = config.url_sello if que == "sello" else config.url_celular
        salida = io.BytesIO()
        segno.make(url, error="m").save(salida, kind="svg", scale=8, border=2, dark="#151412", light="#f4efe4")
        return Response(salida.getvalue(), media_type="image/svg+xml")

    @app.get("/api/hora")
    async def hora(request: Request):
        """El celular la pide cada 2 s: así sabe cuánto se desfasa su reloj y la compu sabe que está conectado."""
        if not _es_local(request.client.host if request.client else None):
            estado.celular.saludo()
        return {"ts": ahora_ms()}

    @app.post("/api/escaneo")
    async def recibir(entrada: EscaneoEntrante, request: Request):
        _exigir_llave(request, estado)
        t_recibido = ahora_ms()
        try:
            codigo, formato = normalizar(entrada.codigo, entrada.formato)
        except CodigoInvalido as error:
            registro.info("Rechazado %s (%s): %s", entrada.codigo, entrada.formato, error)
            raise HTTPException(status_code=422, detail=str(error)) from error
        escaneo = Escaneo(entrada.id, codigo, formato, entrada.t_detectado, t_recibido)
        nuevo = estado.escaneos.agregar(escaneo)
        if nuevo:
            registro.info("Escaneo %s %s (%s)", escaneo.id, codigo, formato)
            mensaje = mensaje_de(escaneo)
            if bd is not None:
                # En otro hilo: si la base está ocupada (un reporte grande), el servidor no se congela.
                producto = await run_in_threadpool(productos.por_codigo, bd, codigo)
                mensaje["producto"] = producto_json(producto) if producto else None
            await estado.pantallas.avisar(mensaje)
        return {"id": entrada.id, "codigo": codigo, "duplicado": not nuevo, "pantallas": estado.pantallas.cuantas}

    @app.websocket("/ws/pantalla")
    async def ws_pantalla(ws: WebSocket):
        if not _es_local(ws.client.host if ws.client else None):
            await ws.close(code=1008)
            return
        await ws.accept()
        estado.pantallas.conectar(ws)
        try:
            while True:
                mensaje = await ws.receive_json()
                if mensaje.get("tipo") == "mostrado":
                    registro.info(
                        "Mostrado %s en %.0f ms", mensaje.get("id"), float(mensaje.get("latencia_ms", 0))
                    )
        except (WebSocketDisconnect, ValueError):
            pass
        finally:
            estado.pantallas.desconectar(ws)

    app.include_router(vender_celular.crear_rutas(
        bd, lambda: config.llave, lambda r: _exigir_llave(r, estado), estado.pantallas.avisar, ip=config.ip,
        licencia=lambda: {"puede_vender": permiso.puede(), "aviso": permiso.aviso()}))
    if bd is not None:
        app.add_exception_handler(ErrorTienda, error_de_tienda)
        app.include_router(crear_rutas(bd, _exigir_local, estado.celular, ejemplo=config.ejemplo))
        app.include_router(inventario.crear_rutas(bd, _exigir_local))
        app.include_router(fiado_caja.crear_rutas(bd, _exigir_local))
        app.include_router(reportes_rutas.crear_rutas(bd, _exigir_local))
        app.include_router(compras.crear_rutas(bd, _exigir_local))
        app.include_router(compras.crear_rutas_celular(bd, lambda r: _exigir_llave(r, estado), lambda: config.llave))

    return app
