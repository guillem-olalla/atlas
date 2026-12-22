"""Linea de comandos del Atlas.

    python -m atlas validar MANIFIESTO [--issues issues.json] [--local REPO=CARPETA ...]
    python -m atlas catalogo MANIFIESTO SALIDA --url-issues URL [--origen TEXTO]
    python -m atlas revision MANIFIESTO --salida INFORME [--salida-credenciales INFORME] [--issues issues.json]
                             [--publico REPO] [--datos REPO]

`validar` comprueba tambien la seccion `credenciales`: su forma y, con --local, que cada credencial que
nombran los archivos de ese repo este declarada. Lo que no es un error sale solo si todo esta bien: con
fallos, cada linea que no es un recuento es un error.

`revision` lee el token del archivo que diga ATLAS_TOKEN_REVISION_FILE o de la variable
ATLAS_TOKEN_REVISION. Sale con 0 aunque haya desajustes (los informes dicen cuantos) y escribe en
GITHUB_OUTPUT, si existe, `hay_desajustes=true|false` y, con --salida-credenciales,
`hay_credenciales=true|false`. El segundo es true tambien si algo no se ha podido leer.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import catalogo, credenciales, manifiesto, revision
from .fuente import leer_token
from .github import Cliente
from .piezas import piezas_locales


def _issues(ruta: str | None) -> list[dict] | None:
    return manifiesto.normalizar_issues(json.loads(Path(ruta).read_text(encoding="utf-8"))) if ruta else None


def _validar(args) -> int:
    m = manifiesto.cargar(args.manifiesto)
    issues = _issues(args.issues)
    locales, usos = {}, {}
    for par in args.local or []:
        repo, _, carpeta = par.partition("=")
        locales[repo] = piezas_locales(repo, carpeta)
        usos[repo] = credenciales.usos_locales(repo, carpeta)
    errores = manifiesto.validar(m, issues, locales) + credenciales.validar(m)
    for repo, encontrados in usos.items():
        errores += credenciales.comparar(m, repo, encontrados)
        errores += [f"credencial que no se puede saber: {s}" for s in encontrados.sin_leer]
    if isinstance(m, dict) and isinstance(m.get("nodos"), list) and isinstance(m.get("aristas"), list) and not errores:
        print("\n".join(manifiesto.resumen(m)))
        print(f"credenciales {len(credenciales.lista(m))}")
    if issues is not None:
        print(f"issues comprobadas {len(issues)}")
    for repo, encontradas in locales.items():
        print(f"piezas locales de {repo}: {len(encontradas)}")
    print("\n".join(errores) or "OK")
    return 1 if errores else 0


def _catalogo(args) -> int:
    m = manifiesto.cargar(args.manifiesto)
    texto = catalogo.generar(m, args.url_issues, args.origen or args.manifiesto)
    Path(args.salida).write_text(texto, encoding="utf-8", newline="\n")
    print("filas", texto.count("\n| `"))
    return 0


def _revision(args) -> int:
    ruta_token = os.environ.get("ATLAS_TOKEN_REVISION_FILE")
    token = leer_token(ruta_token) if ruta_token else os.environ.get("ATLAS_TOKEN_REVISION", "").strip()
    if not token:
        print("falta el token de revision (ATLAS_TOKEN_REVISION)", file=sys.stderr)
        return 2
    m = manifiesto.cargar(args.manifiesto)
    cliente = Cliente(token)
    ahora = datetime.now(timezone.utc)
    fecha = ahora.strftime("%Y-%m-%d %H:%M UTC")
    lecturas = revision.leer_repos(cliente, m)
    desajustes = revision.revisar(cliente, m, args.publico, args.datos, _issues(args.issues), lecturas)
    Path(args.salida).write_text(revision.informe(desajustes, fecha), encoding="utf-8")
    print(f"desajustes {len(desajustes)}")
    salidas = {"hay_desajustes": bool(desajustes)}
    if args.salida_credenciales:
        apartados = credenciales.revisar(m, {r: x.usos for r, x in lecturas.items()}, ahora.date())
        Path(args.salida_credenciales).write_text(credenciales.informe(m, apartados, fecha), encoding="utf-8")
        print(f"avisos de credenciales {sum(map(len, apartados.values()))}")
        salidas["hay_credenciales"] = bool(apartados)
    salida_gh = os.environ.get("GITHUB_OUTPUT")
    if salida_gh:
        with open(salida_gh, "a", encoding="utf-8") as f:
            f.writelines(f"{nombre}={'true' if hay else 'false'}\n" for nombre, hay in salidas.items())
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="atlas")
    sub = p.add_subparsers(dest="orden", required=True)
    v = sub.add_parser("validar")
    v.add_argument("manifiesto")
    v.add_argument("--issues")
    v.add_argument("--local", action="append", help="REPO=CARPETA, repetible")
    v.set_defaults(f=_validar)
    c = sub.add_parser("catalogo")
    c.add_argument("manifiesto")
    c.add_argument("salida")
    c.add_argument("--url-issues", required=True)
    c.add_argument("--origen")
    c.set_defaults(f=_catalogo)
    r = sub.add_parser("revision")
    r.add_argument("manifiesto")
    r.add_argument("--salida", required=True)
    r.add_argument("--salida-credenciales")
    r.add_argument("--issues", help="con ella, avisa de las issues sin nodo, como en validar")
    r.add_argument("--publico")
    r.add_argument("--datos")
    r.set_defaults(f=_revision)
    args = p.parse_args(argv)
    return args.f(args)


if __name__ == "__main__":
    sys.exit(main())
