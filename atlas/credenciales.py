"""Inventario de credenciales: compara las que nombran los archivos con la seccion `credenciales` del manifiesto.

Solo trabaja con nombres. De un `.env` se lee su plantilla, nunca el archivo real, y un texto del
manifiesto con forma de clave da error sin imprimirse.

Este modulo va aparte de `manifiesto.validar` a proposito: la web publica los errores de aquella funcion, y
los de esta llevan nombres de credenciales. Ni la web ni el catalogo la llaman.

Un sitio es donde vive una credencial, y se escribe igual en `vive` que como lo encuentra este modulo:
    actions:dueno/repo@entorno#NOMBRE   secreto de Actions; sin @entorno si es de repo
    compose:dueno/repo:ruta#NOMBRE      secreto de Compose, o variable con nombre de secreto
    env:dueno/repo:plantilla#NOMBRE     variable de un env_file, leida en su plantilla (.env.example)
    systemd:dueno/repo:ruta#NOMBRE      LoadCredential de una unidad
    n8n:dueno/repo#Nombre               credencial de un flujo de n8n exportado
    fuera:texto                         lo que ningun archivo ensena; se lista como no comprobable
"""
from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from .piezas import PATRON_COMPOSE, PATRON_N8N, PATRON_WORKFLOW, rutas_locales

SECCION = "credenciales"
OBLIGATORIOS = ("id", "nombre", "clase", "cuenta", "vive", "usan", "permisos", "caduca", "existe", "comprobado", "fuente", "si_falla")
OPCIONALES = ("revisar", "issue", "notas")
CLASES = ("pat-fino", "pat-clasico", "app-clave", "oauth", "api-key", "token-estatico", "clave-ssh", "clave-cifrado", "secreto-webhook", "otra")
SIN_FECHA = ("nunca", "efimera", "desconocida", "sin-crear")
SOLO_ESCRITO = "solo-escrito"
DIAS_AVISO = 14
# GitHub lo crea en cada job: no es una credencial que alguien guarde.
AUTOMATICOS = {"GITHUB_TOKEN"}

_REPO = r"[\w.-]+/[\w.-]+"
PATRON_SITIO = re.compile(
    rf"^(?:actions:(?P<actions>{_REPO})(?:@[\w.-]+)?#[A-Z_][A-Z0-9_]*"
    rf"|(?:compose|env|systemd):(?P<archivo>{_REPO}):[^#\s]+#[\w.-]+"
    rf"|n8n:(?P<n8n>{_REPO})#\S.*"
    r"|fuera:\s*\S.*)$"
)
PATRON_PLANTILLA = re.compile(r"(^|/)[^/]*env[^/]*\.(example|ejemplo|sample|template)$")
SUFIJOS_PLANTILLA = (".example", ".ejemplo", ".sample", ".template")
PATRON_UNIDAD = re.compile(r"\.service$")
PATRON_EXPRESION = re.compile(r"\$\{\{(.*?)\}\}", re.S)
# `secrets` como contexto: ni `x.secrets` ni `mis-secrets`.
PATRON_SECRETS = re.compile(r"(?<![\w.-])secrets\b(?:\s*\.\s*(?P<punto>[A-Za-z_]\w*)|\s*\[\s*'(?P<corchete>[A-Za-z_]\w*)'\s*\])?", re.I)
PATRON_NOMBRE_SECRETO = re.compile(r"TOKEN(?!S)|SECRET|PASSW|API_?KEY|_KEY$|CLAVE|CREDENTIAL|OAUTH", re.I)
# Prefijos conocidos y cadenas largas que mezclan mayusculas, minusculas y numeros.
PATRON_VALOR = re.compile(
    r"\b(?:gh[pousr]_|github_pat_|sk-|ntn_|tvly-|GOCSPX-|AKIA|xox[abp]-|tskey-)[\w-]{8,}|-----BEGIN"
    r"|(?<![\w/.+=-])(?=[\w+=-]*\d)(?=[\w+=-]*[A-Z])(?=[\w+=-]*[a-z])[A-Za-z0-9+=_-]{32,}"
)


