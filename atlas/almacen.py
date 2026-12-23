"""Los eventos en SQLite, con 30 dias de retencion.

- Tres hilos, cada uno con su conexion: uno escribe, otro lee para el flujo y otro calcula el resumen.
  Con WAL, un resumen lento no frena ni la escritura ni el flujo.
- El resumen agrupa por trozos de TROZO filas y los suma aqui: SQLite ordena en memoria todo lo que agrupa,
  y con un millon de eventos de una vez pasaba de los 128 MB y tumbaba el servicio entero, con su mapa.
- Un evento repetido no se guarda dos veces: su huella es el SHA-256 del emisor y del evento ya
  validado, y es unica en la tabla. No hace falta ningun campo de mas en la lista blanca. Lo que pide a
  cambio es que `ts` lleve milesimas: dos eventos iguales hasta en eso son el mismo.
- Los ids solo crecen, tambien entre una base y la siguiente: una nueva empieza en los milisegundos de
  su fecha. Asi un cliente que vuelve con el id de la base anterior no se salta nada.
- Si la base esta danada se aparta con otro nombre, sin borrarla, y se empieza otra. Si ya hay una
  apartada no se toca nada mas: el almacen queda fuera de servicio y /estado lo dice. La apartada se
  borra a los 30 dias, como cualquier evento.
- Disco lleno, permisos o base danada son SinAlmacen, que quien llama convierte en un 503: el mapa no
  depende de este modulo.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from .evento import CAMPOS, RETENCION, texto_ts

log = logging.getLogger("atlas")

MAX_EVENTOS = 1_000_000  # unos 300 MB: el tope del disco si un emisor se desboca
APARTADA = ".apartada"
MAX_GRUPOS = 500  # modelos, reglas o piezas distintas en un resumen; de mas, `recortado` es true
TROZO = 20_000  # filas que SQLite agrupa de una vez
MICRO = 1_000_000  # el coste se guarda en millonesimas enteras, para que la suma sea exacta
_COLUMNAS = ", ".join(CAMPOS)
_ESQUEMA = f"""
CREATE TABLE eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    huella BLOB NOT NULL UNIQUE,
    ts TEXT NOT NULL, origen TEXT NOT NULL, destino TEXT, tipo TEXT NOT NULL, agente TEXT, issue INTEGER, pr INTEGER,
    resultado TEXT, latencia_ms INTEGER, coste_estimado INTEGER, despliegue TEXT, motor TEXT, modelo TEXT,
    tokens_entrada INTEGER, tokens_salida INTEGER, regla_router TEXT
);
CREATE INDEX eventos_ts ON eventos (ts);
"""


# Tiene que ir por el trozo de ids y no por el indice de `ts`: es lo que pone tope a la memoria. Lo mira un test.
_SUMA = """
SELECT origen, destino, modelo, motor, regla_router, count(*) n, max(ts) ultimo,
    sum(resultado IN ('error', 'rechazado')) fallos, sum(coste_estimado) coste,
    sum(modelo IS NOT NULL AND coste_estimado IS NULL) sin_coste, sum(tokens_entrada) entrada, sum(tokens_salida) salida
