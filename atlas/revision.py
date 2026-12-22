"""Revision nocturna de desajustes entre el manifiesto y los repos.

Para cada repo del manifiesto compara sus piezas desplegables con los `cubre` de los nodos.
Ademas mira que `existe` cuadre con esas piezas, que cada issue tenga su nodo (con las exenciones de
`validar`), que no haya repos publicos del dueno sin nodo y que en el repo publico del Atlas no salgan
nombres que no pueden: repos privados, clientes, IPs y credenciales que aparecen en el manifiesto.

`leer_repos` lee cada repo una sola vez, tambien para la revision de credenciales (credenciales.py),
que tiene su propio informe.

El cliente es cualquier objeto con json(url), crudo(url) y paginar(url) (ver github.Cliente).
"""
from __future__ import annotations

import ipaddress
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import quote

from . import credenciales
from .github import ErrorGitHub
from .manifiesto import comparar, comparar_existe, repos, validar_issues
from .piezas import es_candidata, piezas

PATRON_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EXTENSIONES_TEXTO = (".md", ".py", ".ts", ".tsx", ".js", ".json", ".yml", ".yaml", ".toml", ".txt", ".html", ".css", ".sh", ".cfg", ".ini", "Dockerfile", ".example", ".ejemplo")
MAX_BYTES = 1_000_000
LECTURAS_A_LA_VEZ = 8


@dataclass
class Lectura:
    """Lo leido de un repo. Sin `piezas` no se ha podido leer, y `avisos` dice por que."""

    info: dict | None = None
    piezas: set[str] | None = None
    usos: credenciales.Usos = field(default_factory=credenciales.Usos)
    avisos: list[str] = field(default_factory=list)


def _leer_archivos(cliente, repo: str, rama: str, rutas: list[str]) -> dict[str, str | ErrorGitHub]:
    """{ruta: texto, o el error de GitHub al leerla}. Varias a la vez: un job de Actions se cobra por minutos."""

    def leer(ruta: str) -> str | ErrorGitHub:
        try:
            return cliente.crudo(f"/repos/{repo}/contents/{quote(ruta)}?ref={quote(rama)}")
        except ErrorGitHub as e:
            return e

    with ThreadPoolExecutor(LECTURAS_A_LA_VEZ) as hilos:
        return dict(zip(rutas, hilos.map(leer, rutas)))


def leer_repo(cliente, repo: str) -> Lectura:
    salida = Lectura()
    try:
        salida.info = cliente.json(f"/repos/{repo}")
        rama = salida.info["default_branch"]
        arbol = cliente.json(f"/repos/{repo}/git/trees/{quote(rama)}?recursive=1")
        rutas = [t["path"] for t in arbol.get("tree", []) if t.get("type") == "blob"]
        rutas = [r for r in rutas if es_candidata(r) or credenciales.es_candidata(r)]
        textos = _leer_archivos(cliente, repo, rama, rutas)

        def leer(ruta: str) -> str:
            if isinstance(textos[ruta], ErrorGitHub):
                raise textos[ruta]
            return textos[ruta]

        salida.piezas = piezas(repo, [r for r in rutas if es_candidata(r)], leer)
        salida.usos = credenciales.usos(repo, rutas, leer)
    except ErrorGitHub as e:
        salida.piezas = None
        aviso = f"`{repo}`: el token de revision no lo puede leer ({e.estado})."
        salida.avisos.append(aviso)
        salida.usos.sin_leer.append(aviso)
        return salida
    if arbol.get("truncated"):
        aviso = f"`{repo}`: el arbol llega truncado; la revision puede no ver todas las piezas."
        salida.avisos.append(aviso)
        salida.usos.sin_leer.append(aviso)
    return salida


def leer_repos(cliente, m: dict) -> dict[str, Lectura]:
    return {repo: leer_repo(cliente, repo) for repo in sorted(repos(m))}


def revisar_repo(m: dict, repo: str, lectura: Lectura) -> list[str]:
    desajustes = list(lectura.avisos)
    if lectura.piezas is None:
        return desajustes
    sin_nodo, sin_pieza = comparar(m, repo, lectura.piezas)
    desajustes += [f"Pieza sin nodo: `{p}`. Declárala en el `cubre` de su nodo." for p in sorted(sin_nodo)]
    desajustes += [f"`cubre` sin pieza: `{p}` no existe en `{repo}`." for p in sorted(sin_pieza)]
    return desajustes