@dataclass
class Usos:
    """Lo que nombran los archivos de un repo: {sitio: donde sale} y lo que no se ha podido saber."""

    sitios: dict[str, set[str]] = field(default_factory=dict)
    sin_leer: list[str] = field(default_factory=list)

    def anotar(self, sitio: str, donde: str) -> None:
        self.sitios.setdefault(sitio, set()).add(donde)


def es_candidata(ruta: str) -> bool:
    return any(p.search(ruta) for p in (PATRON_WORKFLOW, PATRON_COMPOSE, PATRON_N8N, PATRON_UNIDAD, PATRON_PLANTILLA))


# ---------- lo que nombran los archivos ----------


def usos(repo: str, rutas: Iterable[str], leer: Callable[[str], str]) -> Usos:
    """Credenciales que nombran los archivos de un repo. Un archivo que no se entiende va a `sin_leer`."""
    salida = Usos()
    rutas = set(rutas)
    for ruta in sorted(rutas):
        if PATRON_WORKFLOW.search(ruta):
            lector = _workflow
        elif PATRON_COMPOSE.search(ruta):
            lector = _compose
        elif PATRON_N8N.search(ruta):
            lector = _n8n
        elif PATRON_UNIDAD.search(ruta):
            lector = _unidad
        else:
            continue
        try:
            lector(repo, ruta, leer(ruta), rutas, leer, salida)
        except Exception as e:  # noqa: BLE001  un archivo raro se dice y no tapa a los demas
            # Solo el tipo: el mensaje de un error de YAML o de JSON puede copiar un trozo del archivo.
            salida.sin_leer.append(f"`{repo}:{ruta}`: no se ha podido leer ({type(e).__name__}).")
    return salida


def usos_locales(repo: str, raiz: str | Path) -> Usos:
    raiz = Path(raiz)
    return usos(repo, rutas_locales(raiz), lambda r: (raiz / r).read_text(encoding="utf-8"))


def _expresiones(o) -> list[str]:
    """Expresiones de Actions de un trozo de workflow: lo que va en ${{ }} y los `if`, que pueden ir sin llaves."""
    if isinstance(o, dict):
        salida = []
        for clave, valor in o.items():
            if clave == "if" and isinstance(valor, str) and "${{" not in valor:
                salida.append(valor)
            else:
                salida += _expresiones(valor)
        return salida
    if isinstance(o, list):
        return [e for v in o for e in _expresiones(v)]
    return PATRON_EXPRESION.findall(o) if isinstance(o, str) else []


def _nombres_secretos(o) -> tuple[set[str], bool]:
    """(nombres, si hay alguno que no se puede saber: secrets[expr], toJSON(secrets), secrets.*)."""
    nombres, dinamico = set(), False
    for expresion in _expresiones(o):
        for c in PATRON_SECRETS.finditer(expresion):
            nombre = c["punto"] or c["corchete"]
            if nombre is None:
                dinamico = True
            elif nombre.upper() not in AUTOMATICOS:  # GitHub no distingue mayusculas en el nombre
                nombres.add(nombre.upper())
    return nombres, dinamico


def _workflow(repo, ruta, texto, rutas, leer, salida: Usos) -> None:
    datos = yaml.safe_load(texto) or {}
    trabajos = datos.get("jobs") or {}
    partes = [(f"job {j}", c or {}) for j, c in trabajos.items()] + [("fuera de los jobs", {k: v for k, v in datos.items() if k != "jobs"})]
    for nombre_parte, parte in partes:
        donde = f"`{repo}:{ruta}`, {nombre_parte}"
        nombres, dinamico = _nombres_secretos(parte)
        if dinamico:
            salida.sin_leer.append(f"{donde}: usa `secrets` sin un nombre fijo; escribe cada secreto por su nombre.")
        if parte.get("secrets") == "inherit" and not str(parte.get("uses", "")).startswith("./"):
            salida.sin_leer.append(f"{donde}: `secrets: inherit` hacia otro repo; pasa cada secreto por su nombre.")
        entorno = parte.get("environment") if nombre_parte != "fuera de los jobs" else None
        if isinstance(entorno, dict):
            entorno = entorno.get("name")
        if nombres and entorno and "${{" in str(entorno):
            salida.sin_leer.append(f"{donde}: el entorno sale de una expresion; no se sabe de cual son {', '.join(sorted(nombres))}.")
            continue
        for nombre in nombres:
            salida.anotar(f"actions:{repo}{f'@{entorno}' if entorno else ''}#{nombre}", f"{ruta} ({nombre_parte})")


