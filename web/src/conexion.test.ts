import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { conectar, ESPERAS_MS, REPASO_MS, REPOSO_MS, SILENCIO_MS, type Fuente, type Situacion } from "./conexion";
import { evento, resumen } from "./ejemplos";
import type { Evento, Resumen } from "./vivo";

class FuenteFalsa implements Fuente {
  onopen: Fuente["onopen"] = null;
  onmessage: Fuente["onmessage"] = null;
  onerror: Fuente["onerror"] = null;
  cerrada = false;
  latido = () => {};
  constructor(readonly url: string) {}
  addEventListener(tipo: string, f: () => void) {
    if (tipo === "latido") this.latido = f;
  }
  close() {
    this.cerrada = true;
  }
  abrir() {
    this.onopen?.({} as Event);
  }
  manda(e: Evento) {
    this.onmessage?.({ data: JSON.stringify(e) } as MessageEvent);
  }
  falla() {
    this.onerror?.({} as Event);
  }
}

function montar() {
  const fuentes: FuenteFalsa[] = [];
  const situaciones: Situacion[] = [];
  const llegados: number[] = [];
  const resumenes: [Resumen | null, string | null][] = [];
  const estado = { responde: () => Promise.resolve({ ok: true, json: () => Promise.resolve(resumen({ ultimo_id: 100 }) as unknown) }) };
  let peticiones = 0;
  const conexion = conectar(
    {
      situacion: (s) => situaciones.push(s),
      eventos: (nuevos) => llegados.push(...nuevos.map((e) => e.id)),
      resumen: (r, error) => resumenes.push([r, error]),
    },
    {
      abrir: (url) => {
        fuentes.push(new FuenteFalsa(url));
        return fuentes.at(-1)!;
      },
      pedir: () => {
        peticiones += 1;
        return estado.responde();
      },
    },
  );
  return { fuentes, situaciones, llegados, resumenes, estado, conexion, peticiones: () => peticiones };
}

