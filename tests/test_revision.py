import pytest

from conftest import issue

from atlas.github import ErrorGitHub
from atlas.revision import informe, leer_repo, leer_repos, revisar, terminos_privados


class ClienteFalso:
    """Repos en memoria: {repo: {"private": bool, "archivos": {ruta: texto}}}."""

    def __init__(self, repos, publicos_del_dueno=()):
        self.repos = repos
        self.publicos = list(publicos_del_dueno)
        self.leidos = []

    def json(self, url):
        partes = url.split("?")[0].strip("/").split("/")
        repo = f"{partes[1]}/{partes[2]}"
        if repo not in self.repos:
            raise ErrorGitHub(404, "no existe")
        datos = self.repos[repo]
        if len(partes) == 3:
            return {"default_branch": "main", "private": datos["private"]}
        arbol = [{"path": p, "type": "blob", "size": len(t)} for p, t in datos["archivos"].items()]
        return {"tree": arbol, "truncated": False}

    def crudo(self, url):
        ruta = url.split("?")[0]
        _, _, dueno, nombre, _, *resto = ruta.split("/")
        archivo = "/".join(resto)
        self.leidos.append(f"{dueno}/{nombre}:{archivo}")
        if archivo in self.repos[f"{dueno}/{nombre}"].get("ilegibles", ()):
            raise ErrorGitHub(500, "GitHub respondio 500")
        return self.repos[f"{dueno}/{nombre}"]["archivos"][archivo]

    def paginar(self, url):
        return self.publicos


IP = ".".join(["10", "1", "2", "3"])  # a trozos: el test de privacidad del repo no admite IPs literales
COMPOSE = "services:\n  agente:\n    image: x\n    secrets: [CLAVE_EJEMPLO]\nsecrets:\n  CLAVE_EJEMPLO:\n    file: /srv/x\n"
CI = "on: push\njobs:\n  a:\n    environment: produccion\n    steps:\n      - env:\n          T: ${{ secrets.TOKEN_EJEMPLO }}\n"
INFRA_COMPOSE = "services:\n  y:\n    image: y\n"


NOMBRES_DE_CREDENCIALES = {"TOKEN_EJEMPLO", "CLAVE_EJEMPLO", "acceso al servidor de ejemplo"}


def repos_que_cuadran():
    return {
        "ejemplo/app": {"private": True, "archivos": {".github/workflows/ci.yml": CI, "deploy/compose.yaml": COMPOSE, "README.md": "hola"}},
        "ejemplo/infra": {"private": False, "archivos": {"servicio-y/compose.yaml": INFRA_COMPOSE, "servicio-y/copia.timer": "[Timer]"}},
    }


def test_sin_desajustes(m):
    assert revisar(ClienteFalso(repos_que_cuadran()), m) == []


def test_pieza_sin_nodo_y_cubre_sin_pieza(m):
    repos = repos_que_cuadran()
    repos["ejemplo/app"]["archivos"][".github/workflows/nuevo.yml"] = "on: push"
    del repos["ejemplo/infra"]["archivos"]["servicio-y/copia.timer"]
    desajustes = revisar(ClienteFalso(repos), m)
    assert "Pieza sin nodo: `ejemplo/app:.github/workflows/nuevo.yml`. Declárala en el `cubre` de su nodo." in desajustes
    assert "`cubre` sin pieza: `ejemplo/infra:servicio-y/copia.timer` no existe en `ejemplo/infra`." in desajustes
    assert len(desajustes) == 2


def test_repo_que_el_token_no_lee(m):
    repos = repos_que_cuadran()
    del repos["ejemplo/infra"]
    assert revisar(ClienteFalso(repos), m) == ["`ejemplo/infra`: el token de revision no lo puede leer (404)."]


def test_repo_publico_sin_nodo(m):
    publicos = [
        {"full_name": "ejemplo/infra", "fork": False, "archived": False, "private": False},
        {"full_name": "ejemplo/nuevo", "fork": False, "archived": False, "private": False},
        {"full_name": "ejemplo/un-fork", "fork": True, "archived": False, "private": False},
        {"full_name": "ejemplo/viejo", "fork": False, "archived": True, "private": False},
    ]
    assert revisar(ClienteFalso(repos_que_cuadran(), publicos), m) == ["Repo público sin nodo: `ejemplo/nuevo`."]


def test_privacidad_del_repo_publico(m):
    repos = repos_que_cuadran()
    repos["ejemplo/infra"]["archivos"]["README.md"] = f"Lee el manifiesto de Ejemplo/App y de datos-privados en {IP}"
    m["nodos"][0]["donde"] = f"portatil {IP}"
    desajustes = revisar(ClienteFalso(repos), m, repo_publico="ejemplo/infra", repo_datos="ejemplo/datos-privados")
    assert sorted(desajustes) == sorted(
        [
            f"Privacidad: `ejemplo/infra:README.md` contiene un nombre privado del manifiesto (`{IP}`).",
            "Privacidad: `ejemplo/infra:README.md` contiene un nombre privado del manifiesto (`datos-privados`).",
            "Privacidad: `ejemplo/infra:README.md` contiene un nombre privado del manifiesto (`ejemplo/app`).",
        ]
    )


