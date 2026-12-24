import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { crearCargador, PLAZO_MS, REFRESCO_MS, REINTENTO_MS, type Fallo, type Pedir } from "./carga";
import { MAPA } from "./ejemplos";
import type { Mapa } from "./modelo";

const bien = () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(MAPA as unknown) });
const con = (status: number) => () => Promise.resolve({ ok: false, status, json: () => Promise.resolve({ error: "ErrorGitHub: 401" } as unknown) });
const sinRed = () => Promise.reject(new TypeError("Failed to fetch"));

function montar(responde: Pedir) {
  const estado = { responde, peticiones: 0 };
  const mapas: Mapa[] = [];
  const fallos: Fallo[] = [];
  let leyendo = 0;
  const cargador = crearCargador({ leyendo: () => (leyendo += 1), mapa: (m) => mapas.push(m), fallo: (f) => fallos.push(f) }, (url, o) => {
    estado.peticiones += 1;
    return estado.responde(url, o);
  });
  return { estado, mapas, fallos, cargador, leyendo: () => leyendo };
}

const pasar = (ms: number) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "warn").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("la primera carga", () => {
  it("insiste cada 10 segundos hasta que sale, y despues refresca cada minuto", async () => {
    const c = montar(sinRed);
    await pasar(0);
    expect([c.estado.peticiones, c.fallos]).toEqual([1, ["sin-conexion"]]);
    await pasar(REINTENTO_MS - 1);
    expect(c.estado.peticiones).toBe(1);
    await pasar(1);
    expect(c.estado.peticiones).toBe(2);
    c.estado.responde = bien;
    await pasar(REINTENTO_MS);
    expect([c.estado.peticiones, c.mapas.length]).toEqual([3, 1]);
    await pasar(REFRESCO_MS - 1);
    expect(c.estado.peticiones).toBe(3);
    await pasar(1);
    expect(c.estado.peticiones).toBe(4);
    expect(REINTENTO_MS).toBe(10_000);
  });

  it("«Reintentar» lee ya, y el turno que quedaba no se suma", async () => {
    const c = montar(sinRed);
    await pasar(4_000);
    c.cargador.reintentar();
    await pasar(0);
    expect([c.estado.peticiones, c.leyendo()]).toEqual([2, 2]);
    await pasar(REINTENTO_MS - 1);
    expect(c.estado.peticiones).toBe(2);
    await pasar(1);
    expect(c.estado.peticiones).toBe(3);
  });

  it("«Reintentar» muchas veces seguidas no pide dos a la vez", async () => {
    const c = montar(() => new Promise(() => {}));
    c.cargador.reintentar();
    c.cargador.reintentar();
    await pasar(0);
    expect(c.estado.peticiones).toBe(1);
  });

  it("una lectura que no contesta se corta, y se vuelve a intentar", async () => {
    const c = montar((_, { signal }) => new Promise((_ok, mal) => signal.addEventListener("abort", () => mal(new Error("abortada")))));
    await pasar(PLAZO_MS);
    expect(c.fallos).toEqual(["sin-conexion"]);
    c.estado.responde = bien;
    await pasar(REINTENTO_MS);
    expect(c.mapas.length).toBe(1);
  });
});

describe("que ha fallado", () => {
  it.each<[string, Pedir, Fallo]>([
    ["sin red", sinRed, "sin-conexion"],
    ["el servicio aun no tiene mapa", con(503), "sin-mapa"],
    ["otro error", con(500), "respuesta"],
    ["una respuesta que no es JSON", () => Promise.resolve({ ok: true, status: 200, json: () => Promise.reject(new SyntaxError("Unexpected token")) }), "respuesta"],
  ])("%s", async (_, responde, fallo) => {
    const c = montar(responde);
    await pasar(0);
    expect(c.fallos).toEqual([fallo]);
  });
});

it("con mapa, un fallo no acelera el ritmo ni borra nada", async () => {
  const c = montar(bien);
  await pasar(0);
  c.estado.responde = sinRed;
  await pasar(REFRESCO_MS);
  expect([c.fallos, c.estado.peticiones]).toEqual([["sin-conexion"], 2]);
  await pasar(REFRESCO_MS - 1);
  expect(c.estado.peticiones).toBe(2);
});

it("al cerrar no queda nada pendiente ni avisa de lo que estaba en marcha", async () => {
  const c = montar(sinRed);
  await pasar(0);
  c.cargador.reintentar();
  c.cargador.cerrar();
  await pasar(10 * REFRESCO_MS);
  expect([c.fallos.length, c.estado.peticiones, vi.getTimerCount()]).toEqual([1, 2, 0]);
});
