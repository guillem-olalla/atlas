"""Quien puede mandar eventos: un token por emisor, sus origenes y su ritmo.

El archivo es un secreto (ATLAS_EMISORES_FILE), con una linea por emisor:

    # emisor  token  origenes separados por comas
    puente-ejemplo  <de 32 a 128 letras, cifras, - o _>  agente-x,servicio-y

- En memoria solo queda el SHA-256 de cada token. Se compara en tiempo constante y con todos los
  emisores, para que el tiempo no diga ni si se parece ni cual es.
- El archivo se vuelve a leer cuando cambia: dar de alta, rotar o quitar un emisor no exige reiniciar. Lo
  hace deploy/recolector.sh, que revisa el archivo con estas mismas reglas antes de escribirlo.
- Un archivo que no se entiende cierra la puerta a todos (503), en vez de seguir con los tokens viejos.
- Un error dice el numero de linea, nunca su contenido.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .evento import es_id

PATRON_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")
RITMO = 50.0  # eventos por segundo y emisor, sostenidos
RAFAGA = 200  # y de golpe


class ErrorEmisores(Exception):
    pass


@dataclass(frozen=True)
class Emisor:
    nombre: str
    resumen: bytes
    origenes: frozenset[str]


def resumir(token: bytes) -> bytes:
    return hashlib.sha256(token).digest()


def interpretar(texto: str) -> list[Emisor]:
    salida: list[Emisor] = []
    for n, linea in enumerate(texto.split("\n"), 1):
        if not linea.strip() or linea.lstrip().startswith("#"):
            continue
        partes = linea.split()
        if len(partes) != 3:
            raise ErrorEmisores(f"linea {n}: tiene que ser emisor, token y origenes")
        nombre, token, origenes = partes[0], partes[1], partes[2].split(",")
        if not es_id(nombre):
            raise ErrorEmisores(f"linea {n}: el emisor no tiene forma de id")
        if not PATRON_TOKEN.fullmatch(token):
            raise ErrorEmisores(f"linea {n}: el token no tiene de 32 a 128 letras, cifras, - o _")
        if not all(es_id(o) for o in origenes):
            raise ErrorEmisores(f"linea {n}: un origen no tiene forma de id")
        nuevo = Emisor(nombre, resumir(token.encode()), frozenset(origenes))
        if any(e.nombre == nuevo.nombre or e.resumen == nuevo.resumen for e in salida):
            raise ErrorEmisores(f"linea {n}: emisor o token repetido")
        salida.append(nuevo)
    return salida


class Emisores:
    def __init__(self, archivo: str | Path):
        self._archivo = Path(archivo)
        self._sello: tuple | None = None
        self._lista: list[Emisor] = []
        self._error: str | None = None

    def _actualizar(self) -> None:
        try:
            s = os.stat(self._archivo)
            sello = (s.st_ino, s.st_size, s.st_mtime_ns)
            if sello == self._sello:
                return
            self._lista, self._error = interpretar(self._archivo.read_text(encoding="utf-8")), None
            self._sello = sello
        except (OSError, UnicodeDecodeError) as e:
            self._sello, self._lista, self._error = None, [], f"no se puede leer: {type(e).__name__}"
        except ErrorEmisores as e:
            self._sello, self._lista, self._error = sello, [], str(e)

    @property
    def error(self) -> str | None:
        self._actualizar()
        return self._error

    def lista(self) -> list[Emisor]:
        self._actualizar()
        return self._lista

    def identificar(self, cabecera: str | None) -> Emisor | None:
        """El emisor de `Authorization: Bearer <token>`. ErrorEmisores si el archivo no vale."""
        self._actualizar()
        if self._error:
            raise ErrorEmisores(self._error)
        esquema, _, token = (cabecera or "").partition(" ")
        resumen = resumir(token.encode("latin-1", "replace"))
        encontrado = None
        for e in self._lista:
            if hmac.compare_digest(e.resumen, resumen):
                encontrado = e
        return encontrado if token and esquema.lower() == "bearer" else None


class Ritmo:
    """Un cubo por emisor: RAFAGA de golpe y RITMO por segundo despues."""

    def __init__(self, reloj: Callable[[], float], ritmo: float = RITMO, rafaga: int = RAFAGA):
        self._reloj, self._ritmo, self._rafaga = reloj, ritmo, rafaga
        self._cubos: dict[str, tuple[float, float]] = {}

    def deja(self, emisor: str) -> bool:
        ahora = self._reloj()
        quedan, antes = self._cubos.get(emisor, (float(self._rafaga), ahora))
        quedan = min(self._rafaga, quedan + max(0.0, ahora - antes) * self._ritmo)
        pasa = quedan >= 1
        self._cubos[emisor] = (quedan - 1 if pasa else quedan, ahora)
        return pasa