def _es_nombre_de_secreto(nombre: str) -> bool:
    # X_FILE dice donde esta el archivo del secreto; el secreto es el otro.
    return bool(PATRON_NOMBRE_SECRETO.search(nombre)) and not nombre.upper().endswith("_FILE")


def _compose(repo, ruta, texto, rutas, leer, salida: Usos) -> None:
    datos = yaml.safe_load(texto) or {}
    for nombre in datos.get("secrets") or {}:
        salida.anotar(f"compose:{repo}:{ruta}#{nombre}", ruta)
    for servicio, conf in (datos.get("services") or {}).items():
        conf = conf or {}
        entorno = conf.get("environment") or []
        for variable in entorno if isinstance(entorno, dict) else [str(x).split("=", 1)[0] for x in entorno]:
            if _es_nombre_de_secreto(variable):
                salida.anotar(f"compose:{repo}:{ruta}#{variable}", f"{ruta} ({servicio})")
        archivos = conf.get("env_file") or []
        for archivo in [archivos] if isinstance(archivos, (str, dict)) else archivos:
            archivo = archivo["path"] if isinstance(archivo, dict) else archivo
            plantilla = _plantilla(ruta, archivo, rutas)
            if plantilla is None:
                salida.sin_leer.append(
                    f"`{repo}:{ruta}`, servicio {servicio}: `env_file: {archivo}` sin plantilla con los nombres "
                    f"(`{posixpath.basename(archivo)}.example`)."
                )
                continue
            for linea in leer(plantilla).splitlines():
                c = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=", linea)
                if c and _es_nombre_de_secreto(c[1]):
                    salida.anotar(f"env:{repo}:{plantilla}#{c[1]}", plantilla)


def _plantilla(ruta_compose: str, archivo: str, rutas: set[str]) -> str | None:
    carpeta = posixpath.dirname(ruta_compose)
    for base in (posixpath.join(carpeta, archivo), posixpath.join(carpeta, posixpath.basename(archivo))):
        for sufijo in SUFIJOS_PLANTILLA:
            candidata = posixpath.normpath(base) + sufijo
            if candidata in rutas:
                return candidata
    return None


def _n8n(repo, ruta, texto, rutas, leer, salida: Usos) -> None:
    def recorrer(o):
        if isinstance(o, dict):
            credenciales = o.get("credentials")
            if isinstance(credenciales, dict):
                for tipo, c in credenciales.items():
                    if isinstance(c, dict) and c.get("name"):
                        salida.anotar(f"n8n:{repo}#{c['name']}", ruta)
                    else:
                        salida.sin_leer.append(f"`{repo}:{ruta}`: una credencial de tipo {tipo} no dice su nombre.")
            for v in o.values():
                recorrer(v)
        elif isinstance(o, list):
            for v in o:
                recorrer(v)

    recorrer(json.loads(texto))


def _unidad(repo, ruta, texto, rutas, leer, salida: Usos) -> None:
    for linea in texto.splitlines():
        c = re.match(r"\s*(?:Load|Set)Credential(?:Encrypted)?\s*=\s*([^:\s]+)", linea)
        if c:
            salida.anotar(f"systemd:{repo}:{ruta}#{c[1]}", ruta)
        elif re.match(r"\s*EnvironmentFile\s*=\s*\S", linea):
            salida.sin_leer.append(f"`{repo}:{ruta}`: usa `EnvironmentFile`, que no dice que nombres lleva; usa `LoadCredential`.")


# ---------- la seccion del manifiesto ----------


def lista(m) -> list[dict]:
    """Las credenciales declaradas; vacia si la seccion falta o no tiene forma (de eso avisa `validar`)."""
    seccion = m.get(SECCION) if isinstance(m, dict) else None
    return [c for c in seccion if isinstance(c, dict)] if isinstance(seccion, list) else []


def repo_del_sitio(sitio: str) -> str | None:
    c = PATRON_SITIO.match(sitio) if isinstance(sitio, str) else None
    return (c["actions"] or c["archivo"] or c["n8n"]) if c else None


