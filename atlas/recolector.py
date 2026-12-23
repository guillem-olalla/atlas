"""Recolector de eventos: POST /evento, GET /flujo (SSE) y GET /estado.

Solo existe si ATLAS_EMISORES_FILE dice donde esta el archivo de emisores (ver emisores.py). Sin esa
variable, el servicio no tiene estas rutas, no abre ninguna base y responde lo mismo que antes.

    POST /evento   Authorization: Bearer <token del emisor>, y un evento JSON (ver evento.py).
                   201 nuevo, 200 repetido, 400 no es JSON, 401 sin token valido, 403 origen de otro,
                   408 cuerpo demasiado lento, 413 grande, 422 campo o valor no permitido, 429 demasiado
                   rapido y 503 sin almacen o sin archivo de emisores.
    GET /flujo     Eventos segun llegan. `?desde=ID` o la cabecera Last-Event-ID, que el navegador manda
                   solo al reconectar, siguen justo despues de ese id. Sin ninguno, desde ahora.
    GET /estado    Resumen de las ultimas `?horas=` (24; hasta 720). Lo que no se sabe es null, nunca 0.

El flujo no tiene colas: cada cliente es un numero, el id del ultimo evento que se le mando, y lee de la
base lo que le falta. Por eso uno lento no gasta memoria ni frena a los demas, y reconectar es lo mismo
que seguir. Al que lleva dos latidos atascado en el mismo envio se le corta, para que no ocupe un sitio.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from time import monotonic

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .almacen import Almacen, SinAlmacen
from .emisores import Emisores, ErrorEmisores, Ritmo
from .evento import MAX_BYTES, Rechazo, validar

log = logging.getLogger("atlas")
SIN_CACHE = {"Cache-Control": "no-store"}
MAX_CLIENTES = 20
LATIDO = 15.0  # segundos
TICS_PURGA = 240  # una hora de latidos
TICS_REABRIR = 4  # un minuto
PAGINA = 200
RECIENTES = 50
MAX_HORAS = 720


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def _json(cuerpo: dict, estado: int = 200, **cabeceras: str) -> JSONResponse:
    return JSONResponse(cuerpo, status_code=estado, headers={**SIN_CACHE, **cabeceras})


class SinRastroDeEventos(logging.Filter):
    """El registro de accesos de uvicorn escribe la URL entera. Las del recolector no se apuntan: son
    muchas, y un emisor mal hecho podria llevar el token en la suya."""

    def filter(self, registro: logging.LogRecord) -> bool:
        ruta = registro.args[2] if isinstance(registro.args, tuple) and len(registro.args) > 2 else ""
        return not str(ruta).startswith(("/evento", "/flujo", "/estado"))


class Cliente:
    def __init__(self, cursor: int):
        self.cursor = cursor
        self.aviso = asyncio.Event()
        self.latido = False
        self.enviando = False
        self.tics = 0
        self.tarea: asyncio.Task | None = None


class Recolector:
    def __init__(
        self,
        emisores: Emisores,
        almacen: Almacen,
        *,
        modelos: frozenset[str] = frozenset(),
        reloj: Callable[[], datetime] = ahora_utc,
        cronometro: Callable[[], float] = monotonic,
        dormir: Callable[[float], Awaitable] = asyncio.sleep,
        max_clientes: int = MAX_CLIENTES,
        espera_cuerpo: float = 5.0,
    ):
        self.emisores = emisores
        self.almacen = almacen
        self._modelos = modelos
        self._reloj = reloj
        self._ritmo = Ritmo(cronometro)
        self._dormir = dormir
        self._max_clientes = max_clientes
        self._espera_cuerpo = espera_cuerpo
        self._clientes: set[Cliente] = set()
        self._cuentas: dict[str, Counter] = {}
        self._sin_permiso = 0
        self._tics = 0
        self._bucle: asyncio.Task | None = None
        self.declaradas: Callable[[], set[str] | None] = lambda: None  # la pone servidor.py

    def rutas(self) -> list[Route]:
        rutas = [
            Route("/evento", self._evento, methods=["POST"]),
            Route("/flujo", self._flujo, methods=["GET"]),
            Route("/estado", self._estado, methods=["GET"]),
        ]
        rutas[1].methods.discard("HEAD")  # Starlette la suma a GET, y aqui dejaria un flujo abierto
        return rutas

    # ---------- vida ----------

    async def arrancar(self) -> None:
        self._bucle = asyncio.create_task(self._latir())

    async def parar(self) -> None:
        tareas = [t for t in (self._bucle, *(c.tarea for c in self._clientes)) if t]
        for t in tareas:
            t.cancel()
        await asyncio.gather(*tareas, return_exceptions=True)
        await self.almacen.cerrar()

    async def _latir(self) -> None:
        await self.almacen.abrir()
        while True:
            try:
                await self.tic()
            except Exception as e:  # el latido no se para por un fallo suelto
                log.warning("fallo en el latido del recolector: %s", type(e).__name__)
            await self._dormir(LATIDO)

    async def tic(self) -> None:
        """Lo que se hace en cada latido. Los tests lo llaman a mano, sin esperar."""
        for c in list(self._clientes):
            c.tics = c.tics + 1 if c.enviando else 0
            if c.tics >= 2 and c.tarea:
                c.tarea.cancel()
            c.latido = True
            c.aviso.set()
        if self.almacen.error and self._tics % TICS_REABRIR == 0 and self._tics:
            await self.almacen.abrir()
        if self._tics % TICS_PURGA == 0 and not self.almacen.error:
            try:
                await self.almacen.purgar()
            except SinAlmacen as e:
                log.warning("no se pudo purgar: %s", e)
        self._tics += 1

    # ---------- POST /evento ----------

    async def _cuerpo(self, request: Request) -> bytes:
        largo = request.headers.get("content-length", "0")
        if not (largo.isascii() and largo.isdigit() and len(largo) <= 6 and int(largo) <= MAX_BYTES):
            raise Rechazo("cuerpo demasiado grande", estado=413)
        cuerpo = b""
        try:
            async with asyncio.timeout(self._espera_cuerpo):
                async for trozo in request.stream():
                    cuerpo += trozo
                    if len(cuerpo) > MAX_BYTES:
                        raise Rechazo("cuerpo demasiado grande", estado=413)
        except TimeoutError:
            raise Rechazo("cuerpo demasiado lento", estado=408) from None
        except ClientDisconnect:
            raise Rechazo("envio cortado", estado=400) from None
        return cuerpo

    async def _evento(self, request: Request) -> Response:
        try:
            emisor = self.emisores.identificar(request.headers.get("authorization"))
        except ErrorEmisores:
            return _json({"error": "recolector sin emisores: revisa su archivo"}, 503)
        if emisor is None:
            self._sin_permiso += 1
            return _json({"error": "sin permiso"}, 401, **{"WWW-Authenticate": "Bearer"})
        cuentas = self._cuentas.setdefault(emisor.nombre, Counter())
        if not self._ritmo.deja(emisor.nombre):
            cuentas["frenados"] += 1
            return _json({"error": "demasiados eventos"}, 429, **{"Retry-After": "1"})
        try:
            evento = validar(await self._cuerpo(request), self._reloj(), self._modelos)
            if evento["origen"] not in emisor.origenes:
                raise Rechazo("origen de otro emisor", "origen", estado=403)
            ident, nuevo = await self.almacen.guardar(emisor.nombre, evento)
        except Rechazo as e:
            cuentas["rechazados"] += 1
            return _json({"error": e.motivo, "campo": e.campo}, e.estado)
        except SinAlmacen:
            cuentas["sin_guardar"] += 1
            return _json({"error": "no se ha podido guardar"}, 503, **{"Retry-After": "60"})
        cuentas["guardados" if nuevo else "repetidos"] += 1
        if nuevo:
            for c in self._clientes:
                c.aviso.set()
        return _json({"id": ident, "nuevo": nuevo}, 201 if nuevo else 200)

    # ---------- GET /flujo ----------

    async def _flujo(self, request: Request) -> Response:
        # La cabecera manda: al reconectar, el navegador repite la URL con el `desde` del principio.
        pedido = request.headers.get("last-event-id") or request.query_params.get("desde")
        if pedido is not None and not (pedido.isascii() and pedido.isdigit() and len(pedido) <= 15):
            return _json({"error": "desde tiene que ser un numero"}, 400)
        if len(self._clientes) >= self._max_clientes:
            return _json({"error": "demasiados clientes en el flujo"}, 503, **{"Retry-After": "30"})
        cliente = Cliente(0)
        self._clientes.add(cliente)  # ocupa el sitio antes de esperar a la base
        try:
            ultimo = await self.almacen.ultimo_id()
        except BaseException as e:
            self._clientes.discard(cliente)
            if isinstance(e, SinAlmacen):
                return _json({"error": "sin almacen de eventos"}, 503, **{"Retry-After": "60"})
            raise
        cliente.cursor = min(int(pedido), ultimo) if pedido is not None else ultimo
        return RespuestaFlujo(self, cliente)

    async def emitir(self, cliente: Cliente, send) -> None:
        async def enviar(datos: bytes) -> None:
            cliente.enviando, cliente.tics = True, 0
            await send({"type": "http.response.body", "body": datos, "more_body": True})
            cliente.enviando = False

        await enviar(b"retry: 3000\n\n")
        while True:
            cliente.aviso.clear()  # antes de leer: lo que llegue mientras se lee vuelve a avisar
            latido, cliente.latido = cliente.latido, False
            try:
                eventos = await self.almacen.desde(cliente.cursor, PAGINA)
            except SinAlmacen:
                return  # el cliente vuelve con su cursor cuando haya almacen
            if eventos:
                await enviar(b"".join(b"id: %d\ndata: %s\n\n" % (e["id"], json.dumps(e, separators=(",", ":")).encode()) for e in eventos))
                cliente.cursor = eventos[-1]["id"]
                continue
            if latido:
                await enviar(b"event: latido\ndata: {}\n\n")
            await cliente.aviso.wait()

    def quitar(self, cliente: Cliente) -> None:
        self._clientes.discard(cliente)

    # ---------- GET /estado ----------

    async def _estado(self, request: Request) -> Response:
        horas = request.query_params.get("horas", "24")
        if not (horas.isascii() and horas.isdigit() and len(horas) <= 3 and 1 <= int(horas) <= MAX_HORAS):
            return _json({"error": f"horas va de 1 a {MAX_HORAS}"}, 400)
        comun = {
            "generado_en": self._reloj().isoformat(),
            "clientes": len(self._clientes),
            "error_emisores": self.emisores.error,
            # Desde el ultimo arranque. Un emisor dado de alta que no ha mandado nada sale con todo a null.
            "emisores": [
                {"emisor": e.nombre, **{k: (self._cuentas[e.nombre][k] if e.nombre in self._cuentas else None)
                                        for k in ("guardados", "repetidos", "rechazados", "frenados", "sin_guardar")}}
                for e in self.emisores.lista()
            ],
            "sin_permiso": self._sin_permiso,
        }
        try:
            r = await self.almacen.resumen(int(horas), RECIENTES)
        except SinAlmacen:
            return _json({"ok": False, "error": f"sin almacen de eventos: {self.almacen.error or 'fallo al leer'}", **comun}, 503)
        declaradas = self.declaradas()
        for p in r["piezas"]:
            p["declarada"] = None if declaradas is None else p["id"] in declaradas
        guarda = self.almacen.guarda
        return _json({"ok": guarda, "error": None if guarda else "no se pueden guardar eventos nuevos", **comun, **r})


class RespuestaFlujo(Response):
    """SSE escrita a mano: StreamingResponse no deja saber si un envio lleva rato atascado."""

    def __init__(self, recolector: Recolector, cliente: Cliente):
        super().__init__(status_code=200, headers={**SIN_CACHE, "X-Accel-Buffering": "no"}, media_type="text/event-stream")
        if "content-length" in self.headers:
            del self.headers["content-length"]
        self._recolector, self._cliente = recolector, cliente

    async def __call__(self, scope, receive, send) -> None:
        async def hasta_que_se_vaya() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        tareas: list[asyncio.Task] = []
        try:
            await send({"type": "http.response.start", "status": self.status_code, "headers": self.raw_headers})
            self._cliente.tarea = asyncio.create_task(self._recolector.emitir(self._cliente, send))
            tareas = [self._cliente.tarea, asyncio.create_task(hasta_que_se_vaya())]
            await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
            callado = self._cliente.tarea.cancelled() or tareas[1].done()
        except asyncio.CancelledError:
            callado = True  # el servidor se apaga: es el final normal de un flujo, no un error que apuntar
        finally:
            self._recolector.quitar(self._cliente)
            for t in tareas:
                t.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)
        if not callado:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
