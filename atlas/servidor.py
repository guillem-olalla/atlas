"""Servicio del Atlas: sirve la web y el mapa en /api/mapa.

Refresca el mapa cada ATLAS_INTERVALO segundos (300 por defecto). Con ATLAS_EMISORES_FILE suma el
recolector de eventos (POST /evento, GET /flujo por SSE y GET /estado, en recolector.py). Sin ella no hay
recolector y todo responde igual que antes de que existiera.

Variables de entorno:
    ATLAS_REPO          dueno/nombre del repo de datos (manifiesto e issues).
    ATLAS_MANIFIESTO    ruta del manifiesto dentro de ese repo.
    ATLAS_TOKEN_FILE    archivo con el token de solo lectura (secreto de Compose).
    ATLAS_INTERVALO     segundos entre lecturas (300).
    ATLAS_WEB           carpeta de la web construida (/app/web).
    ATLAS_EMISORES_FILE archivo con los emisores y sus tokens (secreto de Compose). Enciende el recolector.
    ATLAS_DATOS         carpeta de la base de eventos (/datos). Solo con el recolector.
    ATLAS_MODELOS       nombres de modelo de mas que se aceptan, separados por comas. Solo con el recolector.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .almacen import Almacen
from .emisores import Emisores
from .evento import leer_modelos
from .fuente import leer_token, obtener_mapa
from .recolector import Recolector, SinRastroDeEventos, ahora_utc

log = logging.getLogger("atlas")
SIN_CACHE = {"Cache-Control": "no-store"}


def crear_app(
    obtener: Callable[[], dict],
    intervalo: float = 300,
    dir_web: str | Path | None = None,
    recolector: Recolector | None = None,
) -> Starlette:
    estado: dict = {"mapa": None, "error": None}

    async def refrescar() -> None:
        try:
            estado["mapa"] = await asyncio.to_thread(obtener)
            estado["error"] = None
            log.info("mapa refrescado: %s nodos", len(estado["mapa"]["nodos"]))
        except Exception as e:  # el servicio sigue sirviendo el ultimo mapa bueno
            estado["error"] = f"{type(e).__name__}: {e}"
            log.warning("no se pudo refrescar el mapa: %s", estado["error"])

    async def bucle() -> None:
        while True:
            await asyncio.sleep(intervalo)
            await refrescar()

    @asynccontextmanager
    async def lifespan(app):
        if recolector:
            await recolector.arrancar()  # no espera a la base: si falla, el mapa sale igual
        await refrescar()
        tarea = asyncio.create_task(bucle())
        try:
            yield
        finally:
            tarea.cancel()
            if recolector:
                await recolector.parar()

    async def mapa(request: Request) -> JSONResponse:
        if estado["mapa"] is None:
            return JSONResponse({"error": estado["error"] or "cargando"}, status_code=503, headers=SIN_CACHE)
        en_vivo = {"en_vivo": True} if recolector else {}
        return JSONResponse({**estado["mapa"], **en_vivo, "error": estado["error"]}, headers=SIN_CACHE)

    async def salud(request: Request) -> JSONResponse:
        hay = estado["mapa"] is not None
        cuerpo = {"ok": hay, "generado_en": estado["mapa"]["generado_en"] if hay else None, "error": estado["error"]}
        return JSONResponse(cuerpo, status_code=200 if hay else 503, headers=SIN_CACHE)

    rutas = [Route("/api/mapa", mapa), Route("/salud", salud)]
    if recolector:
        recolector.declaradas = lambda: {n["id"] for n in estado["mapa"]["nodos"]} if estado["mapa"] else None
        rutas += recolector.rutas()
    if dir_web and Path(dir_web).is_dir():
        rutas.append(Mount("/", StaticFiles(directory=str(dir_web), html=True)))
    return Starlette(routes=rutas, lifespan=lifespan)


def recolector_desde_entorno() -> Recolector | None:
    archivo = os.environ.get("ATLAS_EMISORES_FILE")
    if not archivo:
        return None
    logging.getLogger("uvicorn.access").addFilter(SinRastroDeEventos())
    almacen = Almacen(Path(os.environ.get("ATLAS_DATOS", "/datos")) / "eventos.db", ahora_utc)
    try:
        modelos = leer_modelos(os.environ.get("ATLAS_MODELOS", ""))
    except ValueError as e:  # un ajuste mal escrito no puede dejar sin mapa
        log.warning("%s: no se usa", e)
        modelos = frozenset()
    return Recolector(Emisores(archivo), almacen, modelos=modelos)


def crear_desde_entorno() -> Starlette:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    repo = os.environ["ATLAS_REPO"]
    ruta = os.environ["ATLAS_MANIFIESTO"]
    archivo_token = os.environ.get("ATLAS_TOKEN_FILE", "/run/secrets/github_token")
    intervalo = float(os.environ.get("ATLAS_INTERVALO", "300"))
    dir_web = os.environ.get("ATLAS_WEB", "/app/web")

    def obtener() -> dict:
        # El token se lee en cada vuelta: rotarlo no exige reiniciar.
        return obtener_mapa(repo, ruta, leer_token(archivo_token))

    return crear_app(obtener, intervalo, dir_web, recolector_desde_entorno())
