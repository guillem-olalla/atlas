"""50 emisores a la vez, con una barrera: ningun evento perdido ni repetido.

Cada hilo espera en la barrera a que esten los 50, asi que empiezan juntos de verdad. Un fallo dentro
de un hilo se recoge con `result()` y hace fallar el test: lo comprueba el primer test.
"""
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from ayuda import Flujo, evento, montar
from starlette.testclient import TestClient

EMISORES = 50
EVENTOS = 20


def a_la_vez(cuantos, f):
    barrera = threading.Barrier(cuantos, timeout=20)

    def hilo(i):
        barrera.wait()
        return f(i)

    with ThreadPoolExecutor(cuantos) as hilos:
        futuros = [hilos.submit(hilo, i) for i in range(cuantos)]
    return [x.result() for x in futuros]


def test_un_fallo_dentro_de_un_hilo_hace_fallar_el_test():
    def f(i):
        assert i != 37, "fallo en el hilo 37"
        return i

    with pytest.raises(AssertionError, match="hilo 37"):
        a_la_vez(EMISORES, f)


def test_la_barrera_junta_a_todos():
    dentro, maximo, cerrojo = 0, 0, threading.Lock()
    todos = threading.Barrier(EMISORES, timeout=20)

    def f(_):
        nonlocal dentro, maximo
        with cerrojo:
            dentro += 1
            maximo = max(maximo, dentro)
        todos.wait()  # nadie sale hasta que los 50 han entrado

    a_la_vez(EMISORES, f)
    assert maximo == EMISORES


def test_50_emisores_a_la_vez_sin_perder_ni_repetir(tmp_path):
    tokens = [f"token-de-ejemplo-del-emisor-numero-{i:04d}" for i in range(EMISORES)]
    archivo = "".join(f"emisor-{i} {t} agente-{i}\n" for i, t in enumerate(tokens))
    app, _ = montar(tmp_path, archivo=archivo)

    def emisor(i, c):
        ids = []
        for k in range(EVENTOS):
            e = evento(ts=f"2026-01-15T10:00:00.{k:06d}Z", origen=f"agente-{i}", tipo="reclamacion", issue=i + 1)
            cabeceras = {"Authorization": f"Bearer {tokens[i]}"}
            primero, repetido = c.post("/evento", json=e, headers=cabeceras), c.post("/evento", json=e, headers=cabeceras)
            assert (primero.status_code, repetido.status_code) == (201, 200)
            assert primero.json()["id"] == repetido.json()["id"]
            ids.append(primero.json()["id"])
        assert ids == sorted(ids)
        return ids

    async def mirar(listo):
        async with Flujo(app, "/flujo?desde=0") as f:
            listo.set()
            return await f.esperar(EMISORES * EVENTOS)

    with TestClient(app) as c:
        listos = [threading.Event() for _ in range(3)]
        flujos = [c.portal.start_task_soon(mirar, x) for x in listos]
        assert all(x.wait(20) for x in listos)  # los tres miran antes de que empiece nada
        ids = a_la_vez(EMISORES, lambda i: emisor(i, c))
        vistos = [f.result(20) for f in flujos]
        estado = c.get("/estado").json()

    enviados = sorted(x for lista in ids for x in lista)
    assert len(set(enviados)) == EMISORES * EVENTOS
    for v in vistos:
        assert [e["id"] for e in v] == enviados  # todos, una vez y en orden
        assert Counter(e["origen"] for e in v) == {f"agente-{i}": EVENTOS for i in range(EMISORES)}
    assert estado["eventos"] == EMISORES * EVENTOS
    assert all((x["guardados"], x["repetidos"]) == (EVENTOS, EVENTOS) for x in estado["emisores"])


def test_50_envios_iguales_a_la_vez_guardan_uno(tmp_path):
    app, _ = montar(tmp_path)
    from ayuda import TOKEN
    with TestClient(app) as c:
        r = a_la_vez(EMISORES, lambda _: c.post("/evento", json=evento(), headers={"Authorization": f"Bearer {TOKEN}"}))
        assert sorted(x.status_code for x in r) == [200] * (EMISORES - 1) + [201]
        assert len({x.json()["id"] for x in r}) == 1
        assert c.get("/estado").json()["eventos"] == 1
