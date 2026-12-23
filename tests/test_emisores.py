import os

import pytest
from ayuda import ARCHIVO, OTRO_TOKEN, TOKEN, Reloj

from atlas.emisores import Emisores, ErrorEmisores, Ritmo, interpretar


@pytest.fixture
def archivo(tmp_path):
    ruta = tmp_path / "emisores"
    ruta.write_text(ARCHIVO, encoding="utf-8")
    return ruta


def test_cada_token_es_de_su_emisor(archivo):
    e = Emisores(archivo)
    uno, dos = e.identificar(f"Bearer {TOKEN}"), e.identificar(f"bearer {OTRO_TOKEN}")
    assert (uno.nombre, uno.origenes) == ("emisor-uno", {"agente-x", "servicio-y"})
    assert (dos.nombre, dos.origenes) == ("emisor-dos", {"tarea-z"})


@pytest.mark.parametrize("cabecera", [
    None, "", "Bearer", "Bearer ", TOKEN, f"Basic {TOKEN}", f"Bearer {TOKEN}x", f"Bearer {TOKEN[:-1]}", f"Bearer {TOKEN.upper()}", f"Bearer  {TOKEN}",
    f"Bearer {TOKEN} {OTRO_TOKEN}", "Bearer ñ€",
])
def test_lo_demas_no_es_de_nadie(archivo, cabecera):
    assert Emisores(archivo).identificar(cabecera) is None


def test_se_compara_con_todos_en_tiempo_constante(archivo, monkeypatch):
    from atlas import emisores
    vistos = []
    real = emisores.hmac.compare_digest
    monkeypatch.setattr(emisores.hmac, "compare_digest", lambda a, b: vistos.append((len(a), len(b))) or real(a, b))
    e = Emisores(archivo)
    for token in (TOKEN, OTRO_TOKEN, "x"):  # el primero, el ultimo y ninguno: siempre dos comparaciones iguales
        vistos.clear()
        e.identificar(f"Bearer {token}")
        assert vistos == [(32, 32), (32, 32)]


def test_el_token_no_se_queda_en_memoria(archivo):
    e = Emisores(archivo)
    e.identificar(f"Bearer {TOKEN}")
    assert TOKEN not in repr(e.lista()) + repr(vars(e))


@pytest.mark.parametrize("linea", [
    f"emisor-uno {TOKEN}",
    f"emisor-uno {TOKEN} agente-x servicio-y",
    "emisor-uno corto agente-x",
    f"emisor-uno {'x' * 129} agente-x",
    f"emisor-uno {TOKEN}! agente-x",
    f"Emisor {TOKEN} agente-x",
    f"emisor-uno {TOKEN} agente-x,",
    f"emisor-uno {TOKEN} *",
    f"emisor-uno {TOKEN} agente-x\nemisor-uno {OTRO_TOKEN} agente-x",
    f"emisor-uno {TOKEN} agente-x\nemisor-dos {TOKEN} agente-x",
])
def test_un_archivo_mal_escrito_cierra_a_todos_sin_ensenar_nada(tmp_path, linea):
    ruta = tmp_path / "emisores"
    ruta.write_text(f"emisor-tres {'z' * 40} agente-x\n{linea}\n", encoding="utf-8")
    e = Emisores(ruta)
    with pytest.raises(ErrorEmisores) as error:
        e.identificar("Bearer " + "z" * 40)
    assert e.lista() == []
    assert str(error.value).startswith(("linea 2: ", "linea 3: "))
    for palabra in linea.split():
        if len(palabra) > 12:
            assert palabra not in str(error.value)


def test_rotar_quitar_y_romper_se_notan_sin_reiniciar(archivo):
    e = Emisores(archivo)
    assert e.identificar(f"Bearer {TOKEN}")
    archivo.write_text(f"emisor-uno {'n' * 40} agente-x\n", encoding="utf-8")
    assert e.identificar(f"Bearer {TOKEN}") is None
    assert e.identificar("Bearer " + "n" * 40).nombre == "emisor-uno"
    archivo.unlink()
    with pytest.raises(ErrorEmisores, match="FileNotFoundError"):
        e.identificar("Bearer " + "n" * 40)
    archivo.write_bytes(b"\xff\xfe")
    with pytest.raises(ErrorEmisores, match="UnicodeDecodeError"):
        e.identificar("Bearer " + "n" * 40)
    archivo.write_text(ARCHIVO, encoding="utf-8")
    assert e.identificar(f"Bearer {TOKEN}")


def test_no_relee_el_archivo_si_no_cambia(archivo, monkeypatch):
    e = Emisores(archivo)
    e.lista()
    monkeypatch.setattr(type(archivo), "read_text", lambda *a, **k: pytest.fail("lo ha vuelto a leer"))
    os.utime(archivo, ns=(1, os.stat(archivo).st_mtime_ns))
    assert len(e.lista()) == 2


def test_vacio_no_deja_pasar_a_nadie():
    assert interpretar("\n# nada\n") == []


def test_las_lineas_acaban_en_un_salto_y_en_nada_mas():
    assert interpretar("# uno\u2028dos\x0btres\n") == []


def test_el_ritmo_es_de_cada_emisor_y_se_recupera_con_el_tiempo():
    reloj = Reloj()
    r = Ritmo(reloj.segundos, ritmo=2, rafaga=3)
    assert [r.deja("a") for _ in range(4)] == [True, True, True, False]
    assert r.deja("b")
    reloj.pasa(seconds=1)
    assert [r.deja("a") for _ in range(3)] == [True, True, False]
    reloj.pasa(hours=1)
    assert [r.deja("a") for _ in range(4)] == [True, True, True, False]
    reloj.pasa(hours=-1)  # un reloj que va hacia atras no regala ni quita
    assert not r.deja("a")
