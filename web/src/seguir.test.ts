import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ALTO, ANCHO, type Posicion } from "./disposicion";
import { evento } from "./ejemplos";
import { CALMA_MS, crearSeguidor, encuadrar, hueco, LEGIBLE, PAUSA_MS, puntas, rotulo, seVe, type Lienzo, type Posiciones, type Vista } from "./seguir";

const ESCRITORIO: Lienzo = { ancho: 830, alto: 850 };
const IPHONE: Lienzo = { ancho: 393, alto: 380 };
const donde = (p: Record<string, [number, number]>): Posiciones => new Map(Object.entries(p).map(([id, [x, y]]): [string, Posicion] => [id, { id, x, y }]));
// a, b y c caben juntas en escritorio, si se encuadran las tres; lejos esta a varias columnas; aparte, en la otra punta del mapa.
const POS = donde({ a: [0, 0], b: [224, 68], c: [700, 136], lejos: [2600, 700], aparte: [4000, 0], aparte2: [4000, 68] });
const ENTERO: Vista = { x: 0, y: 0, zoom: 0.15 };

describe("encuadre", () => {
  it.each([["escritorio", ESCRITORIO], ["iPhone", IPHONE]])("una conexion cercana se lee y se ve entera (%s)", (_, l) => {
    const cerca = donde({ a: [0, 0], b: [0, 136] });
    const v = encuadrar([["a", "b"]], cerca, l)!;
    expect(v.zoom).toBeGreaterThanOrEqual(LEGIBLE);
    expect(v.zoom).toBeLessThanOrEqual(1);
    expect(seVe(["a", "b"], cerca, v, l)).toBe(true);
  });

  it.each([["escritorio", ESCRITORIO], ["iPhone", IPHONE]])("queda sitio encima y debajo para la etiqueta (%s)", (_, l) => {
    const altas = donde({ a: [0, 0], b: [0, 900] });
    const v = encuadrar([["a", "b"]], altas, l)!;
    expect(v.y).toBeGreaterThanOrEqual(hueco(l) - 1);
    expect(l.alto - ((900 + ALTO) * v.zoom + v.y)).toBeGreaterThanOrEqual(hueco(l) - 1);
  });

  it("suma lo demas encendido mientras se lea, y deja fuera lo que obligaria a alejarse", () => {
    const v = encuadrar([["a"], ["aparte"], ["b", "c"]], POS, ESCRITORIO)!;
    expect(["a", "b", "c", "aparte"].map((id) => seVe([id], POS, v, ESCRITORIO))).toEqual([true, true, true, false]);
    expect(v.zoom).toBeGreaterThanOrEqual(LEGIBLE);
  });

  it("dos puntas muy separadas caben las dos, aunque sea mas lejos", () => {
    for (const l of [ESCRITORIO, IPHONE]) {
      const v = encuadrar([["a", "lejos"]], POS, l)!;
      expect(v.zoom).toBeLessThan(LEGIBLE);
      for (const id of ["a", "lejos"]) {
        const p = POS.get(id)!;
        expect(p.x * v.zoom + v.x).toBeGreaterThanOrEqual(0);
        expect((p.x + ANCHO) * v.zoom + v.x).toBeLessThanOrEqual(l.ancho);
        expect((p.y + ALTO) * v.zoom + v.y).toBeLessThanOrEqual(l.alto);
      }
      expect(seVe(["a", "lejos"], POS, v, l)).toBe(true); // no se puede hacer mejor: no hay que moverse mas
    }
  });

  it("sin piezas en el mapa, o sin sitio todavia, no hay adonde ir", () => {
    expect(encuadrar([], POS, ESCRITORIO)).toBeNull();
    expect(encuadrar([["escondida"]], POS, ESCRITORIO)).toBeNull();
    expect(encuadrar([["a"]], POS, { ancho: 0, alto: 0 })).toBeNull();
  });

  it("lo que se ve pequeno no cuenta como visto", () => {
    expect(seVe(["a"], POS, ENTERO, ESCRITORIO)).toBe(false);
    expect(seVe(["a"], POS, { x: 50, y: 100, zoom: 1 }, ESCRITORIO)).toBe(true);
    expect(seVe(["a"], POS, { x: -50, y: 100, zoom: 1 }, ESCRITORIO)).toBe(false);
  });

  it("la etiqueta es de lo ultimo que se ve y, si no se ve nada, de lo ultimo", () => {
    const [nuevo, viejo] = [evento({ origen: "aparte" }), evento({ origen: "a", destino: "b" })];
    expect(puntas(viejo)).toEqual(["a", "b"]);
    expect(rotulo([nuevo, viejo], POS, { x: 50, y: 100, zoom: 1 }, ESCRITORIO)).toBe(viejo);
    expect(rotulo([nuevo, viejo], POS, ENTERO, ESCRITORIO)).toBe(nuevo);
    expect(rotulo([], POS, ENTERO, ESCRITORIO)).toBeNull();
  });
});

