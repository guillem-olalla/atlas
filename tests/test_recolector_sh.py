"""deploy/recolector.sh revisa con las reglas de atlas/emisores.py antes de escribir: una linea que el
servicio no entiende cierra la puerta a todos. Aqui se compara lo que dicen los dos. Las ordenes enteras,
con sudo y un contenedor de verdad, las prueba tests/emisores_imagen.sh en el job `imagen`."""
import itertools
import subprocess
from pathlib import Path

import pytest
from ayuda import ARCHIVO, OTRO_TOKEN, TOKEN
from test_evento import CONTENIDO

from atlas.emisores import ErrorEmisores, interpretar
from atlas.evento import es_id

SCRIPT = Path(__file__).parents[1] / "deploy" / "recolector.sh"


def bash(orden, *argumentos, entrada=b"", **entorno):
    return subprocess.run(["bash", "-c", f'source "$1"; shift; {orden}', "prueba", str(SCRIPT), *argumentos], input=entrada, capture_output=True, timeout=30,
                          env={"PATH": "/usr/bin:/bin:/usr/local/bin", **entorno})


def dice_el_script(funcion, valores):
    r = bash(f"while IFS= read -r -d '' x; do if {funcion} \"$x\"; then echo si; else echo no; fi; done", entrada=b"".join(v.encode() + b"\0" for v in valores))
    assert r.returncode == 0, r.stderr
    return [x == b"si" for x in r.stdout.split()]


def test_el_script_y_el_servicio_aceptan_los_mismos_ids():
    partes = ["a", "7", "ab1", "7mares", "123abc", "1234abc", "1234abcd", "a1b2c3", "a1b2c3d", "x" * 16, "x" * 17, "123" + "x" * 16, "123" + "x" * 17, "A", "ñ", "", "a_b", "a.b"]
    casos = [x for x in CONTENIDO if isinstance(x, str)]
    casos += ["-".join(c) for n in (1, 2, 3) for c in itertools.product(partes, repeat=n)]
    casos += ["-".join(["ab"] * n) for n in range(1, 8)] + ["-".join(["x" * 8] * 4 + ["x" * n]) for n in range(1, 9)]
    deben = [es_id(c) for c in casos]
    assert 0 < sum(deben) < len(casos)
    assert [c for c, s, d in zip(casos, dice_el_script("es_id", casos), deben, strict=True) if s != d] == []


def test_los_origenes_van_separados_por_comas_y_sin_huecos():
    casos = ["agente-x", "agente-x,7mares", "", ",", "agente-x,", ",agente-x", "agente-x,,servicio-y", "agente-x servicio-y", "agente-x,1234palabras", "*"]
    assert dice_el_script("son_origenes", casos) == [all(es_id(o) for o in c.split(",")) for c in casos]


BUENOS = [
    ARCHIVO, "", "\n# nada\n", "# solo un comentario", f"emisor-uno {TOKEN} agente-x", f"  emisor-uno\t{TOKEN}   agente-x\r\n", "# comentario con ñ\n",
]
MALOS = [
    f"emisor-uno {TOKEN}", f"emisor-uno {TOKEN} agente-x servicio-y", "emisor-uno corto agente-x", f"emisor-uno {'x' * 129} agente-x",
    f"emisor-uno {TOKEN}! agente-x", f"Emisor {TOKEN} agente-x", f"1234palabras {TOKEN} agente-x", f"emisor-uno {TOKEN} agente-x,", f"emisor-uno {TOKEN} *",
    f"emisor-uno {TOKEN} agente-x\nemisor-uno {OTRO_TOKEN} agente-x", f"emisor-uno {TOKEN} agente-x\nemisor-dos {TOKEN} agente-x",
]


@pytest.mark.parametrize("texto", BUENOS + MALOS)
def test_el_script_y_el_servicio_leen_igual_el_archivo_entero(tmp_path, texto):
    ruta = tmp_path / "emisores"
    ruta.write_bytes(texto.encode())
    r = bash('revisar "$1"', str(ruta))
    try:
        interpretar(ruta.read_bytes().decode())
        motivo = ""
    except ErrorEmisores as e:
        motivo = str(e)
    assert bool(motivo) == (texto in MALOS)
    assert r.stderr.decode().strip() == motivo  # el mismo motivo y la misma linea, y nada de lo que pone
    assert (r.returncode == 0) == (motivo == "")


@pytest.mark.parametrize("crudo", [b"# \xff\xfe\n", b"# a\x00b\n", b"# a\x0bb\n", f"emisor\u00a0{TOKEN} agente-x".encode()])
def test_lo_raro_no_lo_da_por_bueno(tmp_path, crudo):
    ruta = tmp_path / "emisores"
    ruta.write_bytes(crudo)
    r = bash('revisar "$1"', str(ruta))
    assert r.returncode == 1 and r.stderr


@pytest.mark.parametrize(("argumentos", "motivo"), [
    (["1234palabras", "agente-x"], "el emisor no tiene forma de id (atlas/evento.py)"),
    (["Emisor", "agente-x"], "el emisor no tiene forma de id (atlas/evento.py)"),
    (["emisor-uno", "agente-x,"], "un origen no tiene forma de id (atlas/evento.py)"),
    (["emisor-uno", "agente-x,1234palabras"], "un origen no tiene forma de id (atlas/evento.py)"),
    (["emisor-uno", "agente-x", "servicio-y"], "separados por comas"),
    (["emisor-uno"], "faltan sus origenes"),
    ([], "falta el nombre"),
    (["--quitar"], "falta el nombre"),
    (["--quitar", "../github_token"], "no puede ser de un emisor"),
    (["--quitar", "uno", "dos"], "solo hace falta el nombre"),
    (["--rotar", "a b"], "no puede ser de un emisor"),
    (["--borrar", "emisor-uno"], "no conozco esa orden"),
])
def test_una_orden_mal_escrita_no_llega_a_tocar_nada(argumentos, motivo):
    """Se rechaza antes de mirar quien la ejecuta ni si hay carpeta."""
    r = subprocess.run(["bash", str(SCRIPT), *argumentos], capture_output=True, text=True, timeout=30)
    assert r.returncode != 0 and motivo in r.stderr