def _nombre(sitio: str) -> str:
    return sitio.split("#", 1)[1]


def _sitios(c: dict) -> list[str]:
    return [s for s in c["vive"] if isinstance(s, str)] if isinstance(c.get("vive"), list) else []


def _textos(o) -> Iterable[str]:
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from _textos(v)
    elif isinstance(o, list):
        for v in o:
            yield from _textos(v)
    elif isinstance(o, str):
        yield o


def _es_fecha(v) -> bool:
    return type(v) is date


def validar(m) -> list[str]:
    """Forma de la seccion. No mira si algo caduca pronto: eso romperia un PR por el paso de los dias."""
    if not isinstance(m, dict) or not isinstance(m.get(SECCION), list):
        return [f"falta la seccion {SECCION} (o no es una lista)"]
    ids_nodos = {n.get("id") for n in m.get("nodos") or [] if isinstance(n, dict)}
    errores: list[str] = []
    vistos_id: set = set()
    vistos_sitio: dict[str, str] = {}
    for posicion, c in enumerate(m[SECCION], 1):
        if not isinstance(c, dict):
            errores.append(f"credencial numero {posicion}: tiene que ser un mapa")
            continue
        if any(PATRON_VALOR.search(t) for t in _textos(c)):
            # Nada mas de esta entrada: cualquier otro error podria copiar el texto.
            errores.append(f"credencial numero {posicion}: un texto tiene forma de clave; aqui solo van nombres")
            continue
        errores += [f"credencial {c.get('id', f'numero {posicion}')}: {e}" for e in _errores(c, ids_nodos, vistos_id, vistos_sitio)]
    return errores


def _errores(c: dict, ids_nodos: set, vistos_id: set, vistos_sitio: dict[str, str]) -> list[str]:
    errores = [f"clave desconocida {k!r}" for k in sorted(set(map(str, c)) - set(OBLIGATORIOS) - set(OPCIONALES))]
    errores += [f"falta {k}" for k in OBLIGATORIOS if c.get(k) in (None, "", [])]
    if c.get("id") in vistos_id:
        errores.append("id repetido")
    vistos_id.add(c.get("id"))
    if c.get("clase") not in CLASES:
        errores.append(f"clase {c.get('clase')}")
    if not isinstance(c.get("existe"), bool):
        errores.append("existe tiene que ser true o false")
    caduca = c.get("caduca")
    if not _es_fecha(caduca):
        if caduca not in SIN_FECHA:
            errores.append(f"caduca tiene que ser una fecha AAAA-MM-DD o {', '.join(SIN_FECHA)}")
        if not _es_fecha(c.get("revisar")):
            errores.append("sin fecha en caduca hace falta una fecha en revisar")
    elif "revisar" in c and not _es_fecha(c["revisar"]):
        errores.append("revisar tiene que ser una fecha AAAA-MM-DD")
    if caduca == "sin-crear" and c.get("existe") is True:
        errores.append("caduca es sin-crear y existe es true")
    if not _es_fecha(c.get("comprobado")) and c.get("comprobado") != SOLO_ESCRITO:
        errores.append(f"comprobado tiene que ser una fecha AAAA-MM-DD o {SOLO_ESCRITO}")
    if "issue" in c and type(c["issue"]) is not int:
        errores.append("issue tiene que ser un numero")
    for campo in ("vive", "usan"):
        if c.get(campo) is not None and not isinstance(c[campo], list):
            errores.append(f"{campo} tiene que ser una lista")
    if isinstance(c.get("usan"), list):
        errores += [f"usan cita un nodo que no existe: {u}" for u in c["usan"] if u not in ids_nodos]
    if isinstance(c.get("vive"), list):
        for sitio in c["vive"]:
            if not isinstance(sitio, str) or not PATRON_SITIO.match(sitio):
                errores.append(f"vive {sitio!r} no tiene ninguna de las formas de un sitio")
            elif not sitio.startswith("fuera:"):
                if sitio in vistos_sitio:
                    errores.append(f"{sitio} ya lo declara {vistos_sitio[sitio]}")
                vistos_sitio.setdefault(sitio, str(c.get("id")))
    return errores


