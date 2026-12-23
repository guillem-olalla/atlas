import asyncio
import os
import sqlite3

import pytest
from ayuda import INICIO, Reloj, correr, evento

from atlas import almacen as modulo
from atlas.almacen import Almacen, SinAlmacen, huella


def ev(i=0, **cambios):
    """Un evento ya validado, distinto para cada i."""
    return evento(ts=f"2026-01-15T10:00:00.{i:06d}Z", **cambios)


def con_almacen(tmp_path, prueba, reloj=None, **opciones):
    async def todo():
        a = Almacen(tmp_path / "eventos.db", reloj or Reloj(), **opciones)
        await a.abrir()
        try:
            return await prueba(a)
        finally:
            await a.cerrar()
    return correr(todo())


def test_guarda_y_devuelve_lo_mismo_en_orden(tmp_path):
    completo = ev(1, destino="servicio-y", agente="agente-x:0a1b2c3d", issue=1, pr=2, resultado="ok", latencia_ms=3, coste_estimado=0.000123,
                  motor="opencode", modelo="claude-opus-5-6", tokens_entrada=4, tokens_salida=0, regla_router="r1")

    async def prueba(a):
        ids = [(await a.guardar("uno", e))[0] for e in (ev(0), completo, ev(2))]
        assert ids == sorted(set(ids))
        assert await a.desde(0, 10) == [{"id": ids[0], **ev(0)}, {"id": ids[1], **completo}, {"id": ids[2], **ev(2)}]
        assert [e["id"] for e in await a.desde(ids[0], 1)] == [ids[1]]
        assert await a.ultimo_id() == ids[2]

    con_almacen(tmp_path, prueba)


def test_repetir_un_envio_da_el_mismo_id_y_no_lo_guarda_otra_vez(tmp_path):
    async def prueba(a):
        ident, nuevo = await a.guardar("uno", ev())
        assert nuevo
        assert await a.guardar("uno", ev()) == (ident, False)
        # Otro emisor, otro valor o una millonesima despues ya son otro evento.
        for emisor, e in (("dos", ev()), ("uno", ev(resultado="ok")), ("uno", ev(1))):
            assert (await a.guardar(emisor, e))[1]
        assert len(await a.desde(0, 10)) == 4

    con_almacen(tmp_path, prueba)


def test_la_huella_no_depende_del_orden_de_los_campos():
    e = ev(destino="servicio-y")
    assert huella("uno", e) == huella("uno", dict(reversed(e.items())))


def test_sigue_ahi_al_reabrir(tmp_path):
    ident = con_almacen(tmp_path, lambda a: a.guardar("uno", ev()))[0]

    async def otra_vez(a):
        assert await a.guardar("uno", ev()) == (ident, False)

    con_almacen(tmp_path, otra_vez)


def test_purga_a_los_30_dias(tmp_path):
    reloj = Reloj()

    async def prueba(a):
        await a.guardar("uno", ev(0))
        ident, _ = await a.guardar("uno", ev(1))
        reloj.pasa(days=30)
        assert await a.purgar() == 0
        reloj.pasa(microseconds=1)
        assert await a.purgar() == 1
        assert [e["id"] for e in await a.desde(0, 10)] == [ident]
        reloj.pasa(days=1)
        await a.purgar()
        assert await a.desde(0, 10) == []
        assert await a.ultimo_id() == ident  # los ids no vuelven atras aunque se vacie

    con_almacen(tmp_path, prueba, reloj)


def test_purga_lo_mas_viejo_si_pasa_del_tope_de_filas(tmp_path):
    async def prueba(a):
        ids = [(await a.guardar("uno", ev(i)))[0] for i in range(5)]
        assert await a.purgar() == 2
        assert [e["id"] for e in await a.desde(0, 10)] == ids[2:]

    con_almacen(tmp_path, prueba, max_eventos=3)


def test_una_base_danada_se_aparta_y_se_empieza_otra_con_ids_mayores(tmp_path):
    reloj = Reloj()
    viejo = con_almacen(tmp_path, lambda a: a.guardar("uno", ev()), reloj)[0]
    (tmp_path / "eventos.db").write_bytes(b"esto no es una base de datos" * 500)
    reloj.pasa(minutes=1)

    async def prueba(a):
        assert a.error is None
        nuevo, _ = await a.guardar("uno", ev())
        assert nuevo > viejo
        assert len(await a.desde(viejo, 10)) == 1  # quien vuelve con su cursor de antes no se salta nada

    con_almacen(tmp_path, prueba, reloj)
    assert (tmp_path / "eventos.db.apartada").read_bytes().startswith(b"esto no es")


