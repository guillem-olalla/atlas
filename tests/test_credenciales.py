import json
from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import DATOS
from starlette.testclient import TestClient

from atlas import __main__, credenciales
from atlas.catalogo import generar
from atlas.credenciales import comparar, fechas, informe, revisar, usos, validar
from atlas.fuente import construir_mapa
from atlas.servidor import crear_app

APP = "ejemplo/app"
WF = ".github/workflows/x.yml"
HOY = date(2026, 1, 15)
EJEMPLO = str(DATOS / "harness.yaml")


def leidos(archivos):
    return usos(APP, archivos, lambda ruta: archivos[ruta])


def sitios(archivos):
    encontrados = leidos(archivos)
    assert encontrados.sin_leer == []
    return set(encontrados.sitios)


def workflow(trabajo):
    return {WF: json.dumps({"on": "push", "jobs": {"a": trabajo}})}


# ---------- lo que nombran los archivos ----------


@pytest.mark.parametrize(
    ("trabajo", "esperado"),
    [
        ({"steps": [{"env": {"T": "${{ secrets.UNO }}"}}]}, {f"actions:{APP}#UNO"}),
        ({"environment": "produccion", "steps": [{"run": "x ${{ secrets['UNO'] }}"}]}, {f"actions:{APP}@produccion#UNO"}),
        ({"environment": {"name": "produccion"}, "steps": [{"with": {"k": "${{ secrets.uno || secrets.DOS }}"}}]},
         {f"actions:{APP}@produccion#UNO", f"actions:{APP}@produccion#DOS"}),
        ({"steps": [{"if": "secrets.UNO != ''"}]}, {f"actions:{APP}#UNO"}),
        ({"uses": "o/r/.github/workflows/y.yml@v1", "secrets": {"K": "${{ secrets.UNO }}"}}, {f"actions:{APP}#UNO"}),
        ({"uses": "./.github/workflows/y.yml", "secrets": "inherit"}, set()),
        ({"steps": [{"env": {"T": "${{ secrets.GITHUB_TOKEN }}"}}]}, set()),
        ({"steps": [{"run": "echo secrets.UNO; echo ${{ needs.secrets.outputs.x }}"}]}, set()),
    ],
)
def test_secretos_de_un_workflow(trabajo, esperado):
    assert sitios(workflow(trabajo)) == esperado


def test_secreto_fuera_de_los_jobs():
    assert sitios({WF: "env:\n  T: ${{ secrets.UNO }}\njobs: {}\n"}) == {f"actions:{APP}#UNO"}


@pytest.mark.parametrize(
    "trabajo",
    [
        {"steps": [{"env": {"T": "${{ secrets[matrix.nombre] }}"}}]},
        {"steps": [{"env": {"T": "${{ toJSON(secrets) }}"}}]},
        {"uses": "otro/repo/.github/workflows/y.yml@v1", "secrets": "inherit"},
        {"environment": "${{ inputs.donde }}", "steps": [{"env": {"T": "${{ secrets.UNO }}"}}]},
    ],
)
def test_lo_que_no_se_puede_saber_se_dice(trabajo):
    encontrados = leidos(workflow(trabajo))
    assert encontrados.sitios == {} and len(encontrados.sin_leer) == 1


def test_compose_env_file_y_variables():
    archivos = {
        "deploy/compose.yaml": """
services:
  a:
    env_file: [app.env]
    environment: {OTRA_API_KEY: x, CLAVE_FILE: /run/secrets/clave, MAX_TOKENS: 5, PUERTO: 1}
  b:
    env_file: {path: ./app.env}
    environment: [MI_TOKEN=x, MODO=y]
secrets:
  clave: {file: /srv/clave}
""",
        "deploy/app.env.example": "# comentario\nSESION_SECRET=\nPUERTO=80\nTOKEN_FILE=/x\n",
    }
    ruta = f"compose:{APP}:deploy/compose.yaml"
    assert sitios(archivos) == {f"{ruta}#clave", f"{ruta}#OTRA_API_KEY", f"{ruta}#MI_TOKEN", f"env:{APP}:deploy/app.env.example#SESION_SECRET"}