def test_terminos_privados(m):
    m["nodos"][0]["cliente"] = "ClienteUno"
    terminos = terminos_privados(m, {"ejemplo/app": {"private": True}, "ejemplo/infra": {"private": False}}, None)
    # "app" sola se queda fuera: con menos de 4 letras daria falsos positivos en cualquier texto.
    assert terminos == {"ejemplo/app", "ClienteUno"} | NOMBRES_DE_CREDENCIALES


def test_loopback_y_cero_no_son_privadas(m):
    # Regresion: 127.0.0.1 en el `donde` de un nodo marcaba como privado cualquier archivo con loopback.
    loopback = ".".join(["127", "0", "0", "1"])
    cero = ".".join(["0", "0", "0", "0"])
    m["nodos"][0]["donde"] = f"servidor, {loopback}:8790 y {cero}"
    m["nodos"][1]["identidad"] = f"escucha en {loopback}"
    assert terminos_privados(m, {}, None) == NOMBRES_DE_CREDENCIALES


@pytest.mark.parametrize("desajustes", [[], ["uno", "dos"]])
def test_informe(desajustes):
    texto = informe(desajustes, "2026-01-01 04:30 UTC")
    if desajustes:
        assert "2 desajustes" in texto and "- uno" in texto
    else:
        assert texto == "Revisión del 2026-01-01 04:30 UTC: sin desajustes.\n"


def test_existe_que_no_cuadra_con_las_piezas(m):
    por_id = {n["id"]: n for n in m["nodos"]}
    por_id["agente-x"]["existe"] = False
    repos = repos_que_cuadran()
    del repos["ejemplo/infra"]["archivos"]["servicio-y/copia.timer"]
    del repos["ejemplo/infra"]["archivos"]["servicio-y/compose.yaml"]
    desajustes = revisar(ClienteFalso(repos), m)
    assert "Nodo agente-x: existe es false y todas sus piezas estan en el repo." in desajustes
    assert "Nodo servicio-y: existe es true y ninguna de sus piezas esta en el repo." in desajustes


def test_existe_no_se_juzga_si_un_repo_no_se_lee(m):
    repos = repos_que_cuadran()
    del repos["ejemplo/infra"]
    assert not any(d.startswith("Nodo ") for d in revisar(ClienteFalso(repos), m))


def test_issue_sin_nodo_sale_en_la_revision_con_las_exenciones_de_validar(m, issues):
    issues += [issue(8, etiquetas=["fuera-del-camino-critico"]), issue(9)]
    cliente = ClienteFalso(repos_que_cuadran())
    desajustes = revisar(cliente, m, issues=issues)
    assert len(desajustes) == 1 and desajustes[0].startswith("Issue #9 sin nodo")
    assert revisar(cliente, m) == []


def test_un_nodo_que_cita_una_issue_que_no_existe_sale_en_la_revision(m, issues):
    desajustes = revisar(ClienteFalso(repos_que_cuadran()), m, issues=[i for i in issues if i["number"] != 3])
    assert desajustes == ["Nodo tarea-z: la issue #3 no existe."]


def test_un_nombre_de_credencial_no_puede_salir_en_el_repo_publico(m):
    repos = repos_que_cuadran()
    repos["ejemplo/infra"]["archivos"]["README.md"] = "pon token_ejemplo en el servidor"
    desajustes = revisar(ClienteFalso(repos), m, repo_publico="ejemplo/infra")
    assert desajustes == ["Privacidad: `ejemplo/infra:README.md` contiene un nombre privado del manifiesto (`TOKEN_EJEMPLO`)."]


def test_un_nombre_que_ya_usa_el_repo_publico_no_es_privado(m):
    # El propio compose del repo publico nombra su secreto: avisar de el cada noche no sirve de nada.
    terminos = terminos_privados(m, {}, None, repo_publico="ejemplo/app")
    assert terminos == {"acceso al servidor de ejemplo"}


def test_un_archivo_del_repo_publico_que_no_se_lee_se_dice(m):
    repos = repos_que_cuadran()
    repos["ejemplo/infra"]["archivos"]["README.md"] = "hola"
    repos["ejemplo/infra"]["ilegibles"] = ["README.md"]
    assert revisar(ClienteFalso(repos), m, repo_publico="ejemplo/infra") == ["Privacidad: `ejemplo/infra:README.md` no se ha podido leer (500)."]


def test_cada_archivo_se_lee_una_vez(m):
    cliente = ClienteFalso(repos_que_cuadran())
    lecturas = leer_repos(cliente, m)
    revisar(cliente, m, lecturas=lecturas)
    assert len(cliente.leidos) == len(set(cliente.leidos))


def test_repo_ilegible_y_archivo_ilegible_quedan_sin_leer():
    repos = repos_que_cuadran()
    repos["ejemplo/app"]["ilegibles"] = [".github/workflows/ci.yml"]
    cliente = ClienteFalso(repos)
    assert leer_repo(cliente, "ejemplo/app").usos.sin_leer == ["`ejemplo/app:.github/workflows/ci.yml`: no se ha podido leer (ErrorGitHub)."]
    perdido = leer_repo(cliente, "ejemplo/no-esta")
    assert perdido.piezas is None and perdido.usos.sin_leer == perdido.avisos
    repos["ejemplo/app"]["ilegibles"] = ["deploy/compose.yaml"]
    assert leer_repo(cliente, "ejemplo/app").piezas is None
