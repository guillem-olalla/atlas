"""Lo que comparten los tests del recolector: un reloj que no anda solo y un cliente ASGI sin red.

El cliente llama a la aplicacion directamente, sin sockets. Los de Starlette y httpx esperan a que
la respuesta termine, y un flujo SSE no termina nunca.
"""
import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from atlas.almacen import Almacen
from atlas.emisores import Emisores
from atlas.recolector import Recolector
from atlas.servidor import crear_app

INICIO = datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc)
MAPA = {
    "nodos": [{"id": "agente-x", "estado": "hecho"}, {"id": "servicio-y", "estado": "hecho"}],
    "aristas": [], "generado_en": "2026-01-15T10:00:00+00:00",
}
TOKEN = "token-de-ejemplo-del-emisor-uno-000001"
OTRO_TOKEN = "token-de-ejemplo-del-emisor-dos-000002"
ARCHIVO = f"# emisor token origenes\nemisor-uno {TOKEN} agente-x,servicio-y\n\nemisor-dos {OTRO_TOKEN} tarea-z\n"


class Reloj:
    def __init__(self):
        self.ahora = INICIO

    def __call__(self):
        return self.ahora

    def segundos(self):
        return self.ahora.timestamp()

    def pasa(self, **cuanto):
        self.ahora += timedelta(**cuanto)


async def nunca(_):
    """En lugar de asyncio.sleep: el latido del servicio no se repite, lo dan los tests con tic()."""
    await asyncio.Event().wait()


def evento(**cambios):
    e = {"ts": "2026-01-15T10:00:00.000Z", "origen": "agente-x", "tipo": "llamada", **cambios}
    return {k: v for k, v in e.items() if v is not ...}


def montar(tmp_path, reloj=None, archivo=ARCHIVO, obtener=lambda: MAPA, **opciones):
    """(app, recolector) con su base y su archivo de emisores en tmp_path."""
    reloj = reloj or Reloj()
    secreto = tmp_path / "emisores"
    if archivo is not None:
        secreto.write_text(archivo, encoding="utf-8")
    almacen = opciones.pop("almacen", None) or Almacen(tmp_path / "eventos.db", reloj)
    r = Recolector(Emisores(secreto), almacen, reloj=reloj, cronometro=reloj.segundos, dormir=nunca, **opciones)
    return crear_app(obtener, intervalo=3600, recolector=r), r


@asynccontextmanager
async def encendida(app):
    async with app.router.lifespan_context(app):
        yield


def correr(corutina):
    """El limite solo evita que un fallo deje el test colgado: ningun test espera a que pase el tiempo."""
    async def con_limite():
        async with asyncio.timeout(10):
            return await corutina
    return asyncio.run(con_limite())


def _scope(metodo, ruta, cabeceras):
    camino, _, consulta = ruta.partition("?")
    return {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": metodo, "scheme": "http",
        "path": camino, "raw_path": camino.encode(), "query_string": consulta.encode(), "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (cabeceras or {}).items()],
        "client": ("prueba", 1), "server": ("prueba", 80),
    }


async def pedir(app, metodo, ruta, cabeceras=None, trozos=(b"",)):
    """(codigo, cuerpo JSON). `trozos` es el cuerpo, en los pedazos en que llega; None no llega nunca."""
    pendientes, partes, codigo = list(trozos), [], []

    async def recibir():
        trozo = pendientes.pop(0) if pendientes else None
        if trozo is None:
            await asyncio.Event().wait()
        return {"type": "http.request", "body": trozo, "more_body": bool(pendientes)}

    async def enviar(m):
        if m["type"] == "http.response.start":
            codigo.append(m["status"])
        else:
            partes.append(m.get("body", b""))

    await app(_scope(metodo, ruta, cabeceras), recibir, enviar)
    cuerpo = b"".join(partes)
    return codigo[0], json.loads(cuerpo) if cuerpo.startswith(b"{") else cuerpo


async def mandar(app, e, token=TOKEN):
    crudo = e if isinstance(e, bytes) else json.dumps(e).encode()
    return await pedir(app, "POST", "/evento", {"Authorization": f"Bearer {token}"}, [crudo])


class Flujo:
    """Un cliente de /flujo. `atascado=True` deja de leer a partir del primer envio de eventos."""

    def __init__(self, app, ruta="/flujo", cabeceras=None, atascado=False):
        self._app, self._ruta, self._cabeceras, self._atascado = app, ruta, cabeceras, atascado
        self.codigo, self.mensajes, self.recibido = None, [], 0
        self._novedad, self._irse, self.fin = asyncio.Event(), asyncio.Event(), False

    async def __aenter__(self):
        self._tarea = asyncio.create_task(self._abrir())
        await self.hasta(lambda: self.recibido or self.fin)
        return self

    async def __aexit__(self, *_):
        self._irse.set()
        await self._tarea

    async def _abrir(self):
        async def recibir():
            await self._irse.wait()
            return {"type": "http.disconnect"}

        async def enviar(m):
            if m["type"] == "http.response.start":
                self.codigo = m["status"]
            else:
                if self._atascado and self.recibido:
                    self._novedad.set()
                    await asyncio.Event().wait()
                self.recibido += len(m["body"])
                self.mensajes += [_mensaje(t) for t in m["body"].decode().split("\n\n") if t]
            self._novedad.set()

        try:
            await self._app(_scope("GET", self._ruta, self._cabeceras), recibir, enviar)
        finally:
            self.fin = True
            self._novedad.set()

    async def hasta(self, condicion):
        while not condicion():
            self._novedad.clear()
            await self._novedad.wait()

    @property
    def eventos(self):
        return [m["data"] for m in self.mensajes if "id" in m]

    async def esperar(self, n):
        await self.hasta(lambda: len(self.eventos) >= n or self.fin)
        return self.eventos


def _mensaje(texto):
    m = dict(linea.split(": ", 1) for linea in texto.split("\n"))
    if "data" in m:
        m["data"] = json.loads(m["data"])
    return m