def comparar(m, repo: str, encontrados: Usos) -> list[str]:
    """Lo que no cuadra entre lo declarado para `repo` y lo que nombran sus archivos."""
    declarados = {s: c for c in lista(m) for s in _sitios(c) if repo_del_sitio(s) == repo}
    errores = []
    for sitio in sorted(set(encontrados.sitios) - set(declarados)):
        donde = ", ".join(sorted(encontrados.sitios[sitio]))
        otros = sorted(s for s in declarados if s.startswith("actions:") and sitio.startswith("actions:") and _nombre(s) == _nombre(sitio))
        if otros:
            errores.append(f"credencial en otro entorno: {sitio} (en {donde}); esta declarada en {', '.join(otros)}")
        else:
            errores.append(f"credencial sin declarar: {sitio} (en {donde})")
    for sitio in sorted(set(declarados) - set(encontrados.sitios)):
        if declarados[sitio].get("existe") is True:
            errores.append(f"credencial sin uso: {sitio} (la declara {declarados[sitio].get('id')} y ningun archivo la nombra)")
    return errores


def fechas(m, hoy: date, dias: int = DIAS_AVISO) -> list[str]:
    """Las que caducan en menos de `dias` dias, las caducadas y las revisiones vencidas."""
    avisos = []
    for c in lista(m):
        caduca, revisar = c.get("caduca"), c.get("revisar")
        if c.get("existe") is True and _es_fecha(caduca) and (caduca - hoy).days < dias:
            quedan = (caduca - hoy).days
            cuando = f"caducó el {caduca}" if quedan < 0 else f"caduca hoy, {caduca}" if quedan == 0 else f"caduca el {caduca}, en {quedan} días"
            avisos.append((caduca, f"`{c.get('id')}` {cuando}. Si falla: {c.get('si_falla')}."))
        if _es_fecha(revisar) and revisar <= hoy:
            avisos.append((revisar, f"`{c.get('id')}`: tocaba revisarla el {revisar}."))
    return [texto for _, texto in sorted(avisos)]


def nombres_privados(m, repo_publico: str | None = None) -> set[str]:
    """Nombres que no pueden salir en el repo publico: los declarados, menos los que ese repo ya usa."""
    nombres, propios = set(), set()
    for c in lista(m):
        en_publico = any(repo_del_sitio(s) == repo_publico for s in _sitios(c)) if repo_publico else False
        for nombre in {str(c.get("nombre") or ""), *(_nombre(s) for s in _sitios(c) if repo_del_sitio(s))}:
            (propios if en_publico else nombres).add(nombre)
    return {n for n in nombres - propios if n}


# ---------- la revision nocturna ----------


def revisar(m, por_repo: dict[str, Usos], hoy: date) -> dict[str, list[str]]:
    """{apartado: lineas}. Un apartado vacio no sale; sin apartados, todo cuadra y todo se ha leido."""
    apartados = {
        "Caducan o hay que revisarlas": fechas(m, hoy),
        "No cuadran con los archivos": [e for repo in sorted(por_repo) for e in comparar(m, repo, por_repo[repo])],
        "Mal declaradas": validar(m),
        "Sin leer": [s for repo in sorted(por_repo) for s in por_repo[repo].sin_leer],
    }
    return {titulo: lineas for titulo, lineas in apartados.items() if lineas}


def informe(m, apartados: dict[str, list[str]], fecha: str) -> str:
    if not apartados:
        return f"Revisión de credenciales del {fecha}: todas declaradas y ninguna caduca en menos de {DIAS_AVISO} días.\n"
    total = sum(map(len, apartados.values()))
    lineas = [f"Revisión nocturna de credenciales, {fecha}: {total} avisos. Solo nombres y fechas, ningún valor.", ""]
    for titulo, avisos in apartados.items():
        lineas += [f"## {titulo}", "", *(f"- {a}" for a in avisos), ""]
    fuera = [f"- `{c.get('id')}`: {s.split(':', 1)[1].strip()}" for c in lista(m) for s in _sitios(c) if s.startswith("fuera:")]
    if fuera:
        lineas += ["## No comprobables desde los archivos", "", "Declaradas, pero ningún archivo de los repos dice si siguen ahí.", "", *fuera, ""]
    return "\n".join(lineas).rstrip("\n") + "\n"
