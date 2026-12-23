"""Privacidad: en un evento no cabe nada que no este en la lista blanca, ni de campo ni de valor."""
import json
from datetime import timedelta

import pytest
from ayuda import INICIO, evento

from atlas.evento import CAMPOS, ENTEROS, LARGO, MOTORES, RESULTADOS, TIPOS, Rechazo, leer_modelos, validar

COMPLETO = {
    "ts": "2026-01-15T09:59:59.123456Z", "origen": "agente-x", "destino": "servicio-y", "tipo": "modelo",
    "agente": "agente-x:0a1b2c3d", "issue": 12, "pr": 34, "resultado": "ok", "latencia_ms": 850, "coste_estimado": 0.0123,
    "motor": "opencode", "modelo": "claude-opus-5-6", "tokens_entrada": 1200, "tokens_salida": 340, "regla_router": "revision-larga",
}
# Partido para que este archivo no lleve un correo entero: test_privacidad_repo.py los busca.
CORREO = "persona" + "@" + "ejemplo.invalid"
CONTENIDO = [
    "Resume el contrato y mandaselo",
    "resume el contrato",
    CORREO,
    "/home/persona/notas.md",
    "C:\\Users\\persona",
    "carpeta/archivo.md",
    "https://ejemplo.invalid/x",
    "sk-ant-api03-AbCdEf0123456789AbCdEf0123456789",
    "ghp_0123456789abcdefghijABCDEFGHIJ012345",
    "0123456789abcdef0123456789abcdef01234567",
    "sk-ant-api03-abcdef0123456789",
    "ghp-0123456789abcdefghij",
    "akia0123456789abcdef",
    "4f9a2b7c1d8e",
    "1234palabras",
    "12palabras3",
    "a8f5f167f44f4964e6c998dee827110c",
    "clave-a8f5f167f44f4964e6c998dee827110c",
    "600-111-222",
    "una-frase-larga-escrita-con-guiones",
    "Agente-X",
    "agente-x\n",
    "agente-x ",
    "agente--x",
    "-agente",
    "аgente-x",  # la primera letra es cirilica
    "agente-x٣",  # cifra arabiga, que \d aceptaria
    "x" * 5000,
    "",
    "<script>",
    None, True, [], {}, ["ok"], {"texto": "hola"},
]


def crudo(e):
    return json.dumps(e).encode()


def rechazo(cuerpo, **opciones):
    with pytest.raises(Rechazo) as r:
        validar(cuerpo if isinstance(cuerpo, bytes) else crudo(cuerpo), INICIO, **opciones)
    return r.value


def test_un_evento_completo_entra_igual_que_sale():
    e = validar(crudo(COMPLETO), INICIO)
    assert e == COMPLETO
    assert list(e) == [c for c in CAMPOS if c != "despliegue"]


def test_un_evento_minimo_entra_sin_inventar_nada():
    assert validar(crudo(evento()), INICIO) == evento(ts="2026-01-15T10:00:00.000000Z")


def test_la_lista_blanca_es_la_acordada():
    assert set(CAMPOS) == {
        "ts", "origen", "destino", "tipo", "agente", "issue", "pr", "resultado", "latencia_ms", "coste_estimado", "despliegue",
        "motor", "modelo", "tokens_entrada", "tokens_salida", "regla_router",
    }


@pytest.mark.parametrize("campo", ["prompt", "texto", "mensaje", "argumentos", "herramienta", "usuario", "id", "emisor", "Ts", "ts ", "", CORREO])
def test_un_campo_de_mas_rechaza_el_evento_entero_y_no_se_repite_en_el_error(campo):
    r = rechazo({**COMPLETO, campo: "x"})
    assert (r.motivo, r.campo) == ("campo fuera de la lista", None)