def test_env_file_sin_plantilla_se_dice():
    encontrados = leidos({"compose.yaml": "services: {a: {env_file: .env}}"})
    assert len(encontrados.sin_leer) == 1 and ".env.example" in encontrados.sin_leer[0]


def test_nunca_lee_un_env_real():
    leidas = []
    archivos = {"compose.yaml": "services: {a: {env_file: .env}}", ".env": "X_TOKEN=1", ".env.example": "X_TOKEN="}
    usos(APP, archivos, lambda r: leidas.append(r) or archivos[r])
    assert sorted(leidas) == [".env.example", "compose.yaml"]


def test_n8n_y_systemd():
    flujo = {"nodes": [{"credentials": {"tipoOAuth2": {"id": "1", "name": "Correo (pruebas) #2"}}}, {"credentials": {}}]}
    archivos = {
        "n8n/flujo.json": json.dumps(flujo),
        "deploy/x.service": "[Service]\nLoadCredential=clave.pem:/etc/x\nLoadCredentialEncrypted=otra\nExecStart=/bin/x\n",
    }
    assert sitios(archivos) == {f"n8n:{APP}#Correo (pruebas) #2", f"systemd:{APP}:deploy/x.service#clave.pem", f"systemd:{APP}:deploy/x.service#otra"}


def test_environment_file_de_systemd_se_dice():
    assert len(leidos({"x.service": "[Service]\nEnvironmentFile=/etc/x.env\n"}).sin_leer) == 1


def test_un_archivo_roto_se_dice_sin_copiarlo_y_no_tapa_a_los_demas():
    archivos = {WF: "a: [secreto-roto", "n8n/f.json": "{secreto-roto", "compose.yaml": "secrets: {clave: {}}"}
    encontrados = leidos(archivos)
    assert set(encontrados.sitios) == {f"compose:{APP}:compose.yaml#clave"}
    assert len(encontrados.sin_leer) == 2 and "secreto-roto" not in " ".join(encontrados.sin_leer)


# ---------- la forma de la seccion ----------


def test_el_ejemplo_es_valido(m):
    assert validar(m) == []


def test_sin_la_seccion_falla(m):
    del m["credenciales"]
    assert validar(m) == ["falta la seccion credenciales (o no es una lista)"]
    assert validar(None) == validar({"credenciales": {}}) == validar(m)


@pytest.mark.parametrize("campo", credenciales.OBLIGATORIOS)
def test_falta_un_campo(m, campo):
    del m["credenciales"][0][campo]
    assert any(e.endswith(f": falta {campo}") for e in validar(m))


@pytest.mark.parametrize(
    ("cambio", "esperado"),
    [
        ({"valor": "x"}, "clave desconocida 'valor'"),
        ({"clase": "magia"}, "clase magia"),
        ({"existe": "si"}, "existe tiene que ser true o false"),
        ({"caduca": "pronto"}, "caduca tiene que ser una fecha"),
        ({"caduca": "nunca"}, "sin fecha en caduca hace falta una fecha en revisar"),
        ({"caduca": "desconocida", "revisar": "luego"}, "sin fecha en caduca hace falta una fecha en revisar"),
        ({"caduca": "sin-crear", "revisar": HOY}, "caduca es sin-crear y existe es true"),
        ({"comprobado": "si"}, "comprobado tiene que ser una fecha"),
        ({"usan": ["fantasma"]}, "usan cita un nodo que no existe: fantasma"),
        ({"usan": "repo-app"}, "usan tiene que ser una lista"),
        ({"vive": ["en algun sitio"]}, "no tiene ninguna de las formas"),
        ({"vive": ["compose:ejemplo/app:deploy/compose.yaml#CLAVE_EJEMPLO"]}, "ya lo declara lectura-app"),
        ({"id": "clave-agente"}, "id repetido"),
        ({"issue": "1"}, "issue tiene que ser un numero"),
    ],
)
def test_forma_invalida(m, cambio, esperado):
    m["credenciales"][0].update(cambio)
    assert any(esperado in e for e in validar(m)), validar(m)


