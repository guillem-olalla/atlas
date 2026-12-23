"""Lista blanca del evento: que campos caben y que valores caben en cada uno.

Un evento es un objeto JSON plano. Un campo de mas, repetido o con un valor fuera de su forma rechaza
el evento entero: nada se recorta ni se corrige, porque recortar esconde el fallo del emisor.

    ts              obligatorio  UTC con milesimas o mas: 2026-01-01T10:00:00.123Z
    origen          obligatorio  id de la pieza que hace la llamada (y asignado al emisor, ver emisores.py)
    destino                      id de la pieza que la recibe
    tipo            obligatorio  uno de TIPOS
    agente                       id del agente o, para distinguir sesiones, id:8 hex (un resumen de la sesion)
    issue, pr                    numero, de 1 a 999999
    resultado                    uno de RESULTADOS
    latencia_ms                  entero, un dia como mucho
    coste_estimado               dolares estimados, de 0 a 1000; se guarda con seis decimales
    despliegue                   repo@sha corto (7 a 12 hex); obligatorio si tipo es despliegue, y solo ahi
    motor                        uno de MOTORES
    modelo                       familia conocida mas palabras y versiones conocidas, o un nombre de ATLAS_MODELOS
    tokens_entrada, tokens_salida  enteros
    regla_router                 id corto de la regla

Lo que no se sabe se omite: null se rechaza, y un cero quiere decir cero.

Los ids no son texto libre: minusculas, guiones, cinco partes como mucho y ninguna parte larga que
mezcle letras y cifras, que es la forma de una clave. Solo caben hasta tres cifras delante de una palabra. Lo que esta forma no puede distinguir es una
frase corta escrita a proposito como un id: por eso `origen` sale ademas de una lista cerrada por emisor.

Los errores dicen el motivo y, si el campo es de la lista, cual. Nunca el valor ni el nombre de un
campo de fuera, que ya podrian ser contenido.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone

CAMPOS = (
    "ts", "origen", "destino", "tipo", "agente", "issue", "pr", "resultado", "latencia_ms", "coste_estimado",
    "despliegue", "motor", "modelo", "tokens_entrada", "tokens_salida", "regla_router",
)
OBLIGATORIOS = ("ts", "origen", "tipo")
TIPOS = ("llamada", "modelo", "sesion-inicio", "sesion-fin", "reclamacion", "despliegue", "github")
RESULTADOS = ("ok", "error", "rechazado", "cancelado")
MOTORES = ("claude-code", "claude-ai", "opencode", "codex", "antigravity", "litellm", "script")
MAX_BYTES = 2048
RETENCION = timedelta(days=30)
ADELANTO = timedelta(minutes=5)  # margen por si el reloj del emisor va adelantado

ENTEROS = {
    "issue": (1, 999_999),
    "pr": (1, 999_999),
    "latencia_ms": (0, 86_400_000),
    "tokens_entrada": (0, 99_999_999),
    "tokens_salida": (0, 99_999_999),
}
COSTE_MAX = 1000

_PARTE = r"(?:[0-9]{0,3}[a-z]{1,16}|[a-z0-9]{1,6})"  # deploy/recolector.sh lleva la misma regla
_ID = rf"(?=[0-9]{{0,3}}[a-z]){_PARTE}(?:-{_PARTE}){{0,4}}"
_FAMILIAS = (
    "claude|gpt|o[1-9]|gemini|gemma|llama|mistral|mixtral|codestral|devstral|magistral|ministral|qwen|deepseek|kimi|glm|grok|"
    "minimax|nova|command|phi|nemotron"
)
_PALABRAS = (
    "opus|sonnet|haiku|fable|instant|pro|flash|lite|ultra|nano|mini|micro|max|plus|turbo|air|fast|large|medium|small|"
    "instruct|chat|coder|code|codex|reasoner|reasoning|thinking|preview|exp|latest|oss|vl|vision|it|r|a"
)
_VERSION = r"[vkrm]?[0-9]{1,2}(?:\.[0-9]{1,2})?[a-z]?|[0-9]{4}|20[0-9]{6}|(?:[0-9]{1,2}x)?[0-9]{1,3}b"

PATRON_TS = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3,6}Z")
PATRON_ID = re.compile(_ID)
PATRON_AGENTE = re.compile(rf"{_ID}(?::[0-9a-f]{{8}})?")
PATRON_MODELO = re.compile(rf"(?:{_FAMILIAS})(?:[0-9](?:\.[0-9]{{1,2}})?)?(?:-(?:{_PALABRAS}|{_VERSION})){{0,6}}")
PATRON_DESPLIEGUE = re.compile(rf"(?=[0-9]{{0,3}}[a-z]){_PARTE}(?:[-._]{_PARTE}){{0,4}}@[0-9a-f]{{7,12}}")
LARGO = {"origen": 40, "destino": 40, "agente": 49, "modelo": 48, "despliegue": 53, "regla_router": 40}


class Rechazo(Exception):
    """El evento no entra. `motivo` es un texto fijo; `campo`, uno de CAMPOS o None."""

    def __init__(self, motivo: str, campo: str | None = None, estado: int = 422):
        super().__init__(motivo)
        self.motivo = motivo
        self.campo = campo
        self.estado = estado


def es_id(valor: object) -> bool:
    return isinstance(valor, str) and len(valor) <= LARGO["origen"] and PATRON_ID.fullmatch(valor) is not None


def texto_ts(momento: datetime) -> str:
    """La unica forma en que se guarda una fecha: se ordena igual como texto que como fecha."""
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _sin_repetir(pares: list[tuple[str, object]]) -> dict:
    d = dict(pares)
    if len(d) != len(pares):
        raise Rechazo("campo repetido")
    return d


def _constante(_: str) -> None:
    raise Rechazo("no es JSON", estado=400)  # NaN e Infinity, que json acepta sin ser JSON


def leer(cuerpo: bytes) -> dict:
    try:
        d = json.loads(cuerpo.decode("utf-8"), object_pairs_hook=_sin_repetir, parse_constant=_constante)
    except (ValueError, RecursionError):
        raise Rechazo("no es JSON", estado=400) from None
    if not isinstance(d, dict):
        raise Rechazo("no es un objeto JSON", estado=400)
    return d


def _ts(valor: object, ahora: datetime) -> str:
    if not isinstance(valor, str) or not PATRON_TS.fullmatch(valor):
        raise Rechazo("valor no permitido", "ts")
    try:
        momento = datetime.fromisoformat(valor)
    except ValueError:
        raise Rechazo("valor no permitido", "ts") from None
    if not ahora - RETENCION <= momento <= ahora + ADELANTO:
        raise Rechazo("fecha fuera de rango", "ts")
    return texto_ts(momento)


def _valor(campo: str, valor: object, modelos: frozenset[str]) -> object:
    if campo in ENTEROS:
        minimo, maximo = ENTEROS[campo]
        if type(valor) is int and minimo <= valor <= maximo:
            return valor
    elif campo == "coste_estimado":
        if type(valor) in (int, float) and math.isfinite(valor) and 0 <= valor <= COSTE_MAX:
            return round(float(valor), 6)
    elif isinstance(valor, str):
        cerradas = {"tipo": TIPOS, "resultado": RESULTADOS, "motor": MOTORES}
        if campo in cerradas:
            if valor in cerradas[campo]:
                return valor
        elif campo == "modelo" and valor in modelos:
            return valor
        else:
            patron = {"agente": PATRON_AGENTE, "modelo": PATRON_MODELO, "despliegue": PATRON_DESPLIEGUE}.get(campo, PATRON_ID)
            if len(valor) <= LARGO[campo] and patron.fullmatch(valor):
                return valor
    raise Rechazo("valor no permitido", campo)


def validar(cuerpo: bytes, ahora: datetime, modelos: frozenset[str] = frozenset()) -> dict:
    """El evento, solo con sus campos y en el orden de CAMPOS, o Rechazo."""
    d = leer(cuerpo)
    if set(d) - set(CAMPOS):
        raise Rechazo("campo fuera de la lista")
    for campo in OBLIGATORIOS:
        if campo not in d:
            raise Rechazo("falta el campo", campo)
    evento = {c: _ts(d[c], ahora) if c == "ts" else _valor(c, d[c], modelos) for c in CAMPOS if c in d}
    if (evento["tipo"] == "despliegue") != ("despliegue" in evento):
        raise Rechazo("va con el tipo despliegue, y solo con el", "despliegue")
    return evento


def leer_modelos(texto: str) -> frozenset[str]:
    """ATLAS_MODELOS: nombres exactos de mas, separados por comas (los alias que uno se inventa)."""
    nombres = [x.strip() for x in texto.split(",") if x.strip()]
    if not all(es_id(n) for n in nombres):
        raise ValueError("ATLAS_MODELOS: cada nombre tiene que tener forma de id")
    return frozenset(nombres)