def test_la_segunda_base_danada_no_pisa_la_apartada(tmp_path):
    (tmp_path / "eventos.db").write_bytes(b"segunda" * 500)
    (tmp_path / "eventos.db.apartada").write_bytes(b"primera")

    async def prueba(a):
        assert a.error == "base danada, y ya hay otra apartada"
        with pytest.raises(SinAlmacen):
            await a.guardar("uno", ev())

    con_almacen(tmp_path, prueba)
    assert (tmp_path / "eventos.db.apartada").read_bytes() == b"primera"
    assert (tmp_path / "eventos.db").read_bytes().startswith(b"segunda")


def test_la_apartada_tambien_se_borra_a_los_30_dias(tmp_path):
    apartada = tmp_path / "eventos.db.apartada"
    apartada.write_bytes(b"x")
    os.utime(apartada, (INICIO.timestamp(),) * 2)
    reloj = Reloj()

    async def prueba(a):
        reloj.pasa(days=30)
        await a.purgar()
        assert apartada.exists()
        reloj.pasa(seconds=1)
        await a.purgar()
        assert not apartada.exists()

    con_almacen(tmp_path, prueba, reloj)


def test_una_base_que_se_dana_en_marcha_se_recupera_al_reabrir(tmp_path):
    async def prueba(a):
        for i in range(200):
            await a.guardar("uno", ev(i))
        await a.purgar()
        # Se pisa el archivo entero salvo la cabecera, y se vacia la cache para que lo lea del disco.
        await a._en("escribe", lambda con: con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall())
        ruta = tmp_path / "eventos.db"
        ruta.write_bytes(ruta.read_bytes()[:4096] + b"\x55" * (ruta.stat().st_size - 4096))
        await a._en("escribe", lambda con: con.execute("PRAGMA shrink_memory").fetchall())
        with pytest.raises(SinAlmacen):
            await a.guardar("uno", ev(999))
        assert a.error == "base danada"
        await a.abrir()
        assert a.error is None
        assert (await a.guardar("uno", ev(999)))[1]

    con_almacen(tmp_path, prueba)


def test_sin_sitio_en_el_disco_falla_el_guardado_y_se_sigue_leyendo(tmp_path):
    async def prueba(a):
        ident, _ = await a.guardar("uno", ev(0))
        # SQLite da el mismo error (SQLITE_FULL) al llegar a este tope que con el disco lleno.
        tope = await a._en("escribe", lambda con: con.execute("PRAGMA max_page_count=1").fetchone()[0])
        with pytest.raises(SinAlmacen):
            for i in range(1, 2000):
                await a.guardar("uno", ev(i))
        assert a.error is None and not a.guarda
        assert (await a.desde(0, 1))[0]["id"] == ident
        await a._en("escribe", lambda con: con.execute(f"PRAGMA max_page_count={tope + 1000}").fetchone())
        assert (await a.guardar("uno", ev(5000)))[1]
        assert a.guarda

    con_almacen(tmp_path, prueba)


def test_una_carpeta_que_no_existe_no_lanza(tmp_path):
    async def prueba():
        a = Almacen(tmp_path / "no" / "existe.db", Reloj())
        await a.abrir()
        assert a.error == "OperationalError"
        with pytest.raises(SinAlmacen):
            await a.ultimo_id()
        await a.cerrar()

    correr(prueba())


def test_un_resumen_a_medias_no_frena_ni_la_escritura_ni_el_flujo(tmp_path):
    import threading
    dentro, seguir = threading.Event(), threading.Event()

    def lento(con):
        con.execute("BEGIN")
        con.execute("SELECT count(*) FROM eventos").fetchone()
        dentro.set()
        assert seguir.wait(20)
        con.execute("COMMIT")

    async def prueba(a):
        resumen = asyncio.create_task(a._en("resume", lento))
        await asyncio.to_thread(dentro.wait, 20)
        assert (await a.guardar("uno", ev()))[1]
        assert len(await a.desde(0, 10)) == 1
        assert not resumen.done()
        seguir.set()
        await resumen

    con_almacen(tmp_path, prueba)