@pytest.mark.parametrize("valor", CONTENIDO, ids=lambda v: repr(v)[:30])
@pytest.mark.parametrize("campo", CAMPOS)
def test_ningun_campo_admite_contenido(campo, valor):
    base = evento(tipo="despliegue") if campo == "despliegue" else evento()
    r = rechazo({**base, campo: valor})
    assert r.campo == campo
    assert r.motivo == "valor no permitido"


@pytest.mark.parametrize("ident", ["7mares", "3cerditos", "7mares-cuentas", "tienda-24horas", "101dalmatas-web", "k8s", "7m"])
def test_un_id_puede_llevar_cifras_delante_de_una_palabra(ident):
    for campo in ("origen", "destino", "agente", "regla_router"):
        assert validar(crudo(evento(**{campo: ident})), INICIO)[campo] == ident
    assert validar(crudo(evento(tipo="despliegue", despliegue=ident + "@1a2b3c4")), INICIO)


@pytest.mark.parametrize("campo", sorted(ENTEROS))
def test_los_enteros_tienen_tope_y_son_enteros(campo):
    minimo, maximo = ENTEROS[campo]
    for bueno in (minimo, maximo):
        assert validar(crudo(evento(**{campo: bueno})), INICIO)[campo] == bueno
    for malo in (minimo - 1, maximo + 1, 1.5, float(minimo), "1", True, 10**30):
        assert rechazo(evento(**{campo: malo})).campo == campo


def test_el_coste_es_un_numero_de_0_a_1000_con_seis_decimales():
    assert validar(crudo(evento(coste_estimado=0.00012345678)), INICIO)["coste_estimado"] == 0.000123
    assert validar(crudo(evento(coste_estimado=0)), INICIO)["coste_estimado"] == 0
    for malo in (-0.01, 1000.01, "0.1", False):
        assert rechazo(evento(coste_estimado=malo)).campo == "coste_estimado"
    for literal in (b"NaN", b"Infinity", b"-Infinity"):
        assert rechazo(crudo(evento(coste_estimado=1)).replace(b": 1}", b": " + literal + b"}")).motivo == "no es JSON"
    assert rechazo(crudo(evento(coste_estimado=1)).replace(b": 1}", b": 1e999}")).campo == "coste_estimado"


@pytest.mark.parametrize(("campo", "lista"), [("tipo", TIPOS), ("resultado", RESULTADOS), ("motor", MOTORES)])
def test_las_listas_cerradas_estan_cerradas(campo, lista):
    for bueno in lista:
        extra = {"despliegue": "app@1a2b3c4"} if bueno == "despliegue" else {}
        assert validar(crudo(evento(**{campo: bueno}, **extra)), INICIO)[campo] == bueno
    assert rechazo(evento(**{campo: "otra-cosa"})).campo == campo


@pytest.mark.parametrize("modelo", [
    "claude-opus-5-6", "claude-haiku-5-5", "claude-sonnet-4-5-20250929", "gpt-5.1-codex-max", "gpt-4o-mini", "o3-mini", "gemini-3-pro-preview",
    "claude", "deepseek-v3.2", "deepseek-r1-0528", "qwen3-coder-480b", "llama3.1-8b-instruct", "kimi-k2.5", "mixtral-8x7b", "glm-4.6",
])
def test_los_modelos_conocidos_entran(modelo):
    assert validar(crudo(evento(modelo=modelo)), INICIO)["modelo"] == modelo


@pytest.mark.parametrize("modelo", ["claude-resume-el-contrato", "modelo-nuevo", "claude-" + "opus-" * 7 + "x", "proveedor/claude-opus-5-6"])
def test_un_modelo_desconocido_no_entra_salvo_que_se_declare(modelo):
    assert rechazo(evento(modelo=modelo)).campo == "modelo"


def test_atlas_modelos_suma_nombres_exactos():
    extra = leer_modelos(" barato, revisor-largo ,")
    assert extra == {"barato", "revisor-largo"}
    assert validar(crudo(evento(modelo="barato")), INICIO, extra)["modelo"] == "barato"
    assert rechazo(evento(modelo="barato-dos"), modelos=extra).campo == "modelo"
    with pytest.raises(ValueError, match="forma de id") as e:
        leer_modelos("barato," + CORREO)
    assert CORREO not in str(e.value)