const pasar = (ms: number) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe("conexion en directo", () => {
  it("sigue el flujo justo desde donde acaba el resumen", async () => {
    const m = montar();
    await pasar(0);
    expect(m.fuentes.map((f) => f.url)).toEqual(["/flujo?desde=100"]);
    expect(m.situaciones).toEqual(["conectando"]);
    m.fuentes[0].abrir();
    m.fuentes[0].manda(evento({ id: 101 }));
    expect(m.situaciones).toEqual(["conectando", "en-vivo"]);
    expect(m.llegados).toEqual([101]);
  });

  it("si se corta lo dice, y vuelve desde el ultimo evento visto, no desde el del resumen", async () => {
    const m = montar();
    await pasar(0);
    m.fuentes[0].abrir();
    m.fuentes[0].manda(evento({ id: 107 }));
    m.estado.responde = () => Promise.resolve({ ok: true, json: () => Promise.resolve(resumen({ ultimo_id: 150 }) as unknown) });
    m.fuentes[0].falla();
    expect(m.situaciones.at(-1)).toBe("cortado");
    expect(m.fuentes[0].cerrada).toBe(true);
    await pasar(ESPERAS_MS[0] - 1);
    expect(m.fuentes).toHaveLength(1);
    await pasar(1);
    expect(m.fuentes[1].url).toBe("/flujo?desde=107");
    m.fuentes[1].abrir();
    expect(m.situaciones.at(-1)).toBe("en-vivo");
  });

  it("cada fallo seguido espera mas, con un tope, y al conectar se empieza de nuevo", async () => {
    const m = montar();
    await pasar(0);
    for (const espera of [...ESPERAS_MS, ESPERAS_MS.at(-1)!]) {
      const antes = m.fuentes.length;
      m.fuentes.at(-1)!.falla();
      await pasar(espera - 1);
      expect(m.fuentes).toHaveLength(antes);
      await pasar(1);
      expect(m.fuentes).toHaveLength(antes + 1);
    }
    m.fuentes.at(-1)!.abrir();
    m.fuentes.at(-1)!.falla();
    const antes = m.fuentes.length;
    await pasar(ESPERAS_MS[0]);
    expect(m.fuentes).toHaveLength(antes + 1);
  });

  it("una conexion muda se da por muerta; con latidos, no", async () => {
    const m = montar();
    await pasar(0);
    m.fuentes[0].abrir();
    await pasar(SILENCIO_MS - 1);
    m.fuentes[0].latido();
    await pasar(SILENCIO_MS - 1);
    expect(m.situaciones.at(-1)).toBe("en-vivo");
    await pasar(1);
    expect(m.situaciones.at(-1)).toBe("cortado");
  });

  it("sin resumen no abre el flujo: cuenta el motivo y lo vuelve a intentar", async () => {
    const m = montar();
    m.estado.responde = () => Promise.reject(new Error("sin red"));
    await pasar(0);
    // La primera peticion ya habia salido bien; se corta para que la siguiente falle.
    m.fuentes[0]?.falla();
    await pasar(ESPERAS_MS[0]);
    expect(m.resumenes.at(-1)).toEqual([null, "no se puede leer el resumen"]);
    expect(m.situaciones.at(-1)).toBe("cortado");
    m.estado.responde = () => Promise.resolve({ ok: false, json: () => Promise.resolve({ error: "disco lleno" } as unknown) });
    await pasar(ESPERAS_MS[1]);
    expect(m.resumenes.at(-1)).toEqual([null, "disco lleno"]);
    m.estado.responde = () => Promise.resolve({ ok: false, json: () => Promise.resolve({} as unknown) });
    await pasar(ESPERAS_MS.at(-1)!);
    expect(m.resumenes.at(-1)).toEqual([null, "no se puede leer el resumen"]); // un error sin motivo no pasa por lectura buena
    expect(m.fuentes).toHaveLength(1);
  });

  it("con actividad las sumas se piden a los 5 segundos, una vez por rafaga; sin ella, cada minuto", async () => {
    const m = montar();
    await pasar(0);
    m.fuentes[0].abrir();
    expect(m.peticiones()).toBe(1);
    for (let id = 101; id < 150; id++) m.fuentes[0].manda(evento({ id }));
    await pasar(REPASO_MS - 1);
    expect(m.peticiones()).toBe(1);
    await pasar(1);
    expect(m.peticiones()).toBe(2);
    m.fuentes[0].latido();
    await pasar(30_000);
    m.fuentes[0].latido();
    await pasar(REPOSO_MS - 30_001);
    expect(m.peticiones()).toBe(2);
    await pasar(1);
    expect(m.peticiones()).toBe(3);
  });

  it("al volver a la pestana no espera: reconecta ya, y con una sola conexion", async () => {
    const m = montar();
    await pasar(0);
    m.fuentes[0].abrir();
    m.conexion.comprobar(); // recien oida: no hace nada
    expect(m.situaciones.at(-1)).toBe("en-vivo");
    m.fuentes[0].falla();
    m.conexion.comprobar();
    m.conexion.comprobar();
    await pasar(0);
    expect(m.fuentes).toHaveLength(2);
  });

  it("si el movil ha dormido los temporizadores, al volver ve que lleva rato callada", async () => {
    const m = montar();
    await pasar(0);
    m.fuentes[0].abrir();
    vi.setSystemTime(Date.now() + SILENCIO_MS + 1); // pasa el tiempo sin que salte ningun temporizador
    m.conexion.comprobar();
    expect(m.situaciones.at(-1)).toBe("cortado");
  });

  it("cerrada, no deja nada en marcha", async () => {
    const m = montar();
    await pasar(0);
    m.fuentes[0].abrir();
    m.fuentes[0].manda(evento({ id: 101 }));
    m.conexion.cerrar();
    expect(m.fuentes[0].cerrada).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });
});