describe("seguimiento", () => {
  let vista: Vista;
  let movimientos: number[];
  const seguidor = () =>
    crearSeguidor({
      vista: () => vista,
      lienzo: () => ESCRITORIO,
      mover: (v) => {
        vista = v;
        movimientos.push(Date.now());
      },
    });
  const ve = (id: string) => seVe([id], POS, vista, ESCRITORIO);

  beforeEach(() => {
    vi.useFakeTimers({ now: 1_000_000 });
    vista = ENTERO;
    movimientos = [];
  });
  afterEach(() => vi.useRealTimers());

  it("se acerca en cuanto pasa algo", () => {
    const s = seguidor();
    s.actualizar([], POS, true);
    expect([movimientos.length, s.haMovido()]).toEqual([0, false]);
    s.actualizar([["a", "b"]], POS, true);
    expect([movimientos.length, s.haMovido(), ve("a"), ve("b")]).toEqual([1, true, true, true]);
  });

  it("si lo nuevo ya se ve, no se mueve", () => {
    const s = seguidor();
    s.actualizar([["a", "b"]], POS, true);
    for (let i = 0; i < 100; i++) {
      vi.advanceTimersByTime(1_000);
      s.actualizar([[i % 2 ? "a" : "b"]], POS, true);
    }
    expect(movimientos.length).toBe(1);
  });

  it("con muchos eventos seguidos en sitios distintos no va saltando", () => {
    const s = seguidor();
    for (let ms = 0; ms < 60_000; ms += 100) {
      s.actualizar((ms / 100) % 2 ? [["aparte"], ["a"]] : [["a"], ["aparte"]], POS, true);
      expect(vi.getTimerCount()).toBeLessThanOrEqual(1);
      vi.advanceTimersByTime(100);
    }
    expect(movimientos.length).toBeGreaterThan(1); // tampoco se queda para siempre en el mismo sitio
    expect(movimientos.length).toBeLessThanOrEqual(1 + 60_000 / CALMA_MS);
    movimientos.slice(1).forEach((m, i) => expect(m - movimientos[i]).toBeGreaterThanOrEqual(CALMA_MS));
  });

  it("cuando lo que habia delante se apaga, va a lo nuevo al acabar la pausa, sin esperar otro evento", () => {
    const s = seguidor();
    s.actualizar([["a"]], POS, true);
    vi.advanceTimersByTime(1_000);
    s.actualizar([["aparte"]], POS, true);
    vi.advanceTimersByTime(PAUSA_MS - 1_001);
    expect(movimientos.length).toBe(1);
    vi.advanceTimersByTime(1);
    expect([movimientos.length, ve("aparte")]).toEqual([2, true]);
  });

  it("si la persona coge el mapa no se mueve mas, ni lo que estaba pendiente", () => {
    const s = seguidor();
    s.actualizar([["a"]], POS, true);
    s.actualizar([["aparte"]], POS, true); // pendiente
    s.actualizar([["aparte"]], POS, false);
    vi.advanceTimersByTime(10 * CALMA_MS);
    s.actualizar([["lejos"]], POS, false);
    vi.advanceTimersByTime(10 * CALMA_MS);
    expect(movimientos.length).toBe(1);
  });

  it("al reanudar va ya, sin esperar, y sigue siguiendo", () => {
    const s = seguidor();
    s.actualizar([["a"]], POS, true);
    s.actualizar([["aparte"]], POS, false);
    s.reanudar(["a"]);
    expect([movimientos.length, ve("aparte")]).toEqual([2, true]);
    vi.advanceTimersByTime(PAUSA_MS);
    s.actualizar([["a"]], POS, true);
    expect([movimientos.length, ve("a")]).toEqual([3, true]);
  });

  it("al reanudar sin nada encendido va a lo ultimo que paso", () => {
    const s = seguidor();
    s.actualizar([], POS, false);
    s.reanudar(["aparte", "aparte2"]);
    expect([movimientos.length, ve("aparte2")]).toEqual([1, true]);
    s.reanudar([]); // y si nunca ha pasado nada, se queda
    expect(movimientos.length).toBe(1);
  });

  it("lo que un filtro esconde no mueve el mapa ni tapa a lo demas", () => {
    const s = seguidor();
    s.actualizar([["escondida"]], POS, true);
    expect(movimientos.length).toBe(0);
    s.actualizar([["escondida"], ["a"]], POS, true);
    expect([movimientos.length, ve("a")]).toEqual([1, true]);
    vi.advanceTimersByTime(CALMA_MS);
    s.actualizar([["escondida"], ["a"]], POS, true); // «a» ya se ve: no hay por que moverse
    expect(movimientos.length).toBe(1);
  });

  it("al cerrar no queda nada pendiente", () => {
    const s = seguidor();
    s.actualizar([["a"]], POS, true);
    s.actualizar([["aparte"]], POS, true);
    s.cerrar();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("si se acaba de encuadrar por otra causa, espera la pausa antes de irse, y no cuenta como haber seguido", () => {
    const s = seguidor();
    s.esperar();
    s.actualizar([["aparte"]], POS, true);
    vi.advanceTimersByTime(PAUSA_MS - 1);
    expect([movimientos.length, s.haMovido()]).toEqual([0, false]);
    vi.advanceTimersByTime(1);
    expect([movimientos.length, ve("aparte"), s.haMovido()]).toEqual([1, true, true]);
  });
});