def test_el_agente_puede_llevar_un_resumen_corto_de_su_sesion():
    assert validar(crudo(evento(agente="agente-x:0a1b2c3d")), INICIO)
    for malo in ("agente-x:0a1b2c3", "agente-x:0a1b2c3d4e", "agente-x:zzzzzzzz", "agente-x:0a1b2c3d:0a1b2c3d", ":0a1b2c3d"):
        assert rechazo(evento(agente=malo)).campo == "agente"


def test_un_despliegue_dice_repo_y_sha_y_solo_va_con_su_tipo():
    e = validar(crudo(evento(tipo="despliegue", despliegue="mi-app.web@1a2b3c4d5e6f", issue=12)), INICIO)
    assert (e["despliegue"], e["issue"]) == ("mi-app.web@1a2b3c4d5e6f", 12)
    for malo in ("app", "app@", "@1a2b3c4", "app@1a2b3c", "app@" + "a" * 40, "dueno/app@1a2b3c4", CORREO):
        assert rechazo(evento(tipo="despliegue", despliegue=malo)).campo == "despliegue"
    assert rechazo(evento(tipo="despliegue")).campo == "despliegue"
    assert rechazo(evento(despliegue="app@1a2b3c4")).campo == "despliegue"


@pytest.mark.parametrize("ts", [
    "2026-01-15T10:00:00Z", "2026-01-15 10:00:00.000Z", "2026-01-15T10:00:00.000", "2026-01-15T10:00:00.000+00:00", "2026-02-30T10:00:00.000Z",
    "2026-01-15T10:00:60.000Z", "2026-01-15T10:00:00.0000000Z", 1768471200,
])
def test_el_ts_es_utc_con_milesimas(ts):
    assert rechazo(evento(ts=ts)).campo == "ts"


def test_el_ts_no_puede_ser_del_futuro_ni_de_antes_de_la_retencion():
    def con(delta):
        return evento(ts=(INICIO + delta).strftime("%Y-%m-%dT%H:%M:%S.%fZ"))

    for bueno in (timedelta(minutes=5), -timedelta(days=30)):
        validar(crudo(con(bueno)), INICIO)
    for malo in (timedelta(minutes=5, seconds=1), -timedelta(days=30, seconds=1)):
        assert rechazo(con(malo)).motivo == "fecha fuera de rango"


@pytest.mark.parametrize("falta", ["ts", "origen", "tipo"])
def test_lo_obligatorio_no_puede_faltar(falta):
    r = rechazo(evento(**{falta: ...}))
    assert (r.motivo, r.campo) == ("falta el campo", falta)


@pytest.mark.parametrize("cuerpo", [b"", b"{", b"hola", b"\xff\xfe", b"[" * 2000, b"1" * 2000])
def test_lo_que_no_es_json_da_400(cuerpo):
    assert rechazo(cuerpo).estado == 400


@pytest.mark.parametrize("cuerpo", [b"[]", b'"x"', b"1", b"null"])
def test_lo_que_no_es_un_objeto_da_400(cuerpo):
    assert (rechazo(cuerpo).motivo, rechazo(cuerpo).estado) == ("no es un objeto JSON", 400)


def test_un_campo_repetido_no_esconde_otro_valor():
    cuerpo = crudo(evento()).replace(b'"origen": "agente-x"', b'"origen": "resume el contrato", "origen": "agente-x"')
    assert rechazo(cuerpo).motivo == "campo repetido"


def test_un_campo_es_como_mucho_igual_de_largo_que_su_tope():
    assert max(LARGO.values()) < 60
    largo = "-".join(["abcdefgh"] * 5)  # cinco partes correctas que suman 44
    assert rechazo(evento(destino=largo)).campo == "destino"