def terminos_privados(m: dict, infos: dict[str, dict | None], repo_datos: str | None, repo_publico: str | None = None) -> set[str]:
    """Lo que no puede aparecer en el repo publico: repos privados, clientes, IPs y credenciales del manifiesto."""
    terminos: set[str] = set()
    for repo, info in infos.items():
        if info and info.get("private"):
            terminos |= {repo, repo.split("/", 1)[1]}
    if repo_datos:
        terminos |= {repo_datos, repo_datos.split("/", 1)[1]}
    for n in m["nodos"]:
        if n.get("cliente"):
            terminos.add(str(n["cliente"]))
        for campo in ("donde", "identidad"):
            terminos |= {ip for ip in PATRON_IPV4.findall(str(n.get(campo, ""))) if _ip_que_identifica(ip)}
    terminos |= credenciales.nombres_privados(m, repo_publico)
    return {t for t in terminos if len(t) >= 4}


def _ip_que_identifica(texto: str) -> bool:
    """Las de loopback y la no especificada no dicen nada de nadie; cualquier otra IP del manifiesto si."""
    try:
        ip = ipaddress.IPv4Address(texto)
    except ValueError:
        return False
    return not (ip.is_loopback or ip.is_unspecified)


def revisar_privacidad(cliente, repo_publico: str, terminos: set[str]) -> list[str]:
    info = cliente.json(f"/repos/{repo_publico}")
    rama = info["default_branch"]
    arbol = cliente.json(f"/repos/{repo_publico}/git/trees/{quote(rama)}?recursive=1")
    rutas = [
        t["path"]
        for t in arbol.get("tree", [])
        if t.get("type") == "blob" and t.get("size", 0) <= MAX_BYTES and t["path"].endswith(EXTENSIONES_TEXTO)
    ]
    hallazgos = []
    for ruta, texto in _leer_archivos(cliente, repo_publico, rama, rutas).items():
        if isinstance(texto, ErrorGitHub):
            hallazgos.append(f"Privacidad: `{repo_publico}:{ruta}` no se ha podido leer ({texto.estado}).")
            continue
        for termino in sorted(terminos):
            if termino.lower() in texto.lower():
                hallazgos.append(f"Privacidad: `{repo_publico}:{ruta}` contiene un nombre privado del manifiesto (`{termino}`).")
    return hallazgos


def revisar(
    cliente,
    m: dict,
    repo_publico: str | None = None,
    repo_datos: str | None = None,
    issues: list[dict] | None = None,
    lecturas: dict[str, Lectura] | None = None,
) -> list[str]:
    """issues: salida de normalizar_issues, como en `validar`; sin ella no se miran.
    lecturas: lo que devuelve leer_repos, para no leer cada repo dos veces."""
    lecturas = leer_repos(cliente, m) if lecturas is None else lecturas
    desajustes = [d for repo, lectura in lecturas.items() for d in revisar_repo(m, repo, lectura)]
    desajustes += [f"Nodo {e}." for e in comparar_existe(m, {r: x.piezas for r, x in lecturas.items() if x.piezas is not None})]
    if issues is not None:
        desajustes += [f"{'I' + e[1:] if e.startswith('issue #') else 'Nodo ' + e}." for e in validar_issues(m, issues)]
    for dueno in sorted({r.split("/", 1)[0] for r in lecturas}):
        for r in cliente.paginar(f"/users/{quote(dueno)}/repos?type=owner&per_page=100"):
            if not r.get("fork") and not r.get("archived") and not r.get("private") and r["full_name"] not in lecturas:
                desajustes.append(f"Repo público sin nodo: `{r['full_name']}`.")
    if repo_publico:
        infos = {repo: x.info for repo, x in lecturas.items()}
        desajustes += revisar_privacidad(cliente, repo_publico, terminos_privados(m, infos, repo_datos, repo_publico))
    return desajustes


def informe(desajustes: list[str], fecha: str) -> str:
    if not desajustes:
        return f"Revisión del {fecha}: sin desajustes.\n"
    lineas = [
        f"Revisión nocturna del mapa, {fecha}: {len(desajustes)} desajustes.",
        "",
        "Cada línea es algo que el manifiesto no refleja. Se arregla en el manifiesto (nodo, `cubre`, `existe`, `issue`) o en el repo.",
        "",
    ]
    lineas += [f"- {d}" for d in desajustes]
    return "\n".join(lineas) + "\n"