@pytest.mark.parametrize("prefijo", ["gh" + "p_", "github" + "_pat_", "sk" + "-", ""])
@pytest.mark.parametrize("campo", ["notas", "nombre", "id", "clave-nueva"])
def test_un_texto_con_forma_de_clave_falla_y_no_se_imprime(m, prefijo, campo):
    falso = prefijo + "Ab1" * 12  # inventado
    m["credenciales"][1][campo] = falso
    assert validar(m) == ["credencial numero 2: un texto tiene forma de clave; aqui solo van nombres"]
    m["credenciales"][1][falso] = "x"
    assert falso not in " ".join(validar(m))


# ---------- comparar con los archivos ----------


def todo_usado():
    return credenciales.Usos({f"actions:{APP}@produccion#TOKEN_EJEMPLO": {"a.yml"}, f"compose:{APP}:deploy/compose.yaml#CLAVE_EJEMPLO": {"c"}})


def test_cuadra(m):
    assert comparar(m, APP, todo_usado()) == []
    assert comparar(m, "ejemplo/infra", credenciales.Usos()) == []


def test_usada_y_sin_declarar(m):
    encontrados = todo_usado()
    encontrados.anotar(f"compose:{APP}:deploy/compose.yaml#nueva", "deploy/compose.yaml")
    assert comparar(m, APP, encontrados) == [f"credencial sin declarar: compose:{APP}:deploy/compose.yaml#nueva (en deploy/compose.yaml)"]


def test_usada_en_otro_entorno(m):
    encontrados = todo_usado()
    encontrados.anotar(f"actions:{APP}#TOKEN_EJEMPLO", "b.yml (job b)")
    errores = comparar(m, APP, encontrados)
    assert len(errores) == 1 and errores[0].startswith(f"credencial en otro entorno: actions:{APP}#TOKEN_EJEMPLO (en b.yml (job b))")


def test_declarada_y_sin_uso(m):
    encontrados = todo_usado()
    del encontrados.sitios[f"actions:{APP}@produccion#TOKEN_EJEMPLO"]
    assert [e.split(":")[0] for e in comparar(m, APP, encontrados)] == ["credencial sin uso"]
    m["credenciales"][0]["existe"] = False  # prevista: todavia no la usa nadie
    assert comparar(m, APP, encontrados) == []


# ---------- fechas ----------


@pytest.mark.parametrize(("dias", "avisa"), [(-1, True), (0, True), (13, True), (14, False)])
def test_aviso_a_menos_de_14_dias(m, dias, avisa):
    m["credenciales"][0]["caduca"] = HOY + timedelta(dias)
    assert bool(fechas(m, HOY)) is avisa


def test_revision_vencida_y_prevista(m):
    m["credenciales"][1]["revisar"] = HOY
    assert fechas(m, HOY) == [f"`clave-agente`: tocaba revisarla el {HOY}."]
    m["credenciales"][1]["revisar"] = HOY + timedelta(1)
    m["credenciales"][0].update(caduca=HOY, existe=False)
    assert fechas(m, HOY) == []


def test_la_caducidad_no_hace_fallar_un_pr(m):
    m["credenciales"][0]["caduca"] = date(2020, 1, 1)
    assert validar(m) == []


# ---------- la revision nocturna ----------


def test_revision_en_orden(m):
    apartados = revisar(m, {APP: todo_usado()}, HOY)
    assert apartados == {}
    assert informe(m, apartados, "hoy").startswith("Revisión de credenciales del hoy: todas declaradas")


def test_un_repo_sin_leer_es_un_aviso_y_no_un_visto_bueno(m):
    apartados = revisar(m, {APP: todo_usado(), "ejemplo/infra": credenciales.Usos(sin_leer=["`ejemplo/infra`: no se lee."])}, HOY)
    assert apartados == {"Sin leer": ["`ejemplo/infra`: no se lee."]}
    texto = informe(m, apartados, "hoy")
    assert "1 avisos" in texto and "- `ejemplo/infra`: no se lee." in texto
    assert "- `acceso-servidor`: portatil de persona-a" in texto  # lo que ningun archivo puede confirmar


# ---------- ni la web ni el catalogo ----------


def _con_marcas(m):
    """Una credencial rota y otra buena, con una marca en cada texto."""
    m["credenciales"][0].update({k: f"MARCA-{k}" for k in credenciales.OBLIGATORIOS})
    m["credenciales"][1].update({k: "MARCA" for k in ("nombre", "cuenta", "permisos", "fuente", "si_falla")})
    assert "MARCA" in " ".join(validar(m))
    return m


