import asyncio
import json
import logging

import pytest
from ayuda import ARCHIVO, MAPA, OTRO_TOKEN, TOKEN, Flujo, Reloj, correr, encendida, evento, mandar, montar, pedir
from starlette.testclient import TestClient

from atlas import servidor
from atlas.evento import MAX_BYTES
from atlas.recolector import LATIDO, SinRastroDeEventos
from atlas.servidor import crear_app


def n(i, **cambios):
    return evento(ts=f"2026-01-15T10:00:00.{i:06d}Z", **cambios)


def en_marcha(tmp_path, prueba, **opciones):
    async def todo():
        app, r = montar(tmp_path, **opciones)
        async with encendida(app):
            return await prueba(app, r)
    return correr(todo())


# ---------- apagado por defecto ----------


def test_sin_configurar_todo_responde_igual_que_antes(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<title>Atlas</title>", encoding="utf-8")
    datos = tmp_path / "datos"
    datos.mkdir()
    for k, v in {"ATLAS_REPO": "ejemplo/datos", "ATLAS_MANIFIESTO": "m.yaml", "ATLAS_WEB": str(tmp_path), "ATLAS_DATOS": str(datos),
                 "ATLAS_TOKEN_FILE": str(tmp_path / "no-hay")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ATLAS_EMISORES_FILE", raising=False)
    monkeypatch.setattr(servidor, "obtener_mapa", lambda *a: MAPA)
    monkeypatch.setattr(servidor, "leer_token", lambda r: "x")
    monkeypatch.setattr(servidor, "Recolector", lambda *a, **k: pytest.fail("ha creado un recolector"))
    filtros = list(logging.getLogger("uvicorn.access").filters)
    app = servidor.crear_desde_entorno()
    assert [r.path for r in app.routes] == ["/api/mapa", "/salud", ""]
    with TestClient(app) as c:
        assert c.get("/api/mapa").json() == {**MAPA, "error": None}  # ni un campo de mas
        assert c.get("/salud").json() == {"ok": True, "generado_en": MAPA["generado_en"], "error": None}
        assert c.post("/evento", json=evento(), headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 405
        assert c.get("/flujo").status_code == c.get("/estado").status_code == 404
    assert list(datos.iterdir()) == []
    assert logging.getLogger("uvicorn.access").filters == filtros


def test_con_su_archivo_se_enciende(monkeypatch, tmp_path):
    (tmp_path / "emisores").write_text(ARCHIVO, encoding="utf-8")
    for k, v in {"ATLAS_REPO": "ejemplo/datos", "ATLAS_MANIFIESTO": "m.yaml", "ATLAS_DATOS": str(tmp_path),
                 "ATLAS_EMISORES_FILE": str(tmp_path / "emisores"), "ATLAS_MODELOS": "mal escrito"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(servidor, "obtener_mapa", lambda *a: MAPA)
    monkeypatch.setattr(servidor, "leer_token", lambda r: "x")
    acceso = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(acceso, "filters", [])
    app = servidor.crear_desde_entorno()
    assert [r.methods for r in app.routes if r.path == "/flujo"] == [{"GET"}]  # con el HEAD que suma Starlette, un flujo sin fin
    with TestClient(app) as c:
        assert c.get("/api/mapa").json() == {**MAPA, "en_vivo": True, "error": None}
        assert c.post("/evento").status_code == 401
        assert c.get("/evento").status_code == 405
    assert (tmp_path / "eventos.db").exists()
    assert [type(f) for f in acceso.filters] == [SinRastroDeEventos]


# ---------- quien puede mandar ----------


def test_solo_entra_un_token_de_emisor_y_solo_para_sus_origenes(tmp_path):
    async def prueba(app, r):
        assert (await mandar(app, evento()))[0] == 201
        for malo in ("", "x", TOKEN[:-1], TOKEN + "x"):
            assert await mandar(app, evento(), malo) == (401, {"error": "sin permiso"})
        assert (await pedir(app, "POST", "/evento", {}, [json.dumps(evento()).encode()]))[0] == 401
        assert await mandar(app, evento(), OTRO_TOKEN) == (403, {"error": "origen de otro emisor", "campo": "origen"})
        assert (await mandar(app, evento(origen="tarea-z")))[0] == 403
        assert (await mandar(app, evento(origen="tarea-z"), OTRO_TOKEN))[0] == 201
        _, e = await pedir(app, "GET", "/estado")
        assert (e["eventos"], e["sin_permiso"]) == (2, 5)
        assert e["emisores"][0] == {"emisor": "emisor-uno", "guardados": 1, "repetidos": 0, "rechazados": 1, "frenados": 0, "sin_guardar": 0}

    en_marcha(tmp_path, prueba)


def test_sin_token_no_se_lee_ni_el_cuerpo(tmp_path):
    async def prueba(app, r):
        assert (await pedir(app, "POST", "/evento", {}, [None]))[0] == 401  # el cuerpo no llega nunca

    en_marcha(tmp_path, prueba)


def test_sin_archivo_de_emisores_no_entra_nadie_y_el_mapa_sigue(tmp_path):
    async def prueba(app, r):
        assert (await mandar(app, evento()))[0] == 503
        assert (await pedir(app, "GET", "/api/mapa"))[0] == 200
        assert (await pedir(app, "GET", "/estado"))[1]["error_emisores"] == "no se puede leer: FileNotFoundError"
        (tmp_path / "emisores").write_text(ARCHIVO, encoding="utf-8")
        assert (await mandar(app, evento()))[0] == 201

    en_marcha(tmp_path, prueba, archivo=None)


def test_ni_tokens_ni_contenido_en_respuestas_ni_en_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    secreto = "resume el contrato de la persona"

    async def prueba(app, r):
        cuerpos = []
        for e, token in [(evento(), TOKEN), (evento(), "malo-" + TOKEN), (evento(destino=secreto), TOKEN), (evento(**{secreto: 1}), TOKEN),
                         (secreto.encode(), TOKEN), (evento(origen="tarea-z"), TOKEN)]:
            cuerpos.append(await mandar(app, e, token))
        (tmp_path / "emisores").write_text(f"mal {TOKEN}\n", encoding="utf-8")
        cuerpos += [await mandar(app, evento()), await pedir(app, "GET", "/estado"), await pedir(app, "GET", "/api/mapa")]
        return repr(cuerpos)

    dicho = en_marcha(tmp_path, prueba) + caplog.text
    for x in (TOKEN, OTRO_TOKEN, secreto, "contrato"):
        assert x not in dicho


def test_el_registro_de_accesos_calla_las_rutas_del_recolector():
    f = SinRastroDeEventos()

    def pasa(ruta):
        return f.filter(logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d', ("x", "POST", ruta, "1.1", 200), None))

    assert not any(map(pasa, ("/evento", f"/evento?token={TOKEN}", "/flujo?desde=1", "/estado")))
    assert pasa("/api/mapa") and pasa("/salud")


# ---------- limites ----------


def test_un_cuerpo_grande_se_corta_aunque_no_diga_lo_que_mide(tmp_path):
    async def prueba(app, r):
        auto = {"Authorization": f"Bearer {TOKEN}"}
        justo = json.dumps(evento()).encode().ljust(MAX_BYTES)
        assert (await pedir(app, "POST", "/evento", auto, [justo]))[0] == 201
        assert (await pedir(app, "POST", "/evento", auto, [justo + b" "]))[0] == 413
        assert (await pedir(app, "POST", "/evento", auto, [b" " * 1500, b" " * 1500, None]))[0] == 413  # no espera al resto
        for largo in (str(MAX_BYTES + 1), "9" * 5000, "-1", "x"):
            assert (await pedir(app, "POST", "/evento", {**auto, "Content-Length": largo}, [None]))[0] == 413

    en_marcha(tmp_path, prueba)


def test_un_cuerpo_que_no_acaba_de_llegar_no_ocupa_sitio_para_siempre(tmp_path):
    async def prueba(app, r):
        assert (await pedir(app, "POST", "/evento", {"Authorization": f"Bearer {TOKEN}"}, [b"{", None]))[0] == 408

    en_marcha(tmp_path, prueba, espera_cuerpo=0)


def test_el_ritmo_frena_a_un_emisor_y_no_a_los_demas(tmp_path):
    reloj = Reloj()

    async def prueba(app, r):
        codigos = [(await mandar(app, n(i)))[0] for i in range(201)]
        assert codigos == [201] * 200 + [429]
        assert (await mandar(app, evento(origen="tarea-z"), OTRO_TOKEN))[0] == 201
        reloj.pasa(seconds=1)
        assert (await mandar(app, n(300)))[0] == 201
        assert (await pedir(app, "GET", "/estado"))[1]["emisores"][0]["frenados"] == 1

    en_marcha(tmp_path, prueba, reloj=reloj)


# ---------- flujo ----------


def test_de_extremo_a_extremo_sin_que_pase_el_tiempo(tmp_path):
    """El reloj esta parado y el latido no se repite: si el evento sale, no espera a ningun sondeo.
    Los segundos de verdad se miden en CI contra la imagen (tests/carga_imagen.py)."""
    async def prueba(app, r):
        async with Flujo(app) as f:
            codigo, respuesta = await mandar(app, n(1, destino="servicio-y", motor="opencode", modelo="claude-opus-5-6", coste_estimado=0.01))
            assert codigo == 201
            assert await f.esperar(1) == [{"id": respuesta["id"], **n(1, destino="servicio-y", coste_estimado=0.01, motor="opencode",
                                                                      modelo="claude-opus-5-6")}]

    en_marcha(tmp_path, prueba)


def test_lo_rechazado_y_lo_repetido_no_salen_por_el_flujo(tmp_path):
    async def prueba(app, r):
        async with Flujo(app) as f:
            await mandar(app, n(1))
            assert (await mandar(app, n(1)))[0] == 200
            assert (await mandar(app, n(2, prompt="hola")))[0] == 422
            assert (await mandar(app, n(3), OTRO_TOKEN))[0] == 403
            await mandar(app, n(4))
            assert [e["ts"][-3:] for e in await f.esperar(2)] == ["01Z", "04Z"]

    en_marcha(tmp_path, prueba)


def test_reconectar_sigue_justo_donde_estaba(tmp_path):
    async def prueba(app, r):
        for i in range(3):
            await mandar(app, n(i))
        async with Flujo(app, "/flujo?desde=0") as f:
            ids = [e["id"] for e in await f.esperar(3)]
        for i in range(3, 6):
            await mandar(app, n(i))  # nadie escucha
        # El navegador repite la URL del principio y suma la cabecera: manda la cabecera.
        async with Flujo(app, "/flujo?desde=0", {"Last-Event-ID": str(ids[1])}) as f:
            await mandar(app, n(6))
            assert [e["ts"][-3:] for e in await f.esperar(5)] == ["02Z", "03Z", "04Z", "05Z", "06Z"]

    en_marcha(tmp_path, prueba)


def test_sin_cursor_empieza_en_ahora_y_uno_del_futuro_tambien(tmp_path):
    async def prueba(app, r):
        await mandar(app, n(0))
        async with Flujo(app) as f, Flujo(app, "/flujo?desde=999999999999999") as g:
            await mandar(app, n(1))
            for x in (f, g):
                assert [e["ts"][-3:] for e in await x.esperar(1)] == ["01Z"]
        for malo in ("x", "-1", "1" * 16, "%D9%A3"):
            assert (await pedir(app, "GET", f"/flujo?desde={malo}"))[0] == 400

    en_marcha(tmp_path, prueba)


def test_mas_eventos_que_una_pagina_salen_todos_y_en_orden(tmp_path):
    async def prueba(app, r):
        ids = [(await r.almacen.guardar("uno", n(i)))[0] for i in range(450)]
        async with Flujo(app, "/flujo?desde=0") as f:
            assert [e["id"] for e in await f.esperar(450)] == ids

    en_marcha(tmp_path, prueba)


def test_hay_un_tope_de_clientes_y_el_sitio_se_recupera(tmp_path):
    async def prueba(app, r):
        async with Flujo(app), Flujo(app):
            assert (await pedir(app, "GET", "/estado"))[1]["clientes"] == 2
            assert (await pedir(app, "GET", "/flujo"))[0] == 503
        async with Flujo(app) as f:
            assert f.codigo == 200
        assert r._clientes == set()

    en_marcha(tmp_path, prueba, max_clientes=2)


def test_un_cliente_lento_no_frena_ni_acumula_y_se_le_corta(tmp_path):
    async def prueba(app, r):
        async with Flujo(app, atascado=True) as lento, Flujo(app) as bueno:
            await r.tic()
            atascado = next(c for c in r._clientes if c.enviando)
            for i in range(150):
                await mandar(app, n(i))
            assert len(await bueno.esperar(150)) == 150
            assert lento.eventos == [] and not lento.fin
            # Lo unico que se guarda de el es por donde va: nada que crezca con lo que no ha leido.
            assert {type(v) for v in vars(atascado).values()} <= {int, bool, asyncio.Event, asyncio.Task}
            await r.tic()
            await r.tic()
            await lento.hasta(lambda: lento.fin)
            assert atascado not in r._clientes and len(r._clientes) == 1
            await mandar(app, n(500))
            assert len(await bueno.esperar(151)) == 151

    en_marcha(tmp_path, prueba)


def test_el_latido_llega_a_quien_no_recibe_nada_y_no_corta_a_quien_lee(tmp_path):
    async def prueba(app, r):
        async with Flujo(app) as f:
            for i in range(1, 6):
                await r.tic()
                await f.hasta(lambda i=i: sum(m.get("event") == "latido" for m in f.mensajes) >= i)
            assert not f.fin and f.eventos == []

    en_marcha(tmp_path, prueba)
    assert LATIDO <= 20  # la web da el flujo por perdido a los 45 segundos sin nada


def test_un_cliente_sin_actividad_no_vuelve_a_leer_la_base_hasta_el_siguiente_aviso(tmp_path):
    async def prueba(app, r):
        lecturas = []

        async def desde(cursor, cuantos):
            lecturas.append(cursor)
            await asyncio.sleep(0)  # cede el turno: si alguien leyera sin parar, se veria en la cuenta y no como un cuelgue
            return []

        async def vueltas():
            for _ in range(100):
                await asyncio.sleep(0)

        r.almacen.desde = desde
        async with Flujo(app) as f:
            await vueltas()
            assert len(lecturas) == 1
            await r.tic()  # un latido avisa una vez, y solo una
            await vueltas()
            assert len(lecturas) == 2
            assert (await mandar(app, evento()))[0] == 201
            await vueltas()
            assert len(lecturas) == 3
            assert not f.fin

    en_marcha(tmp_path, prueba)


def test_un_apagado_corta_los_flujos(tmp_path):
    async def todo():
        app, r = montar(tmp_path)
        async with encendida(app):
            f = await Flujo(app).__aenter__()
        await f.hasta(lambda: f.fin)
    correr(todo())


# ---------- el mapa no depende de esto ----------


def test_sin_base_el_mapa_sigue_y_se_recupera_solo(tmp_path):
    from atlas.almacen import Almacen
    reloj, carpeta = Reloj(), tmp_path / "volumen"

    async def prueba(app, r):
        assert (await mandar(app, evento())) == (503, {"error": "no se ha podido guardar"})
        assert (await pedir(app, "GET", "/flujo"))[0] == 503
        codigo, e = await pedir(app, "GET", "/estado")
        assert (codigo, e["ok"], e["error"]) == (503, False, "sin almacen de eventos: OperationalError")
        assert "coste_estimado" not in e  # lo que no se sabe no sale como cero
        assert (await pedir(app, "GET", "/api/mapa"))[0] == (await pedir(app, "GET", "/salud"))[0] == 200
        carpeta.mkdir()
        for _ in range(5):
            await r.tic()
        assert (await mandar(app, evento()))[0] == 201

    en_marcha(tmp_path, prueba, reloj=reloj, almacen=Almacen(carpeta / "eventos.db", reloj))


def test_con_el_disco_lleno_el_mapa_sigue_y_el_estado_lo_dice(tmp_path):
    async def prueba(app, r):
        await mandar(app, n(0, coste_estimado=0.5))
        await r.almacen._en("escribe", lambda con: con.execute("PRAGMA max_page_count=1").fetchone())
        codigos = [(await mandar(app, n(i)))[0] for i in range(1, 190)]
        assert codigos[-1] == 503 and set(codigos) == {201, 503}
        codigo, e = await pedir(app, "GET", "/estado")
        assert (codigo, e["ok"], e["error"], e["coste_estimado"]) == (200, False, "no se pueden guardar eventos nuevos", 0.5)
        assert (await pedir(app, "GET", "/api/mapa"))[0] == 200

    en_marcha(tmp_path, prueba)


def test_un_fallo_suelto_no_para_el_latido(tmp_path):
    vueltas = []

    async def dormir(_):
        vueltas.append(1)
        if len(vueltas) >= 3:
            await asyncio.Event().wait()

    async def todo():
        app, r = montar(tmp_path)
        r._dormir = dormir

        async def tic():
            raise RuntimeError("fallo suelto")
        r.tic = tic
        async with encendida(app):
            while len(vueltas) < 3:
                await asyncio.sleep(0)
    correr(todo())


# ---------- estado ----------


def test_el_estado_dice_que_piezas_faltan_por_declarar(tmp_path):
    async def prueba(app, r):
        assert (await mandar(app, evento(destino="pieza-nueva")))[0] == 201  # no se pierde ni rompe nada
        e = (await pedir(app, "GET", "/estado"))[1]
        assert {p["id"]: p["declarada"] for p in e["piezas"]} == {"agente-x": True, "pieza-nueva": False}

    en_marcha(tmp_path, prueba)


def test_sin_mapa_no_se_sabe_si_una_pieza_esta_declarada(tmp_path):
    def falla():
        raise RuntimeError("sin red")

    async def prueba(app, r):
        await mandar(app, evento())
        assert (await pedir(app, "GET", "/estado"))[1]["piezas"][0]["declarada"] is None

    en_marcha(tmp_path, prueba, obtener=falla)


def test_las_horas_del_estado_tienen_limites(tmp_path):
    async def prueba(app, r):
        assert (await pedir(app, "GET", "/estado?horas=720"))[1]["horas"] == 720
        for malo in ("0", "721", "x", "-1", "1e3", "%D9%A3"):
            assert (await pedir(app, "GET", f"/estado?horas={malo}"))[0] == 400

    en_marcha(tmp_path, prueba)


def test_el_estado_distingue_un_emisor_callado_de_uno_a_cero(tmp_path):
    async def prueba(app, r):
        await mandar(app, evento())
        uno, dos = (await pedir(app, "GET", "/estado"))[1]["emisores"]
        assert uno["guardados"] == 1 and uno["frenados"] == 0
        assert dos == {"emisor": "emisor-dos", "guardados": None, "repetidos": None, "rechazados": None, "frenados": None, "sin_guardar": None}

    en_marcha(tmp_path, prueba)


def test_crear_app_sin_recolector_no_cambia_la_firma():
    assert [r.path for r in crear_app(lambda: MAPA).routes] == ["/api/mapa", "/salud"]
