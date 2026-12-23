"""Prueba de carga contra la imagen de verdad, con sockets y reloj reales. La corre `ci.yml` (job imagen).

    python tests/carga_imagen.py preparar CARPETA     escribe CARPETA/emisores, con 50 emisores
    python tests/carga_imagen.py cargar CARPETA       50 emisores y 8 clientes a la vez, uno que no lee
    python tests/carga_imagen.py llenar CARPETA       manda eventos hasta que el volumen se llena

`cargar` falla si se pierde o se repite un evento, si alguno tarda 2 segundos o mas en salir por /flujo
o si el servicio pasa de la memoria. Solo biblioteca estandar: corre en el runner, fuera del contenedor.
"""
from __future__ import annotations

import http.client
import json
import socket
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HOST, PUERTO = "127.0.0.1", 8790
EMISORES, EVENTOS, CLIENTES = 50, 100, 7
PAUSA = 0.1  # 10 eventos por segundo y emisor: 500 en total
TOPE_SEGUNDOS = 2.0


def token(i: int) -> str:
    return f"token-de-ejemplo-del-emisor-numero-{i:04d}"


def evento(i: int, k: int) -> dict:
    return {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "origen": f"agente-{i}", "destino": "servicio-y",
        "tipo": "modelo", "agente": f"agente-{i}:0a1b2c3d", "issue": i + 1, "resultado": "ok", "latencia_ms": k, "coste_estimado": 0.0001,
        "motor": "opencode", "modelo": "claude-opus-5-6", "tokens_entrada": 1000, "tokens_salida": 100, "regla_router": "regla-ejemplo",
    }


def mandar(c: http.client.HTTPConnection, i: int, e: dict) -> tuple[int, dict]:
    c.request("POST", "/evento", json.dumps(e), {"Authorization": f"Bearer {token(i)}"})
    r = c.getresponse()
    return r.status, json.loads(r.read())


def pedir(ruta: str) -> tuple[int, dict]:
    c = http.client.HTTPConnection(HOST, PUERTO, timeout=20)
    c.request("GET", ruta)
    r = c.getresponse()
    return r.status, json.loads(r.read())


def mirar(n: int, listo: threading.Barrier) -> dict[int, float]:
    """{id: momento en que llego} de los n primeros eventos. Falla si uno llega dos veces o fuera de orden."""
    c = http.client.HTTPConnection(HOST, PUERTO, timeout=30)
    c.request("GET", "/flujo")
    r = c.getresponse()
    assert r.status == 200, r.status
    assert r.readline() == b"retry: 3000\n"
    listo.wait()
    vistos: dict[int, float] = {}
    ultimo = 0
    while len(vistos) < n:
        linea = r.readline()
        if linea.startswith(b"id: "):
            ident = int(linea[4:])
            assert ident > ultimo, f"{ident} llega despues de {ultimo}"
            vistos[ident], ultimo = time.monotonic(), ident
    c.close()
    return vistos


def emitir(i: int, listo: threading.Barrier) -> dict[int, float]:
    """{id: momento en que se empezo a mandar}. Uno de cada diez se manda dos veces."""
    c = http.client.HTTPConnection(HOST, PUERTO, timeout=20)
    listo.wait()
    empieza, enviados = time.monotonic(), {}
    for k in range(EVENTOS):
        time.sleep(max(0.0, empieza + k * PAUSA - time.monotonic()))
        e, antes = evento(i, k), time.monotonic()
        codigo, r = mandar(c, i, e)
        assert codigo == 201, (codigo, r)
        enviados[r["id"]] = antes
        if k % 10 == 0:
            assert mandar(c, i, e) == (200, {"id": r["id"], "nuevo": False})
    return enviados


def cargar() -> None:
    total = EMISORES * EVENTOS
    lento = socket.create_connection((HOST, PUERTO))
    lento.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    lento.sendall(b"GET /flujo HTTP/1.1\r\nHost: atlas\r\n\r\n")  # y no lee nunca
    listo = threading.Barrier(EMISORES + CLIENTES, timeout=30)
    with ThreadPoolExecutor(EMISORES + CLIENTES) as hilos:
        miran = [hilos.submit(mirar, total, listo) for _ in range(CLIENTES)]
        mandan = [hilos.submit(emitir, i, listo) for i in range(EMISORES)]
        enviados: dict[int, float] = {}
        for f in mandan:
            enviados |= f.result()
        vistos = [f.result() for f in miran]
    assert len(enviados) == total, f"{total - len(enviados)} ids repetidos entre emisores"
    tardan = []
    for v in vistos:
        assert set(v) == set(enviados), f"faltan {len(set(enviados) - set(v))} y sobran {len(set(v) - set(enviados))}"
        tardan += [v[x] - enviados[x] for x in v]
    tardan.sort()
    codigo, e = pedir("/estado")
    assert codigo == 200 and e["ok"] and e["eventos"] == total, e
    assert e["coste_estimado"] == round(total * 0.0001, 6), e["coste_estimado"]
    assert Counter(x["guardados"] for x in e["emisores"]) == {EVENTOS: EMISORES}
    print(f"carga: {total} eventos de {EMISORES} emisores a la vez, {CLIENTES} clientes y uno que no lee; ninguno perdido ni repetido")
    print(f"de enviarlo a verlo: mediana {tardan[len(tardan) // 2] * 1000:.0f} ms, p99 {tardan[len(tardan) * 99 // 100] * 1000:.0f} ms, "
          f"maximo {tardan[-1] * 1000:.0f} ms")
    lento.close()
    assert tardan[-1] < TOPE_SEGUNDOS, "alguno ha tardado 2 segundos o mas"


def llenar() -> None:
    """Con el volumen lleno, guardar da 503 y lo demas sigue."""
    salud = pedir("/salud")
    c = http.client.HTTPConnection(HOST, PUERTO, timeout=20)
    for k in range(200_000):
        codigo, _ = mandar(c, k % EMISORES, evento(k % EMISORES, 0))
        if codigo == 503:
            break
        if codigo == 429:
            time.sleep(0.05)
    else:
        raise AssertionError("el volumen no se ha llenado")
    assert pedir("/salud") == salud
    codigo, e = pedir("/estado")
    assert (codigo, e["ok"]) == (200, False), (codigo, e.get("error"))
    print(f"disco lleno tras {e['eventos']} eventos: 503 al guardar, y /salud, /estado y la web responden igual")


def preparar(carpeta: str) -> None:
    Path(carpeta, "emisores").write_text("".join(f"emisor-{i} {token(i)} agente-{i}\n" for i in range(EMISORES)), encoding="utf-8")


if __name__ == "__main__":
    orden, carpeta = sys.argv[1], sys.argv[2]
    {"preparar": lambda: preparar(carpeta), "cargar": cargar, "llenar": llenar}[orden]()