def test_la_web_no_ensena_nada_de_credenciales(m, issues):
    mapa = construir_mapa(_con_marcas(m), issues, "u/", None, datetime(2026, 1, 2, tzinfo=timezone.utc))
    with TestClient(crear_app(lambda: mapa, intervalo=3600)) as c:
        respuestas = [c.get("/api/mapa"), c.get("/salud")]
    for r in respuestas:
        assert r.status_code == 200
        for texto in ("MARCA", "credenciales", "TOKEN_EJEMPLO", "CLAVE_EJEMPLO", "acceso-servidor"):
            assert texto not in r.text
    assert set(mapa) == {"version", "actualizado", "capas", "fases", "nodos", "aristas", "errores_manifiesto", "generado_en", "token_caduca"}


def test_el_catalogo_no_ensena_nada_de_credenciales(m):
    con = generar(_con_marcas(m), "u/", "o")
    del m["credenciales"]
    assert con == generar(m, "u/", "o") and "MARCA" not in con


# ---------- linea de comandos ----------


@pytest.fixture
def repo_local(tmp_path):
    from test_revision import CI, COMPOSE

    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / "deploy").mkdir()
    (tmp_path / ".github/workflows/ci.yml").write_text(CI, encoding="utf-8")
    (tmp_path / "deploy/compose.yaml").write_text(COMPOSE, encoding="utf-8")
    return tmp_path


def test_validar_un_pr_que_anade_un_secreto_de_compose(repo_local, capsys):
    orden = ["validar", EJEMPLO, "--local", f"{APP}={repo_local}"]
    assert __main__.main(orden) == 0
    assert "credenciales 3" in capsys.readouterr().out
    compose = repo_local / "deploy/compose.yaml"
    compose.write_text(compose.read_text(encoding="utf-8") + "  NUEVO:\n    file: /srv/y\n", encoding="utf-8")
    assert __main__.main(orden) == 1
    # Con fallos, lo que no es un recuento es un error: hay quien lee esta salida linea a linea.
    assert capsys.readouterr().out.splitlines() == [
        f"piezas locales de {APP}: 2",
        f"credencial sin declarar: compose:{APP}:deploy/compose.yaml#NUEVO (en deploy/compose.yaml)",
    ]


def test_validar_falla_con_un_nombre_que_no_se_puede_saber(repo_local, capsys):
    (repo_local / ".github/workflows/ci.yml").write_text("jobs: {a: {steps: [{run: '${{ toJSON(secrets) }}'}]}}", encoding="utf-8")
    assert __main__.main(["validar", EJEMPLO, "--local", f"{APP}={repo_local}"]) == 1
    assert "credencial que no se puede saber: " in capsys.readouterr().out


@pytest.mark.parametrize("roto", [False, True])
def test_la_orden_revision_escribe_los_dos_informes_y_sus_salidas(tmp_path, monkeypatch, roto):
    from test_revision import ClienteFalso, repos_que_cuadran

    repos = repos_que_cuadran()
    if roto:
        del repos["ejemplo/infra"]
    monkeypatch.setattr(__main__, "Cliente", lambda token: ClienteFalso(repos))
    monkeypatch.setattr(credenciales, "fechas", lambda m, hoy: [])  # el ejemplo tiene fechas fijas
    monkeypatch.setenv("ATLAS_TOKEN_REVISION", "de-prueba")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "salida"))
    (tmp_path / "issues.json").write_text(json.dumps([{"number": n, "state": "OPEN", "labels": []} for n in (1, 2, 3)]), encoding="utf-8")
    orden = ["revision", EJEMPLO, "--salida", str(tmp_path / "a.md"), "--salida-credenciales", str(tmp_path / "b.md")]
    assert __main__.main([*orden, "--issues", str(tmp_path / "issues.json")]) == 0
    hay = "true" if roto else "false"
    assert (tmp_path / "salida").read_text(encoding="utf-8") == f"hay_desajustes={hay}\nhay_credenciales={hay}\n"
    assert ("no lo puede leer" in (tmp_path / "b.md").read_text(encoding="utf-8")) is roto
    assert ("no lo puede leer" in (tmp_path / "a.md").read_text(encoding="utf-8")) is roto