def test_el_resumen_suma_y_lo_que_no_se_sabe_es_none(tmp_path):
    m = {"tipo": "modelo", "motor": "opencode"}

    async def prueba(a):
        vacio = await a.resumen(24, 50)
        assert (vacio["eventos"], vacio["coste_estimado"], vacio["fallos"], vacio["primero"], vacio["por_modelo"]) == (0, None, None, None, [])
        for i in range(3):  # 0.1 tres veces da 0.3 exacto: se suma en millonesimas enteras
            await a.guardar("uno", ev(i, **m, modelo="claude-opus-5-6", coste_estimado=0.1, tokens_entrada=10, regla_router="r1"))
        await a.guardar("uno", ev(3, **m, modelo="claude-opus-5-6", resultado="error"))
        await a.guardar("uno", ev(4, **m, modelo="gpt-5.1", tokens_salida=0, destino="pieza-nueva"))
        await a.guardar("uno", ev(5))
        r = await a.resumen(24, 2)
        assert (r["eventos"], r["coste_estimado"], r["sin_coste"], r["fallos"]) == (6, 0.3, 2, 1)
        assert r["por_modelo"] == [
            {"modelo": "claude-opus-5-6", "motor": "opencode", "eventos": 4, "tokens_entrada": 30, "tokens_salida": None, "coste_estimado": 0.3,
             "sin_coste": 1},
            {"modelo": "gpt-5.1", "motor": "opencode", "eventos": 1, "tokens_entrada": None, "tokens_salida": 0, "coste_estimado": None,
             "sin_coste": 1},
        ]
        assert r["por_regla"] == [{"regla_router": "r1", "modelo": "claude-opus-5-6", "eventos": 3, "ultimo": "2026-01-15T10:00:00.000002Z"}]
        assert {p["id"]: p["eventos"] for p in r["piezas"]} == {"agente-x": 6, "pieza-nueva": 1}
        assert [e["ts"][-4:] for e in r["recientes"]] == ["005Z", "004Z"]
        assert r["ultimo_id"] == r["recientes"][0]["id"]

    con_almacen(tmp_path, prueba)


def test_el_resumen_solo_mira_las_horas_pedidas(tmp_path):
    reloj = Reloj()

    async def prueba(a):
        await a.guardar("uno", ev(coste_estimado=1.0))
        reloj.pasa(hours=2)
        assert (await a.resumen(1, 50))["eventos"] == 0
        assert (await a.resumen(1, 50))["coste_estimado"] is None
        assert (await a.resumen(2, 50))["coste_estimado"] == 1.0

    con_almacen(tmp_path, prueba, reloj)


def test_el_resumen_agrupa_por_trozos_y_no_crece_sin_tope(tmp_path, monkeypatch):
    """Agrupar un millon de filas de una vez dejaba el contenedor sin memoria: ver la cabecera de almacen.py."""
    monkeypatch.setattr(modulo, "TROZO", 4)
    ordenes = []

    async def prueba(a):
        for i in range(10):
            await a.guardar("uno", ev(i, destino=f"pieza-{i % 5}", coste_estimado=0.1, modelo="gpt-5.1"))
        await a._en("resume", lambda con: con.set_trace_callback(ordenes.append))
        r = await a.resumen(24, 50)
        assert (r["eventos"], r["coste_estimado"], r["recortado"]) == (10, 1.0, False)
        assert {p["id"]: p["eventos"] for p in r["piezas"]} == {"agente-x": 10, **{f"pieza-{i}": 2 for i in range(5)}}
        grupos = [o for o in ordenes if "GROUP BY" in o]
        assert len(grupos) == 3  # 10 filas de 4 en 4
        for orden in grupos:
            plan = await a._en("resume", lambda con, o=orden: [f[3] for f in con.execute(f"EXPLAIN QUERY PLAN {o}")])
            assert plan[0] == "SEARCH eventos USING INTEGER PRIMARY KEY (rowid>? AND rowid<?)"
        for orden in set(ordenes) - set(grupos):
            if orden.startswith("SELECT"):
                plan = await a._en("resume", lambda con, o=orden: [f[3] for f in con.execute(f"EXPLAIN QUERY PLAN {o}")])
                assert not any("TEMP B-TREE" in x for x in plan), (orden, plan)
        monkeypatch.setattr(modulo, "MAX_GRUPOS", 3)
        r = await a.resumen(24, 50)
        assert (len(r["piezas"]), r["recortado"], r["eventos"]) == (3, True, 10)

    con_almacen(tmp_path, prueba)


def test_ninguna_columna_guarda_mas_que_la_lista_blanca(tmp_path):
    con_almacen(tmp_path, lambda a: a.guardar("uno", ev()))
    con = sqlite3.connect(tmp_path / "eventos.db")
    columnas = {f[1] for f in con.execute("PRAGMA table_info(eventos)")}
    con.close()
    assert columnas == {"id", "huella", *modulo.CAMPOS}