FROM eventos WHERE id BETWEEN ? AND ? AND ts >= ? GROUP BY origen, destino, modelo, motor, regla_router
"""


class SinAlmacen(Exception):
    pass


def huella(emisor: str, evento: dict) -> bytes:
    return hashlib.sha256(json.dumps([emisor, evento], sort_keys=True, separators=(",", ":")).encode()).digest()


def _danada(e: sqlite3.Error) -> bool:
    return (getattr(e, "sqlite_errorcode", 0) & 0xFF) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _a_evento(fila: sqlite3.Row) -> dict:
    e = {c: fila[c] for c in CAMPOS if fila[c] is not None}
    if "coste_estimado" in e:
        e["coste_estimado"] = e["coste_estimado"] / MICRO
    return {"id": fila["id"], **e}


def _coste(micros: int | None) -> float | None:
    return None if micros is None else micros / MICRO


class _Suma:
    """Lo que se sabe de un grupo de eventos. Lo que ninguno dice se queda en None: no es un cero."""

    __slots__ = ("eventos", "fallos", "coste", "sin_coste", "entrada", "salida", "ultimo")

    def __init__(self):
        self.eventos = self.sin_coste = 0
        self.fallos = self.coste = self.entrada = self.salida = self.ultimo = None

    def suma(self, f: sqlite3.Row) -> None:
        self.eventos += f["n"]
        self.sin_coste += f["sin_coste"]
        self.ultimo = max(self.ultimo or "", f["ultimo"])
        for campo in ("fallos", "coste", "entrada", "salida"):
            if f[campo] is not None:
                setattr(self, campo, (getattr(self, campo) or 0) + f[campo])


class Almacen:
    def __init__(self, archivo: str | Path, reloj: Callable[[], datetime], max_eventos: int = MAX_EVENTOS):
        self._archivo = Path(archivo)
        self._reloj = reloj
        self._max = max_eventos
        self._hilos = {n: ThreadPoolExecutor(1, thread_name_prefix=f"atlas-{n}") for n in ("escribe", "lee", "resume")}
        self._con: dict[str, sqlite3.Connection] = {}
        self.error: str | None = "sin abrir"
        self._intentado = asyncio.Event()  # hasta el primer intento de abrir se espera; despues se responde
        self.guarda = True  # False desde que falla un guardado hasta que sale otro bien

    async def _en(self, hilo: str, f: Callable, *args):
        """Corre f(conexion, *args) en su hilo. Cualquier fallo de SQLite sale como SinAlmacen."""

        def trabajo():
            con = self._con.get(hilo)
            if con is None:
                raise SinAlmacen(self.error or "cerrado")
            try:
                return f(con, *args)
            except sqlite3.Error as e:
                with contextlib.suppress(sqlite3.Error):
                    con.rollback()
                if _danada(e):
                    self._fallo("base danada")
                raise SinAlmacen(type(e).__name__) from e

        await self._intentado.wait()
        return await asyncio.get_running_loop().run_in_executor(self._hilos[hilo], trabajo)

    def _fallo(self, motivo: str) -> None:
        if self.error != motivo:
            log.warning("almacen de eventos fuera de servicio: %s", motivo)
        self.error = motivo

    # ---------- abrir, apartar y cerrar ----------

    def _conectar(self, solo_lectura: bool = False) -> sqlite3.Connection:
        con = sqlite3.connect(self._archivo, timeout=5, isolation_level=None, check_same_thread=False)
        con.row_factory = sqlite3.Row
        for orden in ("temp_store=MEMORY", "cache_size=-2000", "synchronous=NORMAL"):
            con.execute(f"PRAGMA {orden}")
        if solo_lectura:
            con.execute("PRAGMA query_only=ON")
        return con

    def _preparar(self) -> sqlite3.Connection:
        con = self._conectar()
        try:
            con.execute("PRAGMA journal_mode=WAL")
            sano = con.execute("PRAGMA quick_check(1)").fetchone()[0]
            if sano != "ok":
                raise SinAlmacen("base danada")
            if con.execute("PRAGMA user_version").fetchone()[0] == 0:
                primero = int(self._reloj().timestamp() * 1000)
                con.executescript(
                    f"BEGIN; {_ESQUEMA} INSERT INTO sqlite_sequence VALUES ('eventos', {primero}); PRAGMA user_version=1; COMMIT;"
                )
            return con
        except BaseException:
            con.close()
            raise

    def _apartar(self) -> None:
        destino = Path(f"{self._archivo}{APARTADA}")
        if destino.exists():
            raise SinAlmacen("base danada, y ya hay otra apartada")
        for sufijo in ("-wal", "-shm"):
            resto = Path(f"{self._archivo}{sufijo}")
            if resto.exists():
                resto.rename(f"{destino}{sufijo}")
        self._archivo.rename(destino)
        log.warning("base de eventos danada: apartada como %s; se empieza otra", destino.name)

    def _abrir(self) -> None:
        try:
            try:
                con = self._preparar()
            except (sqlite3.Error, SinAlmacen) as e:
                if isinstance(e, sqlite3.Error) and not _danada(e):
                    raise
                self._apartar()
                con = self._preparar()
            self._con = {"escribe": con, "lee": self._conectar(True), "resume": self._conectar(True)}
            self.error = None
        except (sqlite3.Error, OSError, SinAlmacen) as e:
            self._fallo(str(e) if isinstance(e, SinAlmacen) else type(e).__name__)

    async def _cerrar_conexiones(self) -> None:
        abiertas, self._con = self._con, {}
        for hilo, con in abiertas.items():  # cada una en su hilo, para no cerrarla a media consulta
            await asyncio.get_running_loop().run_in_executor(self._hilos[hilo], con.close)

    async def abrir(self) -> None:
        """Abre o vuelve a abrir. Nunca lanza: si no puede, `error` dice por que."""
        try:
            await self._cerrar_conexiones()
            await asyncio.get_running_loop().run_in_executor(self._hilos["escribe"], self._abrir)
        finally:
            self._intentado.set()

    async def cerrar(self) -> None:
        await self._cerrar_conexiones()
        for h in self._hilos.values():
            h.shutdown(wait=True)

    # ---------- escribir ----------

    async def guardar(self, emisor: str, evento: dict) -> tuple[int, bool]:
        """(id, nuevo). Con nuevo False, el evento ya estaba y el id es el suyo."""
        fila = dict(evento)
        if "coste_estimado" in fila:
            fila["coste_estimado"] = round(fila["coste_estimado"] * MICRO)
        valores = [huella(emisor, evento), *(fila.get(c) for c in CAMPOS)]

        def escribir(con: sqlite3.Connection) -> tuple[int, bool]:
            nuevo = con.execute(
                f"INSERT INTO eventos (huella, {_COLUMNAS}) VALUES ({', '.join('?' * len(valores))}) "
                "ON CONFLICT (huella) DO NOTHING RETURNING id",
                valores,
            ).fetchall()
            if nuevo:
                return nuevo[0]["id"], True
            return con.execute("SELECT id FROM eventos WHERE huella = ?", valores[:1]).fetchone()["id"], False

        try:
            salida = await self._en("escribe", escribir)
        except SinAlmacen as e:
            if self.guarda:
                log.warning("no se pueden guardar eventos: %s", e)
            self.guarda = False
            raise
        self.guarda = True
        return salida

    async def purgar(self) -> int:
        """Borra lo que pasa de 30 dias o de max_eventos, y la base apartada si tambien es vieja."""
        ahora = self._reloj()

        def borrar(con: sqlite3.Connection) -> int:
            n = con.execute("DELETE FROM eventos WHERE ts < ?", [texto_ts(ahora - RETENCION)]).rowcount
            sobra = con.execute("SELECT id FROM eventos ORDER BY id DESC LIMIT 1 OFFSET ?", [self._max]).fetchone()
            if sobra:
                n += con.execute("DELETE FROM eventos WHERE id <= ?", [sobra["id"]]).rowcount
            for sufijo in ("", "-wal", "-shm"):
                vieja = Path(f"{self._archivo}{APARTADA}{sufijo}")
                if vieja.exists() and vieja.stat().st_mtime < (ahora - RETENCION).timestamp():
                    vieja.unlink()
            return n

        return await self._en("escribe", borrar)

    # ---------- leer ----------

    async def ultimo_id(self) -> int:
        return await self._en("lee", lambda con: con.execute("SELECT seq FROM sqlite_sequence").fetchone()["seq"])

    async def desde(self, cursor: int, limite: int) -> list[dict]:
        """Los eventos con id mayor que el cursor, en orden."""
        return await self._en(
            "lee",
            lambda con: [_a_evento(f) for f in con.execute("SELECT * FROM eventos WHERE id > ? ORDER BY id LIMIT ?", [cursor, limite])],
        )

    async def resumen(self, horas: int, recientes: int) -> dict:
        return await self._en("resume", self._resumir, horas, recientes)

    def _resumir(self, con: sqlite3.Connection, horas: int, recientes: int) -> dict:
        corte = [texto_ts(self._reloj() - timedelta(hours=horas))]
        con.execute("BEGIN")  # todas las consultas ven la misma foto: `ultimo_id` cuadra con las sumas
        total, modelos, reglas, piezas = _Suma(), {}, {}, {}
        recortado = False

        def grupo(donde: dict, clave: object) -> _Suma | None:
            nonlocal recortado
            if clave not in donde and len(donde) >= MAX_GRUPOS:
                recortado = True
                return None
            return donde.setdefault(clave, _Suma())

        ultimo_id = con.execute("SELECT seq FROM sqlite_sequence").fetchone()["seq"]
        desde = con.execute("SELECT min(id) x FROM eventos WHERE ts >= ?", corte).fetchone()["x"]
        trozos = range(desde, ultimo_id + 1, TROZO) if desde is not None else ()
        for f in (f for x in trozos for f in con.execute(_SUMA, [x, x + TROZO - 1, *corte])):
            total.suma(f)
            if f["modelo"] and (g := grupo(modelos, (f["modelo"], f["motor"]))):
                g.suma(f)
            if f["regla_router"] and (g := grupo(reglas, (f["regla_router"], f["modelo"]))):
                g.suma(f)
            for pieza in {f["origen"], f["destino"]} - {None}:
                if g := grupo(piezas, pieza):
                    g.suma(f)
        ultimos = [_a_evento(f) for f in con.execute("SELECT * FROM eventos ORDER BY id DESC LIMIT ?", [recientes])]
        primero = con.execute("SELECT min(ts) ts FROM eventos").fetchone()["ts"]
        con.execute("COMMIT")
        return {
            "horas": horas,
            "eventos": total.eventos,
            "fallos": total.fallos,
            "coste_estimado": _coste(total.coste),
            "sin_coste": total.sin_coste,
            "por_modelo": [
                {"modelo": m, "motor": motor, "eventos": g.eventos, "tokens_entrada": g.entrada, "tokens_salida": g.salida,
                 "coste_estimado": _coste(g.coste), "sin_coste": g.sin_coste}
                for (m, motor), g in sorted(modelos.items(), key=lambda x: (-(x[1].coste or 0), -x[1].eventos, x[0][0], x[0][1] or ""))
            ],
            "por_regla": [
                {"regla_router": r, "modelo": m, "eventos": g.eventos, "ultimo": g.ultimo}
                for (r, m), g in sorted(reglas.items(), key=lambda x: (-x[1].eventos, x[0][0], x[0][1] or ""))
            ],
            "piezas": [{"id": i, "eventos": g.eventos, "ultimo": g.ultimo} for i, g in sorted(piezas.items())],
            "recortado": recortado,
            "recientes": ultimos,
            "primero": primero,
            "ultimo_id": ultimo_id,
        }
